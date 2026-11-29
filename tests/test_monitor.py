import errno
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agent.monitor import monitor
from agent.probes import probe_icmp, probe_tcp
from agent.storage import add_device, list_devices, open_database


class ProbeTest(unittest.TestCase):
    @patch("agent.probes.subprocess.run")
    def test_icmp_success_no_reply_and_execution_error(self, run):
        for code, expected in ((0, True), (1, False)):
            run.return_value = subprocess.CompletedProcess([], code, stderr="")
            self.assertIs(probe_icmp("127.0.0.1", 2), expected)
        self.assertEqual(run.call_args.args[0][-2:], ["--", "127.0.0.1"])
        run.return_value = subprocess.CompletedProcess([], 2, stderr="sem permissão")
        with self.assertRaisesRegex(RuntimeError, "sem permissão"):
            probe_icmp("127.0.0.1", 2)

    @patch("agent.probes.socket.create_connection")
    def test_tcp_success_refusal_timeout_and_execution_error(self, connect):
        self.assertTrue(probe_tcp("127.0.0.1", 8000, 2))
        connect.assert_called_once_with(("127.0.0.1", 8000), 2)
        for error in (ConnectionRefusedError(errno.ECONNREFUSED, "recusada"), TimeoutError()):
            connect.side_effect = error
            self.assertFalse(probe_tcp("127.0.0.1", 8000, 2))
        connect.side_effect = PermissionError(errno.EPERM, "sem permissão")
        with self.assertRaises(PermissionError):
            probe_tcp("127.0.0.1", 8000, 2)


class MonitorTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(directory) / "agent.sqlite3"
        with open_database(self.db) as connection:
            self.device_id = add_device(connection, "Loopback", "127.0.0.1")

    @patch("agent.monitor.probe_tcp")
    def test_one_cycle_persists_result_and_preserves_state_on_local_error(self, probe):
        probe.side_effect = [True, PermissionError("sem permissão")]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertTrue(monitor(self.db, [self.device_id] * 2, 8000, 2, 60, True, 3, 1))
            with open_database(self.db) as connection:
                before = list_devices(connection)
            self.assertFalse(monitor(self.db, [self.device_id], 8000, 2, 60, True, 3, 1))
        self.assertEqual(probe.call_count, 2)
        self.assertEqual([json.loads(line)["result"] for line in output.getvalue().splitlines()],
                         ["success", "error"])
        self.assertEqual(before[0]["status"], "online")
        with open_database(self.db) as connection:
            self.assertEqual(list_devices(connection), before)

    @patch("agent.monitor.sleep", side_effect=KeyboardInterrupt)
    @patch("agent.monitor.monotonic", side_effect=[10, 14])
    @patch("agent.monitor.probe_icmp", return_value=False)
    def test_scheduler_subtracts_cycle_duration(self, probe, monotonic, sleep):
        with redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            monitor(self.db, [self.device_id], None, 2, 60, False, 1, 2)
        probe.assert_called_once_with("127.0.0.1", 2)
        sleep.assert_called_once_with(56)
        with open_database(self.db) as connection:
            self.assertEqual(list_devices(connection)[0]["status"], "unavailable")
