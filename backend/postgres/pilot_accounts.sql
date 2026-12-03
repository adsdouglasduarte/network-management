BEGIN;
CREATE TABLE IF NOT EXISTS monitor.pilot_collaborators (
    tenant_id uuid NOT NULL,
    user_id uuid NOT NULL,
    username text NOT NULL,
    salt bytea NOT NULL CHECK (octet_length(salt) = 16),
    password_hash bytea NOT NULL CHECK (octet_length(password_hash) = 32),
    PRIMARY KEY (tenant_id, username),
    UNIQUE (tenant_id, user_id),
    FOREIGN KEY (tenant_id, user_id) REFERENCES monitor.memberships (tenant_id, user_id)
);
ALTER TABLE monitor.pilot_collaborators ADD COLUMN IF NOT EXISTS revoked boolean NOT NULL DEFAULT false;
ALTER TABLE monitor.pilot_collaborators ADD COLUMN IF NOT EXISTS must_change_password boolean NOT NULL DEFAULT false;
REVOKE ALL ON monitor.pilot_collaborators FROM PUBLIC, monitor_tenant_access;
COMMIT;
