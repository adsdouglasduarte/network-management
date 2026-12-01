BEGIN;

ALTER TABLE monitor.agents ADD COLUMN last_heartbeat timestamptz;
ALTER TABLE monitor.agents ADD COLUMN agent_version text CHECK (length(agent_version) BETWEEN 1 AND 64);

CREATE FUNCTION monitor.receive_agent_heartbeat(p_tenant uuid, p_digest text, p_version text)
RETURNS timestamptz
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog
AS $$
    UPDATE monitor.agents
    SET last_heartbeat = clock_timestamp(), agent_version = p_version
    WHERE tenant_id = p_tenant AND tenant_id = monitor.tenant_scope()
      AND token_digest = p_digest AND revoked_at IS NULL
    RETURNING last_heartbeat
$$;
REVOKE ALL ON FUNCTION monitor.receive_agent_heartbeat(uuid, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION monitor.receive_agent_heartbeat(uuid, text, text) TO monitor_tenant_access;

COMMIT;
