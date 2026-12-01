BEGIN;
CREATE TABLE monitor.alerts (
    tenant_id uuid NOT NULL,
    site_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    device_id uuid NOT NULL,
    event_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('outage', 'recovery')),
    observed_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    outage_event_id uuid,
    PRIMARY KEY (tenant_id, agent_id, event_id),
    FOREIGN KEY (tenant_id, site_id, agent_id, device_id)
        REFERENCES monitor.devices (tenant_id, site_id, agent_id, id)
);
CREATE TABLE monitor.alert_silences (
    tenant_id uuid NOT NULL,
    device_id uuid NOT NULL,
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, device_id),
    FOREIGN KEY (tenant_id, device_id) REFERENCES monitor.devices (tenant_id, id)
);
CREATE TABLE monitor.active_alerts (
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    device_id uuid NOT NULL,
    event_id uuid NOT NULL,
    PRIMARY KEY (tenant_id, device_id),
    FOREIGN KEY (tenant_id, agent_id, event_id)
        REFERENCES monitor.alerts (tenant_id, agent_id, event_id)
);
CREATE TABLE monitor.audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES monitor.tenants (id),
    action text NOT NULL,
    subject_id uuid NOT NULL,
    actor name NOT NULL DEFAULT session_user,
    actor_user_id uuid,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE monitor.retention_state (
    id boolean PRIMARY KEY CHECK (id),
    cutoff timestamptz NOT NULL
);
CREATE TABLE monitor.agent_rate (
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    bucket timestamptz NOT NULL,
    requests integer NOT NULL,
    PRIMARY KEY (tenant_id, agent_id),
    FOREIGN KEY (tenant_id, agent_id) REFERENCES monitor.agents (tenant_id, id)
);
CREATE TABLE monitor.telegram_delivery (
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    event_id uuid NOT NULL,
    state text NOT NULL CHECK (state IN ('sending','sent','retry','uncertain','rejected')),
    attempted_at timestamptz NOT NULL,
    retry_at timestamptz,
    message_id bigint,
    PRIMARY KEY (tenant_id, agent_id, event_id),
    FOREIGN KEY (tenant_id, agent_id, event_id)
        REFERENCES monitor.alerts (tenant_id, agent_id, event_id)
);
CREATE TABLE monitor.telegram_binding (
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    destination text NOT NULL,
    enabled_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, agent_id),
    FOREIGN KEY (tenant_id, agent_id) REFERENCES monitor.agents (tenant_id, id)
);

DO $$
DECLARE relation text;
BEGIN
    FOREACH relation IN ARRAY ARRAY['alerts', 'alert_silences', 'active_alerts', 'audit_log', 'telegram_delivery', 'telegram_binding']
    LOOP
        EXECUTE format('ALTER TABLE monitor.%I ENABLE ROW LEVEL SECURITY', relation);
        EXECUTE format('ALTER TABLE monitor.%I FORCE ROW LEVEL SECURITY', relation);
        EXECUTE format('CREATE POLICY tenant_scope ON monitor.%I TO monitor_tenant_access
            USING (tenant_id = (SELECT monitor.tenant_scope()))
            WITH CHECK (tenant_id = (SELECT monitor.tenant_scope()))', relation);
    END LOOP;
END $$;

GRANT SELECT (last_heartbeat) ON monitor.agents TO monitor_tenant_access;
GRANT SELECT ON monitor.alert_silences TO monitor_tenant_access;
GRANT SELECT, INSERT ON monitor.alerts TO monitor_tenant_access;
GRANT SELECT, INSERT, DELETE ON monitor.active_alerts TO monitor_tenant_access;
GRANT SELECT, INSERT, UPDATE ON monitor.telegram_delivery TO monitor_tenant_access;
GRANT SELECT, INSERT ON monitor.telegram_binding TO monitor_tenant_access;

CREATE FUNCTION monitor.audit_mutation() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    INSERT INTO monitor.audit_log (tenant_id, action, subject_id, actor_user_id)
    VALUES (NEW.tenant_id, TG_ARGV[0], NEW.id,
            NULLIF(current_setting('monitor.actor_user_id', true), '')::uuid);
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION monitor.audit_mutation() FROM PUBLIC;
CREATE TRIGGER audit_device AFTER INSERT ON monitor.devices
    FOR EACH ROW EXECUTE FUNCTION monitor.audit_mutation('device_created');
CREATE TRIGGER audit_agent_token AFTER UPDATE OF token_digest ON monitor.agents
    FOR EACH ROW WHEN (OLD.token_digest IS DISTINCT FROM NEW.token_digest)
    EXECUTE FUNCTION monitor.audit_mutation('agent_token_rotated');
CREATE TRIGGER audit_agent_revocation AFTER UPDATE OF revoked_at ON monitor.agents
    FOR EACH ROW WHEN (OLD.revoked_at IS DISTINCT FROM NEW.revoked_at)
    EXECUTE FUNCTION monitor.audit_mutation('agent_revoked');
CREATE TRIGGER audit_session_issue AFTER INSERT ON monitor.http_sessions
    FOR EACH ROW EXECUTE FUNCTION monitor.audit_mutation('session_issued');
CREATE TRIGGER audit_session_revoke AFTER UPDATE OF revoked_at ON monitor.http_sessions
    FOR EACH ROW WHEN (OLD.revoked_at IS DISTINCT FROM NEW.revoked_at)
    EXECUTE FUNCTION monitor.audit_mutation('session_revoked');

CREATE FUNCTION monitor.consume_agent_request(p_tenant uuid, p_digest text)
RETURNS integer LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    agent uuid;
    bucket_now timestamptz := date_trunc('minute', clock_timestamp());
    total integer;
BEGIN
    SELECT a.id INTO agent FROM monitor.agents a
    WHERE a.tenant_id = p_tenant AND a.tenant_id = monitor.tenant_scope()
      AND a.token_digest = p_digest AND a.revoked_at IS NULL;
    IF agent IS NULL THEN RETURN NULL; END IF;
    INSERT INTO monitor.agent_rate VALUES (p_tenant, agent, bucket_now, 1)
    ON CONFLICT (tenant_id, agent_id) DO UPDATE SET
        bucket = GREATEST(agent_rate.bucket, excluded.bucket),
        requests = CASE WHEN agent_rate.bucket >= excluded.bucket
                        THEN LEAST(agent_rate.requests + 1, 121) ELSE 1 END
    RETURNING requests, bucket INTO total, bucket_now;
    IF total > 120 THEN
        RETURN GREATEST(1, ceil(extract(epoch FROM bucket_now + interval '1 minute' - clock_timestamp()))::integer);
    END IF;
    RETURN 0;
END $$;
REVOKE ALL ON FUNCTION monitor.consume_agent_request(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION monitor.consume_agent_request(uuid, text) TO monitor_tenant_access;

CREATE FUNCTION monitor.current_event_cutoff() RETURNS timestamptz
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT cutoff FROM monitor.retention_state WHERE id
$$;
REVOKE ALL ON FUNCTION monitor.current_event_cutoff() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION monitor.current_event_cutoff() TO monitor_tenant_access;
CREATE POLICY tenant_receipt_write ON monitor.expired_event_receipts FOR INSERT TO monitor_tenant_access
    WITH CHECK (tenant_id = (SELECT monitor.tenant_scope()));
GRANT INSERT ON monitor.expired_event_receipts TO monitor_tenant_access;

COMMIT;
