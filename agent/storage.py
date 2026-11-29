import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .status import record_result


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
) -> str:
    # Reserve the write transaction before reading the streak.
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
    connection.execute(
        "UPDATE devices SET status = ?, streak = ?, last_observed_at = ? WHERE id = ?",
        (status, streak, observed_at, device_id),
    )
    return status
