import argparse
import json
from datetime import timedelta, timezone
from time import sleep
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .pg_api import configured_connections
from .telegram import TelegramDestination, formatted_message, send_message


def lock_sender(connection, tenant, agent):
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"telegram:{tenant}:{agent}",)
    )


def activate(connection, tenant, agent, destination, *, rebind=False):
    lock_sender(connection, tenant, agent)
    row = connection.execute("""
        INSERT INTO monitor.telegram_binding (tenant_id, agent_id, destination)
        SELECT tenant_id, id, %s FROM monitor.agents
        WHERE tenant_id = %s AND id = %s AND revoked_at IS NULL
        ON CONFLICT DO NOTHING
        RETURNING destination
    """, (destination.fingerprint, tenant, agent)).fetchone()
    if row is None:
        row = connection.execute("""
            SELECT b.destination FROM monitor.telegram_binding b
            JOIN monitor.agents a ON (a.tenant_id, a.id) = (b.tenant_id, b.agent_id)
            WHERE b.tenant_id = %s AND b.agent_id = %s AND a.revoked_at IS NULL
        """, (tenant, agent)).fetchone()
    if row is None:
        raise ValueError("Agente indisponível.")
    if row[0] == destination.fingerprint:
        return
    if not rebind:
        raise ValueError("Destino diferente do vinculado. Confirme a troca explicitamente.")
    if sending_pending(connection, tenant, agent):
        raise ValueError("Ainda há uma entrega em andamento. Aguarde e tente novamente.")
    connection.execute("""
        UPDATE monitor.telegram_binding SET destination = %s, enabled_at = clock_timestamp()
        WHERE tenant_id = %s AND agent_id = %s
    """, (destination.fingerprint, tenant, agent))


def sending_pending(connection, tenant, agent):
    connection.execute("""
        UPDATE monitor.telegram_delivery SET state = 'uncertain'
        WHERE tenant_id = %s AND agent_id = %s AND state = 'sending'
          AND attempted_at <= statement_timestamp() - interval '60 seconds'
    """, (tenant, agent))
    return connection.execute("""
        SELECT 1 FROM monitor.telegram_delivery
        WHERE tenant_id = %s AND agent_id = %s AND state = 'sending'
    """, (tenant, agent)).fetchone() is not None


def claim(connection, tenant, agent, destination):
    lock_sender(connection, tenant, agent)
    binding = connection.execute("""
        SELECT destination FROM monitor.telegram_binding WHERE tenant_id = %s AND agent_id = %s
    """, (tenant, agent)).fetchone()
    if binding != (destination.fingerprint,):
        raise ValueError("O destino mudou. Reinicie com o chat autorizado.")
    if sending_pending(connection, tenant, agent):
        return None
    with connection.cursor(row_factory=dict_row) as cursor:
        alert = cursor.execute("""
            SELECT s.event_id, s.kind, s.observed_at,
                   COALESCE(d.name, 'Dispositivo ' || left(d.id::text, 8)) AS device,
                   to_jsonb(s)->>'internet_started_at' AS internet_started_at,
                   to_jsonb(s)->'internet_quality' AS internet_quality,
                   (to_jsonb(s)->>'device_icmp_replies')::integer AS device_icmp_replies,
                   host(d.ip_address) AS ip,
                   to_jsonb(d)->>'inventory_mac' AS mac,
                   (t.retry_at > statement_timestamp()) AS waiting
            FROM monitor.alerts s
            JOIN monitor.telegram_binding b ON (b.tenant_id, b.agent_id) = (s.tenant_id, s.agent_id)
            JOIN monitor.agents a ON (a.tenant_id, a.id) = (s.tenant_id, s.agent_id)
            JOIN monitor.devices d ON (d.tenant_id, d.id) = (s.tenant_id, s.device_id)
            LEFT JOIN monitor.telegram_delivery t ON
                (t.tenant_id, t.agent_id, t.event_id) = (s.tenant_id, s.agent_id, s.event_id)
            LEFT JOIN monitor.telegram_delivery outage ON
                (outage.tenant_id, outage.agent_id, outage.event_id) = (s.tenant_id, s.agent_id, s.outage_event_id)
            WHERE s.tenant_id = %s AND s.agent_id = %s AND a.revoked_at IS NULL
              AND s.created_at >= b.enabled_at
              AND s.observed_at > statement_timestamp() - interval '180 seconds'
              AND (t.state IS NULL OR t.state = 'retry')
              AND (s.kind IN ('outage', 'discovery', 'internet_recovered', 'internet_quality', 'device_loss') OR outage.state = 'sent')
              AND NOT EXISTS (
                  SELECT 1 FROM monitor.alert_silences z WHERE (z.tenant_id, z.device_id) = (s.tenant_id, s.device_id)
                  AND (statement_timestamp() >= z.starts_at AND statement_timestamp() < z.ends_at)
              )
            ORDER BY s.created_at, s.event_id LIMIT 1
        """, (tenant, agent)).fetchone()
    if alert is None or alert["waiting"]:
        return None
    connection.execute("""
        INSERT INTO monitor.telegram_delivery (tenant_id, agent_id, event_id, state, attempted_at)
        VALUES (%s, %s, %s, 'sending', statement_timestamp())
        ON CONFLICT (tenant_id, agent_id, event_id) DO UPDATE
        SET state = 'sending', attempted_at = excluded.attempted_at, retry_at = NULL
    """, (tenant, agent, alert["event_id"]))
    alert["observed_at"] = alert["observed_at"].astimezone(timezone.utc).isoformat()
    return alert


def deliver(dsn, tenant, agent, destination):
    with psycopg.connect(dsn, connect_timeout=3) as connection:
        alert = claim(connection, tenant, agent, destination)
    if alert is None:
        return None
    result = send_message(destination, formatted_message(alert))
    retry = timedelta(seconds=result.retry_after) if result.retry_after else None
    with psycopg.connect(dsn, connect_timeout=3) as connection:
        connection.execute("""
            UPDATE monitor.telegram_delivery
            SET state = %s, message_id = %s, retry_at = statement_timestamp() + %s::interval
            WHERE tenant_id = %s AND agent_id = %s AND event_id = %s AND state = 'sending'
        """, (result.status, result.message_id, retry, tenant, agent, alert["event_id"]))
    return result


def main():
    parser = argparse.ArgumentParser(description="Enviar alertas PostgreSQL a um chat autorizado")
    parser.add_argument("tenant_id", type=UUID)
    parser.add_argument("agent_id", type=UUID)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--rebind", action="store_true", help="trocar o destino apenas para alertas novos")
    args = parser.parse_args()
    try:
        destination = TelegramDestination.from_environment()
        dsn = configured_connections().get(args.tenant_id)
        if dsn is None:
            raise ValueError("Empresa sem conexão configurada.")
        with psycopg.connect(dsn, connect_timeout=3) as connection:
            activate(connection, args.tenant_id, args.agent_id, destination, rebind=args.rebind)
        while True:
            result = deliver(dsn, args.tenant_id, args.agent_id, destination)
            if result:
                report = {"status": result.status, "message_id": result.message_id}
                if result.http_status is not None:
                    report["http_status"] = result.http_status
                print(json.dumps(report), flush=True)
            if result and result.status == "rejected":
                parser.exit(1)
            if args.once:
                return
            sleep(1 if result else 5)
    except KeyboardInterrupt:
        parser.exit(130)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except psycopg.Error:
        parser.exit(1, "Não foi possível processar a entrega.\n")


if __name__ == "__main__":
    main()
