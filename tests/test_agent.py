import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path


class AgentCLITest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.database = Path(directory) / "agent.sqlite3"

    def run_agent(self, *args, check=True):
        return subprocess.run(
            [sys.executable, "-m", "agent", "--db", str(self.database), *args],
            capture_output=True,
            text=True,
            check=check,
        )

    def test_three_devices_and_independent_state_after_restart(self):
        ids = [
            self.run_agent("add", name, address).stdout.strip()
            for name, address in (
                ("Caixa", "192.0.2.10"),
                ("Impressora", "192.0.2.11"),
                ("Roteador", "2001:db8::1"),
            )
        ]
        devices = json.loads(self.run_agent("list").stdout)
        self.assertEqual([device["id"] for device in devices], ids)
        self.assertTrue(all(device["status"] == "unknown" for device in devices))
        self.assertTrue(all(device["last_observed_at"] is None for device in devices))

        observations = [
            ("success", "unknown"),
            ("success", "online"),
            ("failure", "online"),
            ("failure", "online"),
            ("success", "online"),
            ("failure", "online"),
            ("failure", "online"),
            ("failure", "unavailable"),
            ("success", "unavailable"),
            ("failure", "unavailable"),
            ("success", "unavailable"),
            ("success", "online"),
        ]
        for result, expected in observations:
            with self.subTest(result=result, expected=expected):
                self.assertEqual(self.run_agent("simulate", ids[0], result).stdout.strip(), expected)

        devices = json.loads(self.run_agent("list").stdout)
        self.assertEqual([device["status"] for device in devices], ["online", "unknown", "unknown"])
        observed_at = datetime.fromisoformat(devices[0]["last_observed_at"])
        self.assertEqual(observed_at.utcoffset(), timedelta(0))

    def test_custom_thresholds(self):
        device_id = self.run_agent("add", "Caixa", "192.0.2.10").stdout.strip()
        for result, expected in (("failure", "unavailable"), ("success", "online")):
            response = self.run_agent(
                "simulate", device_id, result, "--failure-threshold", "1", "--recovery-threshold", "1"
            )
            self.assertEqual(response.stdout.strip(), expected)

    def test_invalid_input(self):
        cases = [
            ("add", " ", "192.0.2.10"),
            ("add", "Caixa", "não é um IP"),
            ("simulate", "ausente", "success", "--recovery-threshold", "0"),
            ("simulate", "ausente", "success"),
        ]
        for args in cases:
            with self.subTest(args=args):
                self.assertNotEqual(self.run_agent(*args, check=False).returncode, 0)
        self.assertEqual(json.loads(self.run_agent("list").stdout), [])


if __name__ == "__main__":
    unittest.main()
