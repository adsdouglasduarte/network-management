import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend.storage import initialize, provision, receive_events, receive_heartbeat, register_device, token_digest
from backend.telegram import (
    DeliveryResult, TelegramDestination, activate, claim, delivery_status, finish, formatted_message,
    run_telegram, send_message,
)

DESTINATION = TelegramDestination("100:" + "a" * 32, -500)


class TelegramTransportTest(unittest.TestCase):
    @patch("backend.telegram.http.client.HTTPSConnection")
    def test_send_uses_fixed_https_endpoint_and_parses_confirmation(self, https):
        connection = https.return_value
        response = connection.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"ok":true,"result":{"message_id":42}}'
        self.assertEqual(send_message(DESTINATION, "Teste"), DeliveryResult("sent", message_id=42))
        https.assert_called_once_with("api.telegram.org", timeout=10)
        method, path, body, _ = connection.request.call_args.args
        self.assertEqual((method, path), ("POST", f"/bot{DESTINATION.token}/sendMessage"))
        self.assertEqual(json.loads(body)["chat_id"], DESTINATION.chat_id)
        self.assertNotIn("parse_mode", json.loads(body))
        connection.close.assert_called_once()

    @patch("backend.telegram.http.client.HTTPSConnection")
    def test_retry_after_and_ambiguous_failures(self, https):
        connection = https.return_value
        response = connection.getresponse.return_value
        response.status = 429
        response.read.return_value = b'{"ok":false,"parameters":{"retry_after":23}}'
        self.assertEqual(send_message(DESTINATION, "Teste"), DeliveryResult("retry", retry_after=23))
        response.status = 403
        self.assertEqual(send_message(DESTINATION, "Teste").status, "rejected")
        response.status = 503
        self.assertEqual(send_message(DESTINATION, "Teste").status, "uncertain")
        connection.getresponse.side_effect = TimeoutError("sem resposta")
        self.assertEqual(send_message(DESTINATION, "Teste").status, "uncertain")
        connection.connect.side_effect = ConnectionRefusedError()
        self.assertEqual(send_message(DESTINATION, "Teste"), DeliveryResult("retry", retry_after=15))


class TelegramQueueTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "backend.sqlite3"
        initialize(self.path)
        self.agent, token = provision(self.path)
        self.digest = token_digest(token)
        self.device = str(uuid4())
        register_device(self.path, self.agent, self.device, "Caixa", "192.0.2.8")
        receive_heartbeat(self.path, self.digest, "0.1.0")
        self.now = datetime.now(timezone.utc)

    def record(self, status, seconds_ago):
        event_id = str(uuid4())
        receive_events(self.path, self.digest, [{
            "event_id": event_id, "type": "status_changed", "device_id": self.device, "status": status,
            "observed_at": (self.now - timedelta(seconds=seconds_ago)).isoformat(),
        }])
        return event_id

    def choose(self, seconds=0):
        return claim(self.path, self.agent, self.now + timedelta(seconds=seconds))

    def test_activation_skips_history_and_only_delivers_paired_recovery(self):
        self.record("unavailable", 30)
        activate(self.path, self.agent, DESTINATION, datetime.now(timezone.utc))
        self.record("online", 20)
        self.assertIsNone(self.choose(1))
        outage = self.record("unavailable", 15)
        recovery = self.record("online", 10)
        first = self.choose(2)
        self.assertEqual(first["event_id"], outage)
        self.assertNotIn("192.0.2.8", formatted_message(first))
        self.assertIsNone(self.choose(3))
        finish(self.path, self.agent, outage, DeliveryResult("sent", 42), self.now + timedelta(seconds=3))
        self.assertEqual(self.choose(4)["event_id"], recovery)
        finish(self.path, self.agent, recovery, DeliveryResult("sent", 43), self.now + timedelta(seconds=4))
        self.assertIsNone(self.choose(5))
        self.assertEqual([item["message_id"] for item in delivery_status(self.path, self.agent)], [43, 42])

    def test_safely_retries_rejection_by_rate_limiter_but_not_interrupted_send(self):
        activate(self.path, self.agent, DESTINATION, self.now)
        outage = self.record("unavailable", 15)
        self.record("online", 10)
        self.assertEqual(self.choose(1)["event_id"], outage)
        finish(self.path, self.agent, outage, DeliveryResult("retry", retry_after=10), self.now + timedelta(seconds=1))
        self.assertIsNone(self.choose(10))
        self.assertEqual(self.choose(11)["event_id"], outage)
        self.assertIsNone(self.choose(72))
        self.assertEqual(delivery_status(self.path, self.agent)[0]["status"], "uncertain")

    def test_worker_uses_existing_destination_and_only_sends_once(self):
        activate(self.path, self.agent, DESTINATION, self.now)
        self.record("unavailable", 10)
        with (
            patch("backend.telegram.send_message", return_value=DeliveryResult("sent", 42)) as sender,
            redirect_stdout(io.StringIO()),
        ):
            self.assertTrue(run_telegram(self.path, self.agent, DESTINATION, once=True))
            self.assertTrue(run_telegram(self.path, self.agent, DESTINATION, once=True))
            sender.assert_called_once()
        with self.assertRaisesRegex(ValueError, "destino já vinculado"):
            activate(self.path, self.agent, TelegramDestination(DESTINATION.token, -501), self.now)
