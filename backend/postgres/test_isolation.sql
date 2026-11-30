\set ON_ERROR_STOP on
\getenv password_a MONITOR_PG_TEST_PASSWORD_A
\getenv password_b MONITOR_PG_TEST_PASSWORD_B

BEGIN;

CREATE ROLE monitor_test_a LOGIN IN ROLE monitor_tenant_access PASSWORD :'password_a';
CREATE ROLE monitor_test_b LOGIN IN ROLE monitor_tenant_access PASSWORD :'password_b';
CREATE ROLE monitor_test_unbound LOGIN IN ROLE monitor_tenant_access;

INSERT INTO monitor.tenants VALUES
    ('00000000-0000-0000-0000-000000000001', 'Empresa A'),
    ('00000000-0000-0000-0000-000000000002', 'Empresa B');
INSERT INTO monitor.role_bindings VALUES
    ('monitor_test_a', '00000000-0000-0000-0000-000000000001'),
    ('monitor_test_b', '00000000-0000-0000-0000-000000000002');
INSERT INTO monitor.users VALUES
    ('10000000-0000-0000-0000-000000000001', 'a@example.test'),
    ('10000000-0000-0000-0000-000000000002', 'b@example.test');
INSERT INTO monitor.memberships VALUES
    ('00000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001', 'owner'),
    ('00000000-0000-0000-0000-000000000002', '10000000-0000-0000-0000-000000000002', 'owner');
INSERT INTO monitor.sites VALUES
    ('00000000-0000-0000-0000-000000000001', '20000000-0000-0000-0000-000000000001', 'Site A'),
    ('00000000-0000-0000-0000-000000000002', '20000000-0000-0000-0000-000000000002', 'Site B');
INSERT INTO monitor.agents (tenant_id, site_id, id, token_digest) VALUES
    ('00000000-0000-0000-0000-000000000001', '20000000-0000-0000-0000-000000000001',
     '30000000-0000-0000-0000-000000000001', repeat('a', 64)),
    ('00000000-0000-0000-0000-000000000002', '20000000-0000-0000-0000-000000000002',
     '30000000-0000-0000-0000-000000000002', repeat('b', 64));
INSERT INTO monitor.devices VALUES
    ('00000000-0000-0000-0000-000000000001', '20000000-0000-0000-0000-000000000001',
     '30000000-0000-0000-0000-000000000001', '40000000-0000-0000-0000-000000000001', 'Caixa A', '192.0.2.10'),
    ('00000000-0000-0000-0000-000000000002', '20000000-0000-0000-0000-000000000002',
     '30000000-0000-0000-0000-000000000002', '40000000-0000-0000-0000-000000000002', 'Caixa B', '192.0.2.10');

COMMIT;

BEGIN;
SET SESSION AUTHORIZATION monitor_test_a;
DO $$
BEGIN
    IF (SELECT array_agg(name) FROM monitor.tenants) IS DISTINCT FROM ARRAY['Empresa A']
        OR (SELECT array_agg(email) FROM monitor.users) IS DISTINCT FROM ARRAY['a@example.test']
        OR (SELECT count(*) FROM monitor.memberships) <> 1
        OR (SELECT array_agg(name) FROM monitor.sites) IS DISTINCT FROM ARRAY['Site A']
        OR (SELECT count(id) FROM monitor.agents) <> 1
        OR (SELECT array_agg(name) FROM monitor.devices) IS DISTINCT FROM ARRAY['Caixa A'] THEN
        RAISE EXCEPTION 'Empresa A viu dados de outra empresa';
    END IF;

    UPDATE monitor.devices SET name = 'Tentativa' WHERE name = 'Caixa B';
    IF FOUND THEN RAISE EXCEPTION 'Empresa A alterou um dispositivo de B'; END IF;
    UPDATE monitor.devices SET name = 'Caixa A atualizado' WHERE name = 'Caixa A';
    IF NOT FOUND THEN RAISE EXCEPTION 'Empresa A não alterou seu próprio dispositivo'; END IF;

    BEGIN
        INSERT INTO monitor.sites VALUES
            ('00000000-0000-0000-0000-000000000002', '20000000-0000-0000-0000-000000000003', 'Invasão');
        RAISE EXCEPTION 'Empresa A inseriu um site em B';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;

    BEGIN
        INSERT INTO monitor.devices VALUES
            ('00000000-0000-0000-0000-000000000001', '20000000-0000-0000-0000-000000000002',
             '30000000-0000-0000-0000-000000000002', '40000000-0000-0000-0000-000000000003', 'Invasão', NULL);
        RAISE EXCEPTION 'Empresa A vinculou um dispositivo ao agente de B';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;

    BEGIN
        PERFORM token_digest FROM monitor.agents;
        RAISE EXCEPTION 'Empresa A leu digests de tokens';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
END $$;

RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION monitor_test_b;
DO $$
BEGIN
    IF (SELECT array_agg(name) FROM monitor.devices) IS DISTINCT FROM ARRAY['Caixa B']
        OR (SELECT array_agg(email) FROM monitor.users) IS DISTINCT FROM ARRAY['b@example.test'] THEN
        RAISE EXCEPTION 'Empresa B recebeu dados incorretos';
    END IF;
    INSERT INTO monitor.sites VALUES
        ('00000000-0000-0000-0000-000000000002', '20000000-0000-0000-0000-000000000004', 'Site adicional B');
    IF NOT FOUND THEN RAISE EXCEPTION 'Empresa B não inseriu seu próprio site'; END IF;
END $$;

RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION monitor_test_unbound;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM monitor.devices) OR monitor.tenant_scope() IS NOT NULL THEN
        RAISE EXCEPTION 'Credencial sem vínculo recebeu escopo';
    END IF;
END $$;

RESET SESSION AUTHORIZATION;
ROLLBACK;

\echo Isolamento entre empresas confirmado.
