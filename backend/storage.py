import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .alerts import initialize_alerts, simulate_transition


def database_path() -> Path:
    return Path(os.environ.get("MONITOR_API_DB", "backend.sqlite3"))


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def initialize(path: Path) -> None:
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(descriptor)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS agents (
                id TEXT PRIMARY KEY NOT NULL,
                token_digest TEXT UNIQUE NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0,
                last_heartbeat TEXT,
                agent_version TEXT
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS agent_devices (
                agent_id TEXT NOT NULL,
                device_id TEXT PRIMARY KEY NOT NULL,
                UNIQUE (agent_id, device_id),
                FOREIGN KEY (agent_id) REFERENCES agents (id)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS events (
                agent_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                device_id TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                type TEXT NOT NULL,
                status TEXT NOT NULL,
                PRIMARY KEY (agent_id, event_id),
                FOREIGN KEY (agent_id) REFERENCES agents (id),
                FOREIGN KEY (agent_id, device_id) REFERENCES agent_devices (agent_id, device_id)
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS device_snapshots (
                agent_id TEXT NOT NULL,
                device_id TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                status TEXT NOT NULL,
                latency_ms REAL,
                PRIMARY KEY (agent_id, device_id),
                FOREIGN KEY (agent_id, device_id) REFERENCES agent_devices (agent_id, device_id)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS expired_event_receipts (
                agent_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                fingerprint BLOB NOT NULL,
                PRIMARY KEY (agent_id, event_id),
                FOREIGN KEY (agent_id) REFERENCES agents (id)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS event_retention (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                cutoff TEXT NOT NULL
            )
        """)
        columns = {column[1] for column in connection.execute("PRAGMA table_info(agent_devices)")}
        if "name" not in columns:
            connection.execute("ALTER TABLE agent_devices ADD COLUMN name TEXT")
        if "ip_address" not in columns:
            connection.execute("ALTER TABLE agent_devices ADD COLUMN ip_address TEXT")
        connection.execute("""
            CREATE INDEX IF NOT EXISTS events_by_device
            ON events (agent_id, device_id, observed_at DESC, event_id DESC)
        """)

        connection.execute("CREATE INDEX IF NOT EXISTS events_by_observed_at ON events (observed_at)")
        initialize_alerts(connection)


def connect_existing(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def check_health(path: Path) -> None:
    with closing(connect_existing(path)) as connection:
        connection.execute("SELECT 1 FROM agents LIMIT 1").fetchone()


def provision(path: Path) -> tuple[str, str]:
    agent_id = str(uuid4())
    token = secrets.token_urlsafe(32)
    with closing(connect_existing(path)) as connection, connection:
        connection.execute(
            "INSERT INTO agents (id, token_digest) VALUES (?, ?)",
            (agent_id, token_digest(token)),
        )
    return agent_id, token


def revoke(path: Path, agent_id: str) -> bool:
    with closing(connect_existing(path)) as connection, connection:
        result = connection.execute("UPDATE agents SET revoked = 1 WHERE id = ?", (agent_id,))
        return result.rowcount == 1


def is_active(path: Path, digest: str) -> bool:
    with closing(connect_existing(path)) as connection:
        return connection.execute(
            "SELECT 1 FROM agents WHERE token_digest = ? AND revoked = 0", (digest,)
        ).fetchone() is not None


def receive_heartbeat(path: Path, digest: str, version: str) -> datetime | None:
    with closing(connect_existing(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        received_at = datetime.now(timezone.utc)
        result = connection.execute(
            """UPDATE agents SET last_heartbeat = ?, agent_version = ?
               WHERE token_digest = ? AND revoked = 0""",
            (received_at.isoformat(), version, digest),
        )
        return received_at if result.rowcount == 1 else None


class IngestionError(Exception):
    pass


def register_device(
    path: Path, agent_id: str, device_id: str, name: str | None = None, ip_address: str | None = None
) -> None:
    with closing(connect_existing(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute(
            "SELECT 1 FROM agents WHERE id = ? AND revoked = 0", (agent_id,)
        ).fetchone() is None:
            raise ValueError("Agente inexistente ou revogado.")
        connection.execute(
            "INSERT INTO agent_devices (agent_id, device_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
            (agent_id, device_id),
        )
        owner = connection.execute(
            "SELECT agent_id FROM agent_devices WHERE device_id = ?", (device_id,)
        ).fetchone()
        if owner[0] != agent_id:
            raise ValueError("Dispositivo já vinculado a outro agente.")
        connection.execute(
            """UPDATE agent_devices SET name = COALESCE(?, name), ip_address = COALESCE(?, ip_address)
               WHERE agent_id = ? AND device_id = ?""",
            (name, ip_address, agent_id, device_id),
        )


def event_fingerprint(device_id: str, observed_at: str, event_type: str, status: str) -> bytes:
    fields = (device_id, observed_at, event_type, status)
    return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode("utf-8")).digest()


def receive_events(path: Path, digest: str, events: list[dict]) -> tuple[list[str], list[str]]:
    with closing(connect_existing(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        agent_id = authenticated_agent(connection, digest)
        retention = connection.execute("SELECT cutoff FROM event_retention WHERE id = 1").fetchone()
        heartbeat = connection.execute(
            "SELECT last_heartbeat FROM agents WHERE id = ?", (agent_id,)
        ).fetchone()[0]
        received_at = datetime.now(timezone.utc)
        expired = set()
        for event in sorted(events, key=lambda item: (item["observed_at"], item["event_id"])):
            event_id = event["event_id"]
            fields = (event["device_id"], event["observed_at"], event["type"], event["status"])
            require_device(connection, agent_id, event["device_id"])
            previous = connection.execute(
                "SELECT device_id, observed_at, type, status FROM events WHERE agent_id = ? AND event_id = ?",
                (agent_id, event_id),
            ).fetchone()
            if previous is not None:
                if previous != fields:
                    raise IngestionError("event_conflict")
            else:
                receipt = connection.execute(
                    "SELECT fingerprint FROM expired_event_receipts WHERE agent_id = ? AND event_id = ?",
                    (agent_id, event_id),
                ).fetchone()
                if receipt is not None:
                    if receipt[0] != event_fingerprint(*fields):
                        raise IngestionError("event_conflict")
                    expired.add(event_id)
                elif retention is not None and event["observed_at"] < retention[0]:
                    connection.execute(
                        "INSERT INTO expired_event_receipts VALUES (?, ?, ?)",
                        (agent_id, event_id, event_fingerprint(*fields)),
                    )
                    expired.add(event_id)
                else:
                    simulate_transition(connection, agent_id, event, received_at, heartbeat)
                    connection.execute(
                        """INSERT INTO events (agent_id, event_id, device_id, observed_at, type, status)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (agent_id, event_id, *fields),
                    )
        acknowledged = list(dict.fromkeys(event["event_id"] for event in events))
        return acknowledged, [event_id for event_id in acknowledged if event_id in expired]


def authenticated_agent(connection: sqlite3.Connection, digest: str) -> str:
    agent = connection.execute(
        "SELECT id FROM agents WHERE token_digest = ? AND revoked = 0", (digest,)
    ).fetchone()
    if agent is None:
        raise IngestionError("invalid_credentials")
    return agent[0]


def require_device(connection: sqlite3.Connection, agent_id: str, device_id: str) -> None:
    device = connection.execute(
        "SELECT 1 FROM agent_devices WHERE agent_id = ? AND device_id = ?",
        (agent_id, device_id),
    ).fetchone()
    if device is None:
        raise IngestionError("not_found")


def receive_snapshots(path: Path, digest: str, snapshots: list[dict]) -> list[str]:
    with closing(connect_existing(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        agent_id = authenticated_agent(connection, digest)
        for snapshot in snapshots:
            device_id = snapshot["device_id"]
            require_device(connection, agent_id, device_id)
            connection.execute("""
                INSERT INTO device_snapshots (agent_id, device_id, observed_at, status, latency_ms)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (agent_id, device_id) DO UPDATE SET
                    observed_at = excluded.observed_at, status = excluded.status,
                    latency_ms = excluded.latency_ms
                WHERE excluded.observed_at > device_snapshots.observed_at
            """, (agent_id, device_id, snapshot["observed_at"], snapshot["status"], snapshot["latency_ms"]))
    return [snapshot["device_id"] for snapshot in snapshots]
