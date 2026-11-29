import hashlib
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def database_path() -> Path:
    return Path(os.environ.get("MONITOR_API_DB", "backend.sqlite3"))


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def initialize(path: Path) -> None:
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(descriptor)
    with closing(sqlite3.connect(path)) as connection:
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


def register_device(path: Path, agent_id: str, device_id: str) -> None:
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


def receive_events(path: Path, digest: str, events: list[dict]) -> list[str]:
    with closing(connect_existing(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        agent = connection.execute(
            "SELECT id FROM agents WHERE token_digest = ? AND revoked = 0", (digest,)
        ).fetchone()
        if agent is None:
            raise IngestionError("invalid_credentials")

        agent_id = agent[0]
        acknowledged = []
        for event in events:
            event_id = event["event_id"]
            fields = (event["device_id"], event["observed_at"], event["type"], event["status"])
            if connection.execute(
                "SELECT 1 FROM agent_devices WHERE agent_id = ? AND device_id = ?",
                (agent_id, event["device_id"]),
            ).fetchone() is None:
                raise IngestionError("not_found")
            previous = connection.execute(
                "SELECT device_id, observed_at, type, status FROM events WHERE agent_id = ? AND event_id = ?",
                (agent_id, event_id),
            ).fetchone()
            if previous is None:
                connection.execute(
                    """INSERT INTO events (agent_id, event_id, device_id, observed_at, type, status)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (agent_id, event_id, *fields),
                )
            elif previous != fields:
                raise IngestionError("event_conflict")
            acknowledged.append(event_id)
        return acknowledged
