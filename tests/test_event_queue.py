import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.storage import add_device, list_devices, open_database, pending_batch, save_observation
from agent.sync import sync_batch


class EventQueueTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "agent.sqlite3"
        with open_database(self.path) as connection:
            self.device = add_device(connection, "Teste", "192.0.2.10")

    def record(self, success):
        with open_database(self.path) as connection:
            return save_observation(connection, self.device, success, 1, 1)

    def pending(self):
        with open_database(self.path) as connection:
            return pending_batch(connection)

    @patch("agent.sync.post_json")
    def test_retries_same_ids_and_deletes_only_after_complete_receipt(self, post):
        self.record(True)
        self.record(True)
        self.record(False)
        queued = self.pending()
        self.assertEqual([item["status"] for item in queued], ["online", "unavailable"])
        ids = [item["event_id"] for item in queued]
        post.side_effect = [
            {"result": "error", "code": "connection_error", "retryable": True},
            json.dumps({"acknowledged_ids": ids[:1]}).encode(),
            json.dumps({"acknowledged_ids": ids}).encode(),
        ]
        self.assertEqual(sync_batch(self.path, 8000, "a" * 43, 2)["code"], "connection_error")
        self.assertEqual(sync_batch(self.path, 8000, "a" * 43, 2)["code"], "invalid_receipt")
        self.assertEqual(self.pending(), queued)
        self.assertEqual(sync_batch(self.path, 8000, "a" * 43, 2)["acknowledged"], 2)
        self.assertEqual(self.pending(), [])
        self.assertTrue(all(call.args[2] == {"events": queued} for call in post.call_args_list))

    @patch("agent.storage.MAX_PENDING_EVENTS", 1)
    def test_full_queue_preserves_previous_state(self):
        self.record(True)
        with self.assertRaisesRegex(RuntimeError, "Fila de eventos cheia"):
            self.record(False)
        with open_database(self.path) as connection:
            self.assertEqual(list_devices(connection)[0]["status"], "online")
            self.assertEqual(len(pending_batch(connection)), 1)
