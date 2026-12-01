import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.conninfo import make_conninfo

from backend.pg_migrate import Scope, migrate, read_mapping
from backend.storage import initialize, provision, register_device, revoke, token_digest

TENANT_A, TENANT_B = UUID(int=1), UUID(int=2)
SITE_A, SITE_B = (UUID(f"20000000-0000-0000-0000-00000000000{index}") for index in (1, 2))


class MigrationTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.source = Path(temporary) / "sqlite.sqlite3"
        self.mapping_file = Path(temporary) / "map.json"
        self.dsn = make_conninfo(
            host=os.environ["MONITOR_PG_TEST_SOCKET"], port=5432, dbname="postgres",
            user="monitor_test_admin",
        )
        initialize(self.source)
        agent_a, token = provision(self.source)
        agent_b, _ = provision(self.source)
        self.source_digest = token_digest(token)
        self.agent_a, self.agent_b = UUID(agent_a), UUID(agent_b)
        self.device_a, self.device_b = uuid4(), uuid4()
        self.mapping = {
            self.agent_a: Scope(TENANT_A, SITE_A),
            self.agent_b: Scope(TENANT_B, SITE_B),
        }
        register_device(self.source, agent_a, str(self.device_a), "Caixa", "192.0.2.25")
        register_device(self.source, agent_b, str(self.device_b), "TV", "::ffff:192.0.2.30")
        self.assertTrue(revoke(self.source, agent_b))
        self.mapping_file.write_text(json.dumps({
            str(agent): {"tenant_id": str(scope.tenant_id), "site_id": str(scope.site_id)}
            for agent, scope in self.mapping.items()
        }))

    def destination_count(self):
        with psycopg.connect(self.dsn) as connection:
            return connection.execute(
                "SELECT count(*) FROM monitor.agents WHERE id IN (%s, %s)",
                (self.agent_a, self.agent_b),
            ).fetchone()[0]

    def run_cli(self, *extra):
        command = [
            sys.executable, "-m", "backend.pg_migrate", "--sqlite", str(self.source),
            "--mapping", str(self.mapping_file), *extra,
        ]
        return subprocess.run(
            command, env=dict(os.environ, MONITOR_PG_ADMIN_DSN=self.dsn),
            check=True, capture_output=True, text=True,
        )

    def test_cli_dry_run_apply_and_idempotent_replay(self):
        source_before = self.source.read_bytes()
        dry_run = json.loads(self.run_cli().stdout)
        self.assertEqual((dry_run["mode"], dry_run["agents"], dry_run["devices"]), ("dry_run", 2, 2))
        self.assertEqual(self.destination_count(), 0)
        planned = json.loads(self.run_cli("--apply").stdout)
        self.assertEqual((planned["new_agents"], planned["new_devices"]), (2, 2))
        self.assertEqual([scope["devices"] for scope in planned["scopes"]], [1, 1])
        repeated = json.loads(self.run_cli("--apply").stdout)
        self.assertEqual((repeated["new_agents"], repeated["new_devices"]), (0, 0))
        self.assertEqual(self.source.read_bytes(), source_before)
        with psycopg.connect(self.dsn) as connection:
            digest, revoked = connection.execute(
                "SELECT token_digest, revoked_at FROM monitor.agents WHERE id = %s", (self.agent_a,)
            ).fetchone()
            self.assertNotEqual(digest, self.source_digest)
            self.assertIsNone(revoked)
            self.assertIsNotNone(connection.execute(
                "SELECT revoked_at FROM monitor.agents WHERE id = %s", (self.agent_b,)
            ).fetchone()[0])
            self.assertEqual(connection.execute(
                "SELECT tenant_id, site_id, agent_id FROM monitor.devices WHERE id = %s", (self.device_b,)
            ).fetchone(), (TENANT_B, SITE_B, self.agent_b))

    def test_missing_mapping_and_wrong_site_are_refused(self):
        self.assertEqual(read_mapping(self.mapping_file), self.mapping)
        with psycopg.connect(self.dsn) as connection:
            with self.assertRaisesRegex(ValueError, "cobrir exatamente"):
                migrate(connection, self.source, {self.agent_a: self.mapping[self.agent_a]}, apply=True)
            crossed = {**self.mapping, self.agent_a: Scope(TENANT_A, SITE_B)}
            with self.assertRaisesRegex(ValueError, "não pertence"):
                migrate(connection, self.source, crossed, apply=True)
        self.assertEqual(self.destination_count(), 0)

    def test_conflict_rolls_back_agents_inserted_before_device_validation(self):
        existing = "40000000-0000-0000-0000-000000000001"
        with closing(sqlite3.connect(self.source)) as source, source:
            source.execute(
                "UPDATE agent_devices SET device_id = ? WHERE device_id = ?", (existing, str(self.device_b))
            )
        with psycopg.connect(self.dsn) as connection:
            with self.assertRaisesRegex(ValueError, "Conflito no vínculo ou metadados"):
                migrate(connection, self.source, self.mapping, apply=True)
        self.assertEqual(self.destination_count(), 0)

    def test_old_sqlite_binding_without_metadata_is_supported(self):
        with closing(sqlite3.connect(self.source)) as source, source:
            source.execute("ALTER TABLE agent_devices DROP COLUMN name")
            source.execute("ALTER TABLE agent_devices DROP COLUMN ip_address")
        with psycopg.connect(self.dsn) as connection:
            result = migrate(connection, self.source, self.mapping, apply=True)
            self.assertEqual(result["new_devices"], 2)
            self.assertEqual(connection.execute(
                "SELECT name, ip_address FROM monitor.devices WHERE id = %s", (self.device_a,)
            ).fetchone(), (None, None))

    def test_history_dry_run_apply_and_expired_replay(self):
        from datetime import datetime, timezone

        from backend.api import DeviceEvent, RequestError
        from backend.pg_ingestion import store_event
        from backend.storage import event_fingerprint, receive_events, receive_snapshots

        observed_at = datetime.now(timezone.utc).isoformat()
        event = {
            "event_id": str(uuid4()), "device_id": str(self.device_a), "status": "online",
            "observed_at": observed_at, "type": "status_changed",
        }
        receive_events(self.source, self.source_digest, [event])
        receive_snapshots(self.source, self.source_digest, [{
            "device_id": event["device_id"], "status": "online", "observed_at": observed_at,
            "latency_ms": 2.5,
        }])
        expired = {**event, "event_id": str(uuid4()), "status": "unavailable"}
        fingerprint = event_fingerprint(expired["device_id"], observed_at, expired["type"], expired["status"])
        with closing(sqlite3.connect(self.source)) as source, source:
            source.execute("INSERT INTO expired_event_receipts VALUES (?, ?, ?)", (
                str(self.agent_a), expired["event_id"], fingerprint,
            ))
        dry_run = json.loads(self.run_cli("--history").stdout)
        self.assertEqual((dry_run["events"], dry_run["snapshots"], dry_run["expired_receipts"]), (1, 1, 1))
        self.assertEqual(self.destination_count(), 0)
        self.run_cli("--history", "--apply")
        self.run_cli("--history", "--apply")
        key = (TENANT_A, SITE_A, self.agent_a, self.device_a)
        with psycopg.connect(self.dsn) as connection:
            self.assertFalse(store_event(connection, key, DeviceEvent(**event)))
            self.assertTrue(store_event(connection, key, DeviceEvent(**expired)))
            with self.assertRaises(RequestError) as failure:
                store_event(connection, key, DeviceEvent(**{**expired, "status": "online"}))
            self.assertEqual(failure.exception.status, 409)
            self.assertEqual(connection.execute(
                "SELECT event_id, status FROM monitor.device_events WHERE agent_id = %s", (self.agent_a,)
            ).fetchall(), [(UUID(event["event_id"]), "online")])
            self.assertEqual(connection.execute(
                "SELECT latency_ms FROM monitor.device_snapshots WHERE device_id = %s", (self.device_a,)
            ).fetchone(), (2.5,))
