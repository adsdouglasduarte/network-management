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


def connect_existing(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True)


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
