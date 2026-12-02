BEGIN;
ALTER TABLE monitor.devices ADD COLUMN IF NOT EXISTS inventory_mac text;
ALTER TABLE monitor.devices ADD COLUMN IF NOT EXISTS inventory_state text
    CHECK (inventory_state IN ('confirmed', 'unconfirmed', 'conflict'));
ALTER TABLE monitor.devices ADD COLUMN IF NOT EXISTS inventory_hostname text;
ALTER TABLE monitor.devices ADD COLUMN IF NOT EXISTS inventory_updated_at timestamptz;
GRANT UPDATE (inventory_mac, inventory_state, inventory_hostname, inventory_updated_at)
    ON monitor.devices TO monitor_tenant_access;
COMMIT;
