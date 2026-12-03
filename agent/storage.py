import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .status import record_result

MAX_PENDING_EVENTS = 10000
EVENT_BATCH_SIZE = 50


@contextmanager
def open_database(path: Path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY NOT NULL,
                    name TEXT NOT NULL,
                    ip_address TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'unknown',
                    streak INTEGER NOT NULL DEFAULT 0,
                    last_observed_at TEXT
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pending_events (
                    sequence INTEGER PRIMARY KEY,
                    event_id TEXT UNIQUE NOT NULL,
                    device_id TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    status TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pending_snapshots (
                    device_id TEXT PRIMARY KEY NOT NULL,
                    revision TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    latency_ms REAL,
                    icmp_replies INTEGER
                )
            """)
            if not any(row["name"] == "icmp_replies" for row in connection.execute("PRAGMA table_info(pending_snapshots)")):
                connection.execute("BEGIN IMMEDIATE")
                if not any(row["name"] == "icmp_replies" for row in connection.execute("PRAGMA table_info(pending_snapshots)")):
                    connection.execute("ALTER TABLE pending_snapshots ADD COLUMN icmp_replies INTEGER")
                connection.commit()
            yield connection
    finally:
        connection.close()


def add_device(connection: sqlite3.Connection, name: str, ip_address: str) -> str:
    device_id = str(uuid4())
    connection.execute(
        "INSERT INTO devices (id, name, ip_address) VALUES (?, ?, ?)",
        (device_id, name, ip_address),
    )
    return device_id


def list_devices(connection: sqlite3.Connection) -> list[dict]:
    rows = connection.execute("""
        SELECT id, name, ip_address, status, last_observed_at
        FROM devices ORDER BY name, id
    """)
    return [dict(row) for row in rows]


def save_observation(
    connection: sqlite3.Connection,
    device_id: str,
    success: bool,
    failure_threshold: int,
    recovery_threshold: int,
    latency_ms: float | None = None,
    *, transaction_started: bool = False, icmp_replies: int | None = None,
) -> str:
    # Reserve the write transaction before reading the streak.
    if not transaction_started:
        connection.execute("BEGIN IMMEDIATE")
    device = connection.execute(
        "SELECT status, streak FROM devices WHERE id = ?", (device_id,)
    ).fetchone()
    if device is None:
        raise ValueError("Dispositivo não encontrado.")

    status, streak = record_result(
        device["status"], device["streak"], success, failure_threshold, recovery_threshold
    )
    observed_at = datetime.now(timezone.utc).isoformat()
    if status != device["status"]:
        if pending_count(connection) >= MAX_PENDING_EVENTS:
            raise RuntimeError("Fila de eventos cheia. Sincronize antes de registrar uma nova transição.")
        connection.execute(
            "INSERT INTO pending_events (event_id, device_id, observed_at, status) VALUES (?, ?, ?, ?)",
            (str(uuid4()), device_id, observed_at, status),
        )
    connection.execute(
        "UPDATE devices SET status = ?, streak = ?, last_observed_at = ? WHERE id = ?",
        (status, streak, observed_at, device_id),
    )
    connection.execute("""
        INSERT INTO pending_snapshots (device_id, revision, observed_at, status, latency_ms, icmp_replies)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (device_id) DO UPDATE SET
            revision = excluded.revision, observed_at = excluded.observed_at,
            status = excluded.status, latency_ms = excluded.latency_ms, icmp_replies = excluded.icmp_replies
    """, (device_id, str(uuid4()), observed_at, status, latency_ms, icmp_replies))
    return status


def pending_count(connection: sqlite3.Connection) -> int:
    return connection.execute("SELECT COUNT(*) FROM pending_events").fetchone()[0]


def pending_batch(connection: sqlite3.Connection) -> list[dict]:
    rows = connection.execute("""
        SELECT event_id, device_id, observed_at, 'status_changed' AS type, status
        FROM pending_events ORDER BY sequence LIMIT ?
    """, (EVENT_BATCH_SIZE,))
    return [dict(row) for row in rows]


def acknowledge_events(connection: sqlite3.Connection, event_ids: list[str]) -> None:
    connection.executemany(
        "DELETE FROM pending_events WHERE event_id = ?",
        ((event_id,) for event_id in event_ids),
    )


def pending_snapshot_count(connection: sqlite3.Connection) -> int:
    return connection.execute("SELECT COUNT(*) FROM pending_snapshots").fetchone()[0]


def pending_snapshots(connection: sqlite3.Connection) -> list[dict]:
    rows = connection.execute("""
        SELECT device_id, revision, observed_at, status, latency_ms, icmp_replies
        FROM pending_snapshots ORDER BY observed_at, device_id LIMIT ?
    """, (EVENT_BATCH_SIZE,))
    snapshots = [dict(row) for row in rows]
    for snapshot in snapshots:
        if snapshot["icmp_replies"] is None:
            del snapshot["icmp_replies"]
    return snapshots


def acknowledge_snapshots(connection: sqlite3.Connection, revisions: list[tuple[str, str]]) -> None:
    connection.executemany(
        "DELETE FROM pending_snapshots WHERE device_id = ? AND revision = ?", revisions
    )
