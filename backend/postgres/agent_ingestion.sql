BEGIN;

ALTER TABLE monitor.devices ADD UNIQUE (tenant_id, site_id, agent_id, id);

CREATE TABLE monitor.device_events (
    tenant_id uuid NOT NULL,
    site_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    device_id uuid NOT NULL,
    event_id uuid NOT NULL,
    observed_at timestamptz NOT NULL,
    type text NOT NULL CHECK (type = 'status_changed'),
    status text NOT NULL CHECK (status IN ('unknown', 'online', 'unavailable', 'degraded')),
    PRIMARY KEY (tenant_id, agent_id, event_id),
    FOREIGN KEY (tenant_id, site_id, agent_id, device_id)
        REFERENCES monitor.devices (tenant_id, site_id, agent_id, id)
);
CREATE INDEX device_events_history ON monitor.device_events
    (tenant_id, site_id, agent_id, device_id, observed_at DESC, event_id DESC);

CREATE TABLE monitor.device_snapshots (
    tenant_id uuid NOT NULL,
    site_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    device_id uuid NOT NULL,
    observed_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('unknown', 'online', 'unavailable', 'degraded')),
    latency_ms double precision CHECK (latency_ms >= 0 AND latency_ms < 'Infinity'::double precision),
    PRIMARY KEY (tenant_id, device_id),
    FOREIGN KEY (tenant_id, site_id, agent_id, device_id)
        REFERENCES monitor.devices (tenant_id, site_id, agent_id, id)
);

ALTER TABLE monitor.device_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.device_events FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON monitor.device_events TO monitor_tenant_access
    USING (tenant_id = (SELECT monitor.tenant_scope()))
    WITH CHECK (tenant_id = (SELECT monitor.tenant_scope()));

ALTER TABLE monitor.device_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.device_snapshots FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON monitor.device_snapshots TO monitor_tenant_access
    USING (tenant_id = (SELECT monitor.tenant_scope()))
    WITH CHECK (tenant_id = (SELECT monitor.tenant_scope()));

GRANT SELECT, INSERT ON monitor.device_events, monitor.device_snapshots TO monitor_tenant_access;
GRANT UPDATE (observed_at, status, latency_ms) ON monitor.device_snapshots TO monitor_tenant_access;

CREATE FUNCTION monitor.lock_ingesting_agent(p_tenant uuid, p_digest text)
RETURNS TABLE (site_id uuid, agent_id uuid)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog
AS $$
    SELECT a.site_id, a.id FROM monitor.agents AS a
    WHERE a.tenant_id = p_tenant AND a.tenant_id = monitor.tenant_scope()
      AND a.token_digest = p_digest AND a.revoked_at IS NULL
    FOR NO KEY UPDATE OF a
$$;
REVOKE ALL ON FUNCTION monitor.lock_ingesting_agent(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION monitor.lock_ingesting_agent(uuid, text) TO monitor_tenant_access;

COMMIT;
