import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from backend.telegram import DeliveryResult, TelegramDestination
from backend.telegram_check import find_private_chats, run_trial


class TelegramCheckTest(unittest.TestCase):
    @patch("backend.telegram_check.http.client.HTTPSConnection")
    def test_finds_only_private_start_chats(self, https):
        response = https.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({"ok": True, "result": [
            {"message": {"text": "/start", "chat": {"type": "private", "id": 10}}},
            {"message": {"text": "/start@test payload", "chat": {"type": "private", "id": 10}}},
            {"message": {"text": "/start", "chat": {"type": "group", "id": -55}}},
            {"message": {"text": "oi", "chat": {"type": "private", "id": 11}}},
        ]}).encode()
        self.assertEqual(find_private_chats("100:" + "a" * 32), [10])

    @patch("backend.telegram_check.sleep")
    @patch("backend.telegram.send_message")
    def test_delivers_synthetic_pair_using_persistent_sender(self, send, sleep):
        destination = TelegramDestination("100:" + "a" * 32, 10)
        send.side_effect = [DeliveryResult("sent", 101), DeliveryResult("sent", 102)]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(run_trial(destination), (101, 102))
        messages = [call.args[1] for call in send.call_args_list]
        self.assertIn("sem resposta", messages[0])
        self.assertIn("respondeu novamente", messages[1])
        self.assertTrue(all("[TESTE]" in message for message in messages))
        sleep.assert_called_once_with(1)
