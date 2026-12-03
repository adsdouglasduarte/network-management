from datetime import timedelta, timezone
from uuid import uuid4

import psycopg

from .api import DeviceEvent, EventBatch, RequestError, SnapshotBatch, invalid_credentials


from .pg_alerts import record_alert
from .storage import event_fingerprint


def ingest_batch(dsn, tenant, digest, batch: EventBatch | SnapshotBatch):
    with psycopg.connect(dsn, connect_timeout=3) as connection:
        connection.execute("SELECT pg_advisory_xact_lock_shared(41062026)")
        agent = connection.execute(
            "SELECT * FROM monitor.lock_ingesting_agent(%s, %s)", (tenant, digest)
        ).fetchone()
        if agent is None:
            raise invalid_credentials()

        scope = (tenant, *agent)
        expired = []
        items = batch.events if isinstance(batch, EventBatch) else batch.snapshots
        is_event_batch = isinstance(batch, EventBatch)
        if is_event_batch:
            items = sorted(items, key=lambda item: (item.observed_at, item.event_id))
        for item in items:
            key = (*scope, item.device_id)
            device = connection.execute("""
                SELECT 1 FROM monitor.devices
                WHERE tenant_id = %s AND site_id = %s AND agent_id = %s AND id = %s
            """, key).fetchone()
            if device is None:
                raise RequestError(404, "not_found", "Dispositivo fora do escopo ou inexistente")
            if isinstance(item, DeviceEvent):
                if store_event(connection, key, item, live=True):
                    expired.append(item.event_id)
            else:
                store_snapshot(connection, key, item)
    acknowledged = [item.event_id for item in batch.events] if is_event_batch else [
        item.device_id for item in batch.snapshots
    ]
    return list(dict.fromkeys(acknowledged)), list(dict.fromkeys(expired))


def store_event(connection, key, event: DeviceEvent, *, live: bool = False) -> bool:
    tenant, site, agent, device = key
    fields = (site, device, event.observed_at, event.type, event.status)
    previous = connection.execute("""
        SELECT site_id, device_id, observed_at, type, status FROM monitor.device_events
        WHERE tenant_id = %s AND agent_id = %s AND event_id = %s
    """, (tenant, agent, event.event_id)).fetchone()
    if previous is None:
        receipt = connection.execute("""
            SELECT fingerprint FROM monitor.expired_event_receipts
            WHERE tenant_id = %s AND agent_id = %s AND event_id = %s
        """, (tenant, agent, event.event_id)).fetchone()
        if receipt is not None:
            fingerprint = event_fingerprint(
                str(device), event.observed_at.astimezone(timezone.utc).isoformat(), event.type, event.status
            )
            if fingerprint != receipt[0]:
                raise RequestError(409, "event_conflict", "Identificador expirado com conteúdo diferente")
            return True
        if live:
            cutoff, = connection.execute("SELECT monitor.current_event_cutoff()").fetchone()
            if cutoff is not None and event.observed_at < cutoff:
                fingerprint = event_fingerprint(
                    str(device), event.observed_at.astimezone(timezone.utc).isoformat(), event.type, event.status
                )
                connection.execute("""
                    INSERT INTO monitor.expired_event_receipts VALUES (%s, %s, %s, %s)
                """, (tenant, agent, event.event_id, fingerprint))
                return True
            record_alert(connection, key, event)
        connection.execute("""
            INSERT INTO monitor.device_events
            (tenant_id, site_id, agent_id, device_id, event_id, observed_at, type, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """, (*key, event.event_id, event.observed_at, event.type, event.status))
    elif previous != fields:
        raise RequestError(409, "event_conflict", "Identificador reutilizado com conteúdo diferente")
    return False


def store_snapshot(connection, key, item):
    result = connection.execute("""
        INSERT INTO monitor.device_snapshots
        (tenant_id, site_id, agent_id, device_id, observed_at, status, latency_ms)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (tenant_id, device_id) DO UPDATE SET
            observed_at = excluded.observed_at, status = excluded.status,
            latency_ms = excluded.latency_ms
        WHERE excluded.observed_at > device_snapshots.observed_at
    """, (*key, item.observed_at, item.status, item.latency_ms))
    if result.rowcount == 1 and item.status == "online" and item.icmp_replies is not None:
        record_device_loss(connection, key, item)



def record_device_loss(connection, key, item):
    tenant, site, agent, device = key
    now, heartbeat = connection.execute("""
        SELECT statement_timestamp(), last_heartbeat FROM monitor.agents
        WHERE tenant_id=%s AND id=%s
    """, (tenant, agent)).fetchone()
    fresh = timedelta(seconds=180)
    if heartbeat is None or not timedelta(0) <= now - item.observed_at < fresh or now - heartbeat >= fresh:
        return
    previous = connection.execute("""
        SELECT observed_at, partial_loss, alerted FROM monitor.device_icmp_quality
        WHERE tenant_id=%s AND device_id=%s
    """, (tenant, device)).fetchone()
    partial = item.icmp_replies < 5
    alerted = bool(partial and previous and previous[2])
    repeated = previous and previous[1] and timedelta(0) < item.observed_at - previous[0] <= timedelta(seconds=105)
    if partial and repeated and not alerted:
        alert = connection.execute("""
            INSERT INTO monitor.alerts
                (tenant_id, site_id, agent_id, device_id, event_id, kind, observed_at, device_icmp_replies)
            SELECT %s,%s,%s,%s,%s,'device_loss',%s,%s WHERE NOT EXISTS (
                SELECT 1 FROM monitor.alert_silences
                WHERE tenant_id=%s AND device_id=%s AND starts_at <= %s AND ends_at > %s
            )
        """, (*key, uuid4(), item.observed_at, item.icmp_replies, tenant, device, now, now))
        alerted = alert.rowcount == 1
    connection.execute("""
        INSERT INTO monitor.device_icmp_quality
            (tenant_id, device_id, observed_at, partial_loss, alerted) VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (tenant_id, device_id) DO UPDATE SET
            observed_at=excluded.observed_at, partial_loss=excluded.partial_loss, alerted=excluded.alerted
    """, (tenant, device, item.observed_at, partial, alerted))
