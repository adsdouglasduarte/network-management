import io
import json
import ssl
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from agent.heartbeat import AGENT_VERSION, heartbeat_loop, send_heartbeat

from agent.transport import RemoteAPI

TOKEN = "a" * 43


class HeartbeatClientTest(unittest.TestCase):
    @patch("agent.transport.http.client.HTTPConnection")
    def test_sends_bearer_and_reads_utc_receipt(self, http_connection):
        connection = http_connection.return_value
        response = connection.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"received_at":"2026-11-29T12:00:00Z"}'
        self.assertEqual(
            send_heartbeat(8000, TOKEN, 2),
            {"result": "success", "received_at": "2026-11-29T12:00:00Z"},
        )
        http_connection.assert_called_once_with("127.0.0.1", 8000, timeout=2)
        request = connection.request.call_args
        self.assertEqual(request.args, ("POST", "/v1/agents/heartbeat"))
        self.assertEqual(json.loads(request.kwargs["body"]), {"agent_version": AGENT_VERSION})
        self.assertEqual(request.kwargs["headers"]["Authorization"], f"Bearer {TOKEN}")
        connection.close.assert_called_once()

    @patch("agent.transport.http.client.HTTPConnection")
    def test_does_not_retry_revocation_or_redirect(self, http_connection):
        response = http_connection.return_value.getresponse.return_value
        for status in (401, 307, 503):
            response.status = status
            result = send_heartbeat(8000, TOKEN, 2)
            self.assertEqual(result["status"], status)
            self.assertEqual(result["retryable"], status == 503)
            self.assertNotIn(TOKEN, str(result))
        response.read.assert_not_called()

    @patch("agent.transport.http.client.HTTPConnection")
    def test_rejects_non_utc_receipt(self, http_connection):
        response = http_connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"received_at":"2026-11-29T12:00:00"}'
        self.assertEqual(send_heartbeat(8000, TOKEN, 2)["code"], "invalid_receipt")

    @patch("agent.heartbeat.sleep")
    @patch("agent.heartbeat.monotonic", side_effect=[10, 12, 70])
    @patch("agent.heartbeat.send_heartbeat")
    def test_continuous_sender_retries_connection_problem_then_stops_on_401(
        self, send, clock, sleep
    ):
        send.side_effect = [
            {"result": "error", "code": "connection_error", "retryable": True},
            {"result": "error", "code": "http_error", "status": 401, "retryable": False},
        ]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertFalse(heartbeat_loop(8000, TOKEN, 2, 60, False))
        sleep.assert_called_once_with(58)
        self.assertEqual(send.call_count, 2)
        self.assertNotIn(TOKEN, output.getvalue())


    @patch("agent.transport.http.client.HTTPConnection")
    @patch("agent.transport.http.client.HTTPSConnection")
    def test_invalid_certificate_never_falls_back_to_http(self, https, http):
        remote = RemoteAPI.from_settings("localhost", None)
        https.return_value.request.side_effect = ssl.SSLCertVerificationError("invalid")
        result = send_heartbeat(443, TOKEN, 2, remote=remote)
        self.assertEqual(result, {
            "result": "error", "code": "tls_certificate_error", "retryable": False,
        })
        https.assert_called_once_with("localhost", 443, timeout=2, context=remote.context)
        self.assertTrue(remote.context.check_hostname)
        self.assertEqual(remote.context.verify_mode, ssl.CERT_REQUIRED)
        http.assert_not_called()
