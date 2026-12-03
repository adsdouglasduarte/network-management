BEGIN;
ALTER TABLE monitor.devices ADD COLUMN IF NOT EXISTS inventory_mac text;
ALTER TABLE monitor.devices ADD COLUMN IF NOT EXISTS inventory_state text
    CHECK (inventory_state IN ('confirmed', 'unconfirmed', 'conflict'));
ALTER TABLE monitor.devices ADD COLUMN IF NOT EXISTS inventory_hostname text;
ALTER TABLE monitor.devices ADD COLUMN IF NOT EXISTS inventory_updated_at timestamptz;
GRANT UPDATE (inventory_mac, inventory_state, inventory_hostname, inventory_updated_at)
    ON monitor.devices TO monitor_tenant_access;
ALTER TABLE monitor.alerts ADD COLUMN IF NOT EXISTS internet_started_at timestamptz;
ALTER TABLE monitor.alerts ADD COLUMN IF NOT EXISTS internet_quality jsonb;
CREATE TABLE IF NOT EXISTS monitor.internet_targets (
    tenant_id uuid NOT NULL,
    site_id uuid NOT NULL,
    targets jsonb NOT NULL CHECK (jsonb_typeof(targets) = 'array' AND jsonb_array_length(targets) <= 2),
    PRIMARY KEY (tenant_id, site_id),
    FOREIGN KEY (tenant_id, site_id) REFERENCES monitor.sites (tenant_id, id)
);
ALTER TABLE monitor.internet_targets ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.internet_targets FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_scope ON monitor.internet_targets;
CREATE POLICY tenant_scope ON monitor.internet_targets TO monitor_tenant_access
    USING (tenant_id = (SELECT monitor.tenant_scope()))
    WITH CHECK (tenant_id = (SELECT monitor.tenant_scope()));
GRANT SELECT, INSERT, UPDATE ON monitor.internet_targets TO monitor_tenant_access;
ALTER TABLE monitor.alerts ADD COLUMN IF NOT EXISTS device_icmp_replies smallint;
CREATE TABLE IF NOT EXISTS monitor.device_icmp_quality (
    tenant_id uuid NOT NULL,
    device_id uuid NOT NULL,
    observed_at timestamptz NOT NULL,
    partial_loss boolean NOT NULL,
    alerted boolean NOT NULL,
    PRIMARY KEY (tenant_id, device_id),
    FOREIGN KEY (tenant_id, device_id) REFERENCES monitor.devices (tenant_id, id)
);
ALTER TABLE monitor.device_icmp_quality ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.device_icmp_quality FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_scope ON monitor.device_icmp_quality;
CREATE POLICY tenant_scope ON monitor.device_icmp_quality TO monitor_tenant_access
    USING (tenant_id = (SELECT monitor.tenant_scope()))
    WITH CHECK (tenant_id = (SELECT monitor.tenant_scope()));
GRANT SELECT, INSERT, UPDATE ON monitor.device_icmp_quality TO monitor_tenant_access;
ALTER TABLE monitor.alerts DROP CONSTRAINT IF EXISTS alerts_kind_check;
ALTER TABLE monitor.alerts ADD CONSTRAINT alerts_kind_check
    CHECK (kind IN ('outage', 'recovery', 'discovery', 'internet_recovered', 'internet_quality', 'device_loss'));
COMMIT;
