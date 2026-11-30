import asyncio
import logging
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.concurrency import run_in_threadpool

from .storage import connect_existing, event_fingerprint

DEFAULT_RETENTION_DAYS = 90
CLEANUP_INTERVAL = 3600
logger = logging.getLogger(__name__)


def retention_days() -> int:
    try:
        days = int(os.environ.get("MONITOR_EVENT_RETENTION_DAYS", DEFAULT_RETENTION_DAYS))
    except ValueError as exc:
        raise ValueError("MONITOR_EVENT_RETENTION_DAYS precisa ser um inteiro de 1 a 3650.") from exc
    if not 1 <= days <= 3650:
        raise ValueError("MONITOR_EVENT_RETENTION_DAYS precisa ser um inteiro de 1 a 3650.")
    return days


def prune_events(path: Path, days: int, *, now: datetime | None = None) -> int:
    now = now if now is not None else datetime.now(timezone.utc)
    cutoff = (now.astimezone(timezone.utc) - timedelta(days=days)).isoformat()

    with closing(connect_existing(path)) as connection, connection:
        connection.create_function("event_fingerprint", 4, event_fingerprint, deterministic=True)
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute("SELECT cutoff FROM event_retention WHERE id = 1").fetchone()
        if previous is not None and previous[0] >= cutoff:
            return 0
        connection.execute("""
            INSERT INTO event_retention (id, cutoff) VALUES (1, ?)
            ON CONFLICT (id) DO UPDATE SET cutoff = excluded.cutoff
        """, (cutoff,))

        # Retain the last observation and the start of the last online/unavailable
        # period before the cutoff. The latter preserves incidents spanning it.
        connection.execute("""
            CREATE TEMP TABLE expired_batch AS
            WITH old AS (
                SELECT *,
                       ROW_NUMBER() OVER (
                           PARTITION BY agent_id, device_id ORDER BY observed_at DESC, event_id DESC
                       ) AS latest
                FROM events WHERE observed_at < ?
            ), relevant AS (
                SELECT *, LAG(status) OVER (
                    PARTITION BY agent_id, device_id ORDER BY observed_at, event_id
                ) AS previous_status
                FROM old WHERE status IN ('online', 'unavailable')
            ), boundaries AS (
                SELECT agent_id, event_id,
                       ROW_NUMBER() OVER (
                           PARTITION BY agent_id, device_id ORDER BY observed_at DESC, event_id DESC
                       ) AS latest_transition
                FROM relevant WHERE previous_status IS NULL OR previous_status != status
            )
            SELECT old.agent_id, old.event_id,
                   event_fingerprint(old.device_id, old.observed_at, old.type, old.status) AS fingerprint
            FROM old
            WHERE old.latest > 1 AND (old.agent_id, old.event_id) NOT IN (
                SELECT agent_id, event_id FROM boundaries WHERE latest_transition = 1
            )
        """, (cutoff,))
        connection.execute("""
            INSERT INTO expired_event_receipts (agent_id, event_id, fingerprint)
            SELECT agent_id, event_id, fingerprint FROM expired_batch
        """)
        result = connection.execute("""
            DELETE FROM events
            WHERE (agent_id, event_id) IN (SELECT agent_id, event_id FROM expired_batch)
        """)
        return result.rowcount


async def run_retention(path: Path, days: int) -> None:
    while True:
        await asyncio.sleep(CLEANUP_INTERVAL)
        try:
            await run_in_threadpool(prune_events, path, days)
        except sqlite3.Error:
            logger.warning("A limpeza de eventos falhou. Uma nova tentativa ocorrerá no próximo ciclo.")
