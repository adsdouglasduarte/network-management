def record_alert(connection, key, event):
    if event.status not in ("online", "unavailable"):
        return
    tenant, site, agent, device = key
    now, heartbeat = connection.execute("""
        SELECT statement_timestamp(), last_heartbeat FROM monitor.agents
        WHERE tenant_id = %s AND id = %s
    """, (tenant, agent)).fetchone()
    if event.observed_at > now:
        return
    previous = connection.execute("""
        SELECT observed_at, event_id, status FROM monitor.device_events
        WHERE tenant_id = %s AND site_id = %s AND agent_id = %s AND device_id = %s
          AND status IN ('online','unavailable') AND observed_at <= %s
        ORDER BY observed_at DESC, event_id DESC LIMIT 1
    """, (*key, now)).fetchone()
    if previous and (event.observed_at, event.event_id) <= previous[:2]:
        return
    active = connection.execute("""
        SELECT event_id FROM monitor.active_alerts WHERE tenant_id = %s AND device_id = %s
    """, (tenant, device)).fetchone()
    silenced = connection.execute("""
        SELECT 1 FROM monitor.alert_silences WHERE tenant_id = %s AND device_id = %s
          AND ((starts_at <= %s AND ends_at > %s) OR (starts_at <= %s AND ends_at > %s))
    """, (tenant, device, now, now, event.observed_at, event.observed_at)).fetchone()
    fresh = (
        heartbeat is not None and (now - heartbeat).total_seconds() < 180
        and (now - event.observed_at).total_seconds() < 180 and silenced is None
    )
    if event.status == "online" and active:
        connection.execute("""
            DELETE FROM monitor.active_alerts WHERE tenant_id = %s AND device_id = %s
        """, (tenant, device))
        if fresh:
            insert_alert(connection, key, event, "recovery", active[0])
    if event.status == "unavailable" and fresh and not active and (not previous or previous[2] != "unavailable"):
        insert_alert(connection, key, event, "outage", None)
        connection.execute("""
            INSERT INTO monitor.active_alerts (tenant_id, agent_id, device_id, event_id)
            VALUES (%s, %s, %s, %s)
        """, (tenant, agent, device, event.event_id))


def insert_alert(connection, key, event, kind, outage):
    connection.execute("""
        INSERT INTO monitor.alerts
            (tenant_id, site_id, agent_id, device_id, event_id, kind, observed_at, outage_event_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """, (*key, event.event_id, kind, event.observed_at, outage))


def set_silence(connection, tenant, device, minutes):
    if not 0 <= minutes <= 10080:
        raise ValueError("Informe uma pausa de 0 a 10080 minutos.")
    if connection.execute(
        "SELECT 1 FROM monitor.devices WHERE tenant_id = %s AND id = %s", (tenant, device)
    ).fetchone() is None:
        raise ValueError("Dispositivo inexistente neste escopo.")
    if not minutes:
        connection.execute("""
            UPDATE monitor.alert_silences SET ends_at = statement_timestamp()
            WHERE tenant_id = %s AND device_id = %s AND ends_at > statement_timestamp()
        """, (tenant, device))
        return None
    end, = connection.execute("""
        INSERT INTO monitor.alert_silences (tenant_id, device_id, starts_at, ends_at)
        VALUES (%s, %s, statement_timestamp(), statement_timestamp() + make_interval(mins => %s))
        ON CONFLICT (tenant_id, device_id) DO UPDATE SET
            starts_at = CASE WHEN alert_silences.ends_at > excluded.starts_at THEN alert_silences.starts_at
                             ELSE excluded.starts_at END,
            ends_at = excluded.ends_at
        RETURNING ends_at
    """, (tenant, device, minutes)).fetchone()
    return end


def main():
    import argparse
    import os
    from uuid import UUID

    import psycopg

    parser = argparse.ArgumentParser(description="Pausar alertas de um dispositivo no PostgreSQL")
    parser.add_argument("tenant_id", type=UUID)
    parser.add_argument("device_id", type=UUID)
    parser.add_argument("--minutes", type=int, required=True, help="0 encerra a pausa")
    args = parser.parse_args()
    dsn = os.environ.get("MONITOR_PG_ADMIN_DSN")
    if not dsn:
        parser.error("configure MONITOR_PG_ADMIN_DSN no terminal administrativo")
    try:
        with psycopg.connect(dsn, connect_timeout=3) as connection:
            end = set_silence(connection, args.tenant_id, args.device_id, args.minutes)
        print(f"Pausa até {end.isoformat()}" if end else "Pausa encerrada.")
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    except psycopg.Error:
        parser.exit(1, "Não foi possível atualizar a pausa.\n")


if __name__ == "__main__":
    main()
