import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from backend.alerts import list_simulated_alerts, set_silence
from backend.storage import (
    IngestionError, connect_existing, initialize, provision, receive_events,
    receive_heartbeat, register_device, token_digest,
)


class SimulatedAlertsTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "api.sqlite3"
        initialize(self.path)
        self.agent_id, token = provision(self.path)
        self.digest = token_digest(token)
        self.device = str(uuid4())
        register_device(self.path, self.agent_id, self.device, "Caixa")
        self.now = datetime.now(timezone.utc)

    def event(self, status, seconds_ago):
        return {
            "event_id": str(uuid4()), "device_id": self.device, "type": "status_changed",
            "observed_at": (self.now - timedelta(seconds=seconds_ago)).isoformat(), "status": status,
        }

    def send(self, *events):
        return receive_events(self.path, self.digest, list(events))

    def recent(self):
        with closing(connect_existing(self.path)) as connection:
            return list_simulated_alerts(connection, 25)

    def test_outage_and_recovery_are_simulated_once_across_restart_and_replay(self):
        receive_heartbeat(self.path, self.digest, "0.1.0")
        online = self.event("online", 30)
        outage = self.event("unavailable", 25)
        repeated = self.event("unavailable", 15)
        unknown = self.event("unknown", 10)
        recovery = self.event("online", 5)
        self.send(outage, online, repeated, unknown)
        initialize(self.path)
        self.send(repeated, outage, recovery)
        self.send(recovery)
        recent = self.recent()
        self.assertEqual([item["kind"] for item in recent], ["recovery", "outage"])
        self.assertEqual(recent[0]["event_id"], recovery["event_id"])
        self.assertEqual(recent[0]["outage_event_id"], outage["event_id"])
        self.assertEqual(recent[1]["device"], "Caixa")

    def test_missing_or_stale_heartbeat_does_not_trigger_device_alerts(self):
        self.send(self.event("unavailable", 40))
        receive_heartbeat(self.path, self.digest, "0.1.0")
        self.send(self.event("online", 30))
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "UPDATE agents SET last_heartbeat = ? WHERE id = ?",
                ((self.now - timedelta(minutes=5)).isoformat(), self.agent_id),
            )
        self.send(self.event("unavailable", 20))
        receive_heartbeat(self.path, self.digest, "0.1.0")
        self.send(self.event("online", 10))
        self.assertEqual(self.recent(), [])

    def test_old_and_out_of_order_events_do_not_alert(self):
        receive_heartbeat(self.path, self.digest, "0.1.0")
        self.send(self.event("unavailable", 400))
        self.send(self.event("online", 15))
        self.send(self.event("unavailable", 20))
        self.assertEqual(self.recent(), [])

    def test_conflicting_batch_rolls_back_simulated_alert(self):
        receive_heartbeat(self.path, self.digest, "0.1.0")
        online = self.event("online", 30)
        self.send(online)
        corrupt = {**online, "observed_at": self.event("online", 5)["observed_at"]}
        with self.assertRaisesRegex(IngestionError, "event_conflict"):
            self.send(self.event("unavailable", 20), corrupt)
        self.assertEqual(self.recent(), [])

    def test_silence_keeps_events_and_resumes_without_replaying_maintenance(self):
        receive_heartbeat(self.path, self.digest, "0.1.0")
        with closing(connect_existing(self.path)) as connection, connection:
            set_silence(connection, self.agent_id, self.device, 1, now=self.now - timedelta(seconds=120))
        during = self.event("unavailable", 90)
        self.send(during)
        self.send(self.event("online", 20))
        self.assertEqual(self.recent(), [])
        self.send(self.event("unavailable", 10))
        self.assertEqual([item["kind"] for item in self.recent()], ["outage"])
        with closing(connect_existing(self.path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM events").fetchone()[0], 3)

    def test_pause_suppresses_recovery_and_early_end_allows_future_alert(self):
        receive_heartbeat(self.path, self.digest, "0.1.0")
        self.send(self.event("unavailable", 70))
        with closing(connect_existing(self.path)) as connection, connection:
            set_silence(connection, self.agent_id, self.device, 20, now=self.now - timedelta(seconds=60))
        self.send(self.event("online", 40))
        with closing(connect_existing(self.path)) as connection, connection:
            set_silence(connection, self.agent_id, self.device, 0, now=self.now - timedelta(seconds=15))
        self.send(self.event("unavailable", 10))
        self.assertEqual([item["kind"] for item in self.recent()], ["outage", "outage"])
