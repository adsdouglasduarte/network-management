import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from backend.pg_ingestion import record_device_loss
from backend.telegram import formatted_message


class DeviceLossTest(unittest.TestCase):
    def test_requires_two_recent_samples_and_deduplicates_until_clean(self):
        now = datetime(2026, 12, 2, 21, tzinfo=timezone.utc)
        key = tuple(uuid4() for _ in range(4))
        for replies, previous, should_queue in (
            (4, None, False),
            (4, (now - timedelta(seconds=60), True, False), True),
            (3, (now - timedelta(seconds=60), True, True), False),
            (4, (now - timedelta(seconds=120), True, False), False),
            (5, (now - timedelta(seconds=60), True, True), False),
        ):
            with self.subTest(replies=replies, previous=previous):
                connection = MagicMock()
                cursor = connection.execute.return_value
                cursor.fetchone.side_effect = [(now, now), previous]
                cursor.rowcount = 1
                record_device_loss(connection, key, SimpleNamespace(observed_at=now, icmp_replies=replies))
                queries = connection.execute.call_args_list
                self.assertEqual(any("INSERT INTO monitor.alerts" in call.args[0] for call in queries), should_queue)
                if replies == 5:
                    self.assertEqual(queries[-1].args[1][-2:], (False, False))

    def test_message_includes_identity_and_sample(self):
        message = formatted_message({
            "kind": "device_loss", "observed_at": "2026-12-02T21:00:00+00:00", "device": "Impressora",
            "ip": "192.168.18.12", "mac": "02:00:00:00:00:12", "device_icmp_replies": 3,
        })
        self.assertIn("40% (3/5 respostas ICMP)", message)
        self.assertIn("Impressora", message)
        self.assertIn("192.168.18.12", message)
        self.assertIn("02:00:00:00:00:12", message)
