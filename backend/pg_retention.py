import argparse
import os
from datetime import datetime, timedelta, timezone
from time import sleep

import psycopg

from .retention import CLEANUP_INTERVAL, retention_days
from .storage import event_fingerprint


def cleanup(connection, cutoff: datetime) -> int:
    connection.execute("SELECT pg_advisory_xact_lock(41062026)")
    previous = connection.execute("SELECT cutoff FROM monitor.retention_state WHERE id").fetchone()
    if previous is not None and previous[0] >= cutoff:
        return 0
    connection.execute("""
        INSERT INTO monitor.retention_state VALUES (true, %s)
        ON CONFLICT (id) DO UPDATE SET cutoff = excluded.cutoff
    """, (cutoff,))
    rows = connection.execute("""
        WITH older AS (
            SELECT *, row_number() OVER (
                PARTITION BY tenant_id, device_id ORDER BY observed_at DESC, event_id DESC
            ) AS latest
            FROM monitor.device_events WHERE observed_at < %s
        ), relevant AS (
            SELECT *, lag(status) OVER (
                PARTITION BY tenant_id, device_id ORDER BY observed_at, event_id
            ) AS previous
            FROM older WHERE status IN ('online','unavailable')
        ), anchors AS (
            SELECT tenant_id, agent_id, event_id,
                   row_number() OVER (PARTITION BY tenant_id, device_id ORDER BY observed_at DESC, event_id DESC) AS n
            FROM relevant WHERE previous IS DISTINCT FROM status
        )
        DELETE FROM monitor.device_events AS event USING older
        WHERE (event.tenant_id, event.agent_id, event.event_id) = (older.tenant_id, older.agent_id, older.event_id)
          AND older.latest > 1 AND NOT EXISTS (
              SELECT 1 FROM anchors
              WHERE (anchors.tenant_id, anchors.agent_id, anchors.event_id) =
                    (event.tenant_id, event.agent_id, event.event_id) AND anchors.n = 1
          )
        RETURNING event.tenant_id, event.agent_id, event.event_id,
                  event.device_id, event.observed_at, event.type, event.status
    """, (cutoff,)).fetchall()
    if rows:
        with connection.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO monitor.expired_event_receipts VALUES (%s, %s, %s, %s)
            """, [
                (tenant, agent, event, event_fingerprint(
                    str(device), observed.astimezone(timezone.utc).isoformat(), kind, status,
                ))
                for tenant, agent, event, device, observed, kind, status in rows
            ])
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description="Executar retenção do PostgreSQL")
    parser.add_argument("--loop", action="store_true", help="repetir a cada hora")
    args = parser.parse_args()
    dsn = os.environ.get("MONITOR_PG_ADMIN_DSN")
    if not dsn:
        parser.error("configure MONITOR_PG_ADMIN_DSN no terminal administrativo")
    try:
        days = retention_days()
        while True:
            with psycopg.connect(dsn, connect_timeout=3) as connection:
                count = cleanup(connection, datetime.now(timezone.utc) - timedelta(days=days))
            print(f"Eventos expirados: {count}", flush=True)
            if not args.loop:
                return
            sleep(CLEANUP_INTERVAL)
    except KeyboardInterrupt:
        parser.exit(130)
    except (psycopg.Error, ValueError):
        parser.exit(1, "A rotina de retenção falhou.\n")


if __name__ == "__main__":
    main()
