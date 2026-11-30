BEGIN;

CREATE ROLE monitor_tenant_access NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE SCHEMA monitor;
REVOKE ALL ON SCHEMA monitor FROM PUBLIC;
GRANT USAGE ON SCHEMA monitor TO monitor_tenant_access;

CREATE TABLE monitor.tenants (
    id uuid PRIMARY KEY,
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 128)
);

CREATE TABLE monitor.users (
    id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE CHECK (length(btrim(email)) BETWEEN 1 AND 254)
);

CREATE TABLE monitor.memberships (
    tenant_id uuid NOT NULL REFERENCES monitor.tenants (id),
    user_id uuid NOT NULL REFERENCES monitor.users (id),
    role text NOT NULL CHECK (role IN ('owner', 'technician', 'viewer')),
    PRIMARY KEY (tenant_id, user_id)
);

CREATE TABLE monitor.sites (
    tenant_id uuid NOT NULL REFERENCES monitor.tenants (id),
    id uuid NOT NULL,
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 128),
    PRIMARY KEY (tenant_id, id)
);

CREATE TABLE monitor.agents (
    tenant_id uuid NOT NULL,
    site_id uuid NOT NULL,
    id uuid NOT NULL,
    token_digest text NOT NULL UNIQUE CHECK (token_digest ~ '^[0-9a-f]{64}$'),
    revoked_at timestamptz,
    PRIMARY KEY (tenant_id, id),
    UNIQUE (tenant_id, site_id, id),
    FOREIGN KEY (tenant_id, site_id) REFERENCES monitor.sites (tenant_id, id)
);

CREATE TABLE monitor.devices (
    tenant_id uuid NOT NULL,
    site_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    id uuid NOT NULL,
    name text,
    ip_address inet CHECK (masklen(ip_address) = CASE family(ip_address) WHEN 4 THEN 32 ELSE 128 END),
    PRIMARY KEY (tenant_id, id),
    FOREIGN KEY (tenant_id, site_id, agent_id) REFERENCES monitor.agents (tenant_id, site_id, id)
);

CREATE INDEX devices_by_agent ON monitor.devices (tenant_id, site_id, agent_id);

-- The trusted operator owns the mapping. A setting or a request parameter cannot change it.
CREATE TABLE monitor.role_bindings (
    role_name name PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES monitor.tenants (id)
);
REVOKE ALL ON monitor.role_bindings FROM PUBLIC, monitor_tenant_access;

CREATE FUNCTION monitor.tenant_scope() RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog
AS $$
    SELECT tenant_id FROM monitor.role_bindings WHERE role_name = session_user
$$;
REVOKE ALL ON FUNCTION monitor.tenant_scope() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION monitor.tenant_scope() TO monitor_tenant_access;

ALTER TABLE monitor.tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.tenants FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON monitor.tenants TO monitor_tenant_access
    USING (id = (SELECT monitor.tenant_scope()));

ALTER TABLE monitor.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.users FORCE ROW LEVEL SECURITY;
CREATE POLICY member_profiles ON monitor.users FOR SELECT TO monitor_tenant_access
    USING (EXISTS (
        SELECT 1 FROM monitor.memberships AS member
        WHERE member.user_id = users.id AND member.tenant_id = (SELECT monitor.tenant_scope())
    ));

ALTER TABLE monitor.memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.memberships FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON monitor.memberships TO monitor_tenant_access
    USING (tenant_id = (SELECT monitor.tenant_scope()));

ALTER TABLE monitor.sites ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.sites FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON monitor.sites TO monitor_tenant_access
    USING (tenant_id = (SELECT monitor.tenant_scope()))
    WITH CHECK (tenant_id = (SELECT monitor.tenant_scope()));

ALTER TABLE monitor.agents ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.agents FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON monitor.agents TO monitor_tenant_access
    USING (tenant_id = (SELECT monitor.tenant_scope()));

ALTER TABLE monitor.devices ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.devices FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON monitor.devices TO monitor_tenant_access
    USING (tenant_id = (SELECT monitor.tenant_scope()))
    WITH CHECK (tenant_id = (SELECT monitor.tenant_scope()));

GRANT SELECT ON monitor.tenants, monitor.users, monitor.memberships, monitor.sites, monitor.devices
    TO monitor_tenant_access;
GRANT SELECT (tenant_id, site_id, id, revoked_at) ON monitor.agents TO monitor_tenant_access;
GRANT INSERT ON monitor.sites, monitor.devices TO monitor_tenant_access;
GRANT UPDATE (name) ON monitor.sites TO monitor_tenant_access;
GRANT UPDATE (name, ip_address) ON monitor.devices TO monitor_tenant_access;

COMMIT;
