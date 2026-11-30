import sqlite3
from datetime import datetime, timedelta, timezone

AGENT_STALE_AFTER = timedelta(seconds=180)
ALERT_MAX_AGE = timedelta(seconds=180)


def initialize_alerts(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE IF NOT EXISTS simulated_alerts (
            agent_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('outage', 'recovery')),
            observed_at TEXT NOT NULL,
            simulated_at TEXT NOT NULL,
            outage_event_id TEXT,
            PRIMARY KEY (agent_id, event_id),
            FOREIGN KEY (agent_id, device_id) REFERENCES agent_devices (agent_id, device_id),
            FOREIGN KEY (agent_id, outage_event_id) REFERENCES simulated_alerts (agent_id, event_id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS active_alerts (
            agent_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            outage_event_id TEXT NOT NULL,
            PRIMARY KEY (agent_id, device_id),
            FOREIGN KEY (agent_id, device_id) REFERENCES agent_devices (agent_id, device_id),
            FOREIGN KEY (agent_id, outage_event_id) REFERENCES simulated_alerts (agent_id, event_id)
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS alert_silences (
            agent_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            starts_at TEXT NOT NULL,
            ends_at TEXT NOT NULL,
            PRIMARY KEY (agent_id, device_id),
            FOREIGN KEY (agent_id, device_id) REFERENCES agent_devices (agent_id, device_id)
        )
    """)


def set_silence(
    connection: sqlite3.Connection,
    agent_id: str,
    device_id: str,
    minutes: int,
    *,
    now: datetime | None = None,
) -> str | None:
    now = now if now is not None else datetime.now(timezone.utc)
    if not 0 <= minutes <= 10080:
        raise ValueError("Informe uma pausa de 0 a 10080 minutos.")
    connection.execute("BEGIN IMMEDIATE")
    if connection.execute(
        "SELECT 1 FROM agent_devices WHERE agent_id = ? AND device_id = ?", (agent_id, device_id)
    ).fetchone() is None:
        raise ValueError("Dispositivo inexistente ou não vinculado ao agente.")

    current = now.isoformat()
    if minutes == 0:
        connection.execute("""
            UPDATE alert_silences SET ends_at = ?
            WHERE agent_id = ? AND device_id = ? AND starts_at <= ? AND ends_at > ?
        """, (current, agent_id, device_id, current, current))
        return None

    end = (now + timedelta(minutes=minutes)).isoformat()
    connection.execute("""
        INSERT INTO alert_silences VALUES (?, ?, ?, ?)
        ON CONFLICT (agent_id, device_id) DO UPDATE SET
            starts_at = CASE WHEN alert_silences.ends_at > excluded.starts_at
                             THEN alert_silences.starts_at ELSE excluded.starts_at END,
            ends_at = excluded.ends_at
    """, (agent_id, device_id, current, end))
    return end


def is_silenced(
    connection: sqlite3.Connection, agent_id: str, device_id: str, observed_at: str, received_at: str
) -> bool:
    silence = connection.execute("""
        SELECT starts_at, ends_at FROM alert_silences WHERE agent_id = ? AND device_id = ?
    """, (agent_id, device_id)).fetchone()
    if silence is None:
        return False
    starts_at, ends_at = silence
    return starts_at <= observed_at < ends_at or starts_at <= received_at < ends_at


def simulate_transition(
    connection: sqlite3.Connection,
    agent_id: str,
    event: dict,
    received_at: datetime,
    last_heartbeat: str | None,
) -> None:
    status = event["status"]
    observed_at = event["observed_at"]
    server_time = received_at.isoformat()
    if status not in ("online", "unavailable") or observed_at > server_time:
        return

    device_id = event["device_id"]
    event_id = event["event_id"]
    previous = connection.execute("""
        SELECT observed_at, event_id, status FROM events
        WHERE agent_id = ? AND device_id = ?
          AND status IN ('online', 'unavailable') AND observed_at <= ?
        ORDER BY observed_at DESC, event_id DESC LIMIT 1
    """, (agent_id, device_id, server_time)).fetchone()
    if previous is not None and (observed_at, event_id) <= previous[:2]:
        return

    active = connection.execute(
        "SELECT outage_event_id FROM active_alerts WHERE agent_id = ? AND device_id = ?",
        (agent_id, device_id),
    ).fetchone()
    fresh = (
        last_heartbeat is not None
        and last_heartbeat > (received_at - AGENT_STALE_AFTER).isoformat()
        and observed_at > (received_at - ALERT_MAX_AGE).isoformat()
        and not is_silenced(connection, agent_id, device_id, observed_at, server_time)
    )
    if status == "online":
        if active is None:
            return
        connection.execute(
            "DELETE FROM active_alerts WHERE agent_id = ? AND device_id = ?", (agent_id, device_id)
        )
        if fresh:
            connection.execute("""
                INSERT INTO simulated_alerts
                (agent_id, event_id, device_id, kind, observed_at, simulated_at, outage_event_id)
                VALUES (?, ?, ?, 'recovery', ?, ?, ?)
            """, (agent_id, event_id, device_id, observed_at, server_time, active[0]))
    elif fresh and active is None and (previous is None or previous[2] != status):
        connection.execute("""
            INSERT INTO simulated_alerts
            (agent_id, event_id, device_id, kind, observed_at, simulated_at)
            VALUES (?, ?, ?, 'outage', ?, ?)
        """, (agent_id, event_id, device_id, observed_at, server_time))
        connection.execute("""
            INSERT INTO active_alerts (agent_id, device_id, outage_event_id) VALUES (?, ?, ?)
        """, (agent_id, device_id, event_id))


def list_simulated_alerts(connection: sqlite3.Connection, limit: int) -> list[dict]:
    connection.row_factory = sqlite3.Row
    rows = connection.execute("""
        SELECT s.agent_id, s.device_id, s.event_id, s.kind, s.observed_at, s.simulated_at,
               s.outage_event_id, COALESCE(d.name, d.ip_address, d.device_id) AS device
        FROM simulated_alerts s
        JOIN agent_devices d ON d.agent_id = s.agent_id AND d.device_id = s.device_id
        ORDER BY s.simulated_at DESC, s.observed_at DESC, s.event_id DESC LIMIT ?
    """, (limit,))
    return [dict(row) for row in rows]
