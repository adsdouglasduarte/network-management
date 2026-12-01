BEGIN;

CREATE TABLE monitor.http_sessions (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    user_id uuid NOT NULL,
    token_digest text NOT NULL UNIQUE CHECK (token_digest ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    FOREIGN KEY (tenant_id, user_id) REFERENCES monitor.memberships (tenant_id, user_id)
);

ALTER TABLE monitor.http_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.http_sessions FORCE ROW LEVEL SECURITY;
REVOKE ALL ON monitor.http_sessions FROM PUBLIC, monitor_tenant_access;

CREATE FUNCTION monitor.authenticate_http_session(p_digest text)
RETURNS TABLE (tenant_id uuid, user_id uuid, member_role text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog
AS $$
    SELECT session.tenant_id, session.user_id, member.role
    FROM monitor.http_sessions AS session
    JOIN monitor.memberships AS member USING (tenant_id, user_id)
    WHERE session.tenant_id = monitor.tenant_scope()
      AND session.token_digest = p_digest
      AND session.revoked_at IS NULL
      AND session.expires_at > statement_timestamp()
$$;
REVOKE ALL ON FUNCTION monitor.authenticate_http_session(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION monitor.authenticate_http_session(text) TO monitor_tenant_access;

COMMIT;
