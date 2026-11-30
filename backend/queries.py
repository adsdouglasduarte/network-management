import base64
import binascii
import hmac
import json
import os
import re
import sqlite3
from contextlib import closing, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from .alerts import AGENT_STALE_AFTER
from .storage import connect_existing

TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")


@dataclass(frozen=True)
class Reader:
    agent_id: str
    token: str = field(repr=False)

    @classmethod
    def from_environment(cls):
        token = os.environ.get("MONITOR_API_READ_TOKEN")
        agent_id = os.environ.get("MONITOR_API_READ_AGENT_ID")
        if token is None and agent_id is None:
            return None
        if token is None or not TOKEN_FORMAT.fullmatch(token) or agent_id is None:
            raise ValueError("Configure MONITOR_API_READ_AGENT_ID e MONITOR_API_READ_TOKEN.")
        try:
            return cls(str(UUID(agent_id)), token)
        except ValueError as error:
            raise ValueError("MONITOR_API_READ_AGENT_ID precisa ser um UUID válido.") from error

    def accepts(self, token: str) -> bool:
        return hmac.compare_digest(self.token, token)

    def encode(self, scope: str, position: list[str]) -> str:
        body = json.dumps([self.agent_id, scope, position]).encode()
        digest = hmac.digest(self.token.encode(), body, "sha256")
        return base64.urlsafe_b64encode(digest + body).decode().rstrip("=")

    def decode(self, scope: str, cursor: str, fields: int) -> list[str]:
        try:
            raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
            signature, body = raw[:32], raw[32:]
            if not hmac.compare_digest(signature, hmac.digest(self.token.encode(), body, "sha256")):
                raise ValueError
            agent_id, cursor_scope, position = json.loads(body)
            if agent_id != self.agent_id or cursor_scope != scope or len(position) != fields:
                raise ValueError
            return position
        except (ValueError, TypeError, binascii.Error) as error:
            raise ValueError("Cursor inválido para a consulta.") from error


def devices_page(
    database: Path, agent_id: str, after_id: str, size: int,
    *, read_connection: sqlite3.Connection | None = None,
) -> list[dict]:
    stale_at = (datetime.now(timezone.utc) - AGENT_STALE_AFTER).isoformat()
    context = closing(connect_existing(database)) if read_connection is None else nullcontext(read_connection)
    with context as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute("""
            SELECT d.device_id, NULL AS site_id, d.name, d.ip_address,
                   CASE WHEN a.revoked = 1 OR a.last_heartbeat IS NULL OR a.last_heartbeat <= ?
                        THEN 'unknown'
                        WHEN s.observed_at IS NOT NULL AND (e.observed_at IS NULL OR s.observed_at >= e.observed_at)
                        THEN s.status ELSE COALESCE(e.status, 'unknown') END AS status,
                   CASE WHEN e.observed_at IS NULL OR s.observed_at >= e.observed_at
                        THEN s.observed_at ELSE e.observed_at END AS last_observed_at,
                   CASE WHEN e.observed_at IS NULL OR s.observed_at >= e.observed_at
                        THEN s.latency_ms END AS latency_ms
            FROM agent_devices d JOIN agents a ON a.id = d.agent_id
            LEFT JOIN events e ON e.agent_id = d.agent_id AND e.event_id = (
                SELECT latest.event_id FROM events latest
                WHERE latest.agent_id = d.agent_id AND latest.device_id = d.device_id
                ORDER BY latest.observed_at DESC, latest.event_id DESC LIMIT 1
            )
            LEFT JOIN device_snapshots s ON s.agent_id = d.agent_id AND s.device_id = d.device_id
            WHERE d.agent_id = ? AND d.device_id > ?
            ORDER BY d.device_id LIMIT ?
        """, (stale_at, agent_id, after_id, size)).fetchall()
    return [dict(row) for row in rows]


def incidents_page(
    database: Path, agent_id: str, device_id: str | None, before: list[str], size: int,
    *, read_connection: sqlite3.Connection | None = None,
) -> list[dict]:
    before_at, before_id = before
    context = closing(connect_existing(database)) if read_connection is None else nullcontext(read_connection)
    with context as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute("""
            WITH samples AS (
                SELECT event_id, device_id, observed_at, status,
                       LAG(status) OVER (
                           PARTITION BY device_id ORDER BY observed_at, event_id
                       ) AS previous
                FROM events
                WHERE agent_id = ? AND (? IS NULL OR device_id = ?)
                  AND status IN ('online', 'unavailable')
            ), transitions AS (
                SELECT event_id, device_id, observed_at, status,
                       LEAD(observed_at) OVER (
                           PARTITION BY device_id ORDER BY observed_at, event_id
                       ) AS closed_at
                FROM samples
                WHERE previous IS NULL OR previous != status
            )
            SELECT event_id AS incident_id, NULL AS site_id, device_id,
                   observed_at AS opened_at, closed_at
            FROM transitions
            WHERE status = 'unavailable'
              AND (? = '' OR observed_at < ? OR (observed_at = ? AND event_id < ?))
            ORDER BY observed_at DESC, event_id DESC LIMIT ?
        """, (agent_id, device_id, device_id, before_at, before_at, before_at, before_id, size)).fetchall()
    return [dict(row) for row in rows]
