BEGIN;
CREATE TABLE monitor.expired_event_receipts (
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    event_id uuid NOT NULL,
    fingerprint bytea NOT NULL CHECK (octet_length(fingerprint) = 32),
    PRIMARY KEY (tenant_id, agent_id, event_id),
    FOREIGN KEY (tenant_id, agent_id) REFERENCES monitor.agents (tenant_id, id)
);
ALTER TABLE monitor.expired_event_receipts ENABLE ROW LEVEL SECURITY;
ALTER TABLE monitor.expired_event_receipts FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON monitor.expired_event_receipts TO monitor_tenant_access
    USING (tenant_id = (SELECT monitor.tenant_scope()));
GRANT SELECT ON monitor.expired_event_receipts TO monitor_tenant_access;
COMMIT;
