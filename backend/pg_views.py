
from .api import RequestError
from .queries import Reader


def position(scope: Reader, purpose: str, cursor: str | None, size: int):
    if cursor is None:
        return [None] * size
    try:
        return scope.decode(purpose, cursor, size)
    except ValueError as exc:
        raise RequestError(422, "validation_error", "Cursor inválido.") from exc


def devices(connection, tenant, site, after, limit, *, device_id=None):
    return connection.execute("""
        SELECT d.id AS device_id, d.site_id,
            COALESCE(d.name, to_jsonb(d)->>'inventory_hostname') AS name,
            host(d.ip_address) AS ip_address, to_jsonb(d)->>'inventory_mac' AS mac,
            to_jsonb(d)->>'inventory_state' AS identity_state,
            CASE WHEN a.revoked_at IS NOT NULL OR a.last_heartbeat IS NULL
                       OR a.last_heartbeat <= statement_timestamp() - interval '180 seconds'
                 THEN 'unknown'
                 WHEN to_jsonb(d)->>'inventory_state' IN ('conflict', 'unconfirmed') THEN 'unknown'
                 WHEN (to_jsonb(d)->>'inventory_updated_at')::timestamptz > greatest(s.observed_at, e.observed_at) THEN 'unknown'
                 WHEN s.observed_at IS NOT NULL AND (e.observed_at IS NULL OR s.observed_at >= e.observed_at)
                 THEN s.status ELSE COALESCE(e.status, 'unknown') END AS status,
            greatest(s.observed_at, e.observed_at) AS last_observed_at,
            CASE WHEN e.observed_at IS NULL OR s.observed_at >= e.observed_at THEN s.latency_ms END AS latency_ms
        FROM monitor.devices d
        JOIN monitor.agents a ON (a.tenant_id, a.id) = (d.tenant_id, d.agent_id)
        LEFT JOIN monitor.device_snapshots s ON (s.tenant_id, s.device_id) = (d.tenant_id, d.id)
        LEFT JOIN LATERAL (
            SELECT observed_at, status FROM monitor.device_events
            WHERE tenant_id = d.tenant_id AND site_id = d.site_id
              AND agent_id = d.agent_id AND device_id = d.id
            ORDER BY observed_at DESC, event_id DESC LIMIT 1
        ) e ON true
        WHERE d.tenant_id = %s AND d.site_id = %s AND (%s::uuid IS NULL OR d.id > %s)
          AND (%s::uuid IS NULL OR d.id = %s)
        ORDER BY d.id LIMIT %s
    """, (tenant, site, after, after, device_id, device_id, limit)).fetchall()


def incidents(connection, tenant, site, device, before_at, before_id, limit):
    return connection.execute("""
        WITH samples AS (
            SELECT event_id, device_id, status, observed_at,
                   lag(status) OVER (PARTITION BY device_id ORDER BY observed_at, event_id) AS previous
            FROM monitor.device_events WHERE tenant_id = %s AND site_id = %s
              AND (%s::uuid IS NULL OR device_id = %s)
              AND status IN ('online','unavailable')
        ), transitions AS (
            SELECT *, lead(observed_at) OVER (PARTITION BY device_id ORDER BY observed_at, event_id) AS closed_at
            FROM samples WHERE previous IS DISTINCT FROM status
        )
        SELECT event_id AS incident_id, device_id, %s::uuid AS site_id,
               observed_at AS opened_at, closed_at
        FROM transitions WHERE status = 'unavailable'
          AND (%s::timestamptz IS NULL OR (observed_at, event_id) < (%s, %s))
        ORDER BY observed_at DESC, event_id DESC LIMIT %s
    """, (tenant, site, device, device, site, before_at, before_at, before_id, limit)).fetchall()
