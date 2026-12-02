import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.monitor import monitor
from agent.pilot_controls import device_controls
from agent.storage import open_database
from backend.pilot_profile import PilotProfile, account_profile


class PilotControlsTest(unittest.TestCase):
    def test_profile_is_scoped_to_account_and_company(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "profile.db")
            account_profile(path, "company", "account", PilotProfile(theme="dark"))
            self.assertEqual(account_profile(path, "company", "account").theme, "dark")
            self.assertEqual(account_profile(path, "company", "other").theme, "default")
            self.assertEqual(account_profile(path, "other", "account").theme, "default")

    @patch("agent.monitor.probe_targets")
    @patch("agent.monitor.probe_icmp")
    def test_archived_and_paused_devices_skip_scheduled_probes(self, ping, targets):
        targets.return_value = {"device": ("192.168.18.3", "confirmed", None, None, None)}
        with tempfile.TemporaryDirectory() as folder:
            controls = Path(folder, "controls.db")
            agent = Path(folder, "agent.db")
            with open_database(agent):
                pass
            with patch.dict("os.environ", {"MONITOR_PILOT_CONTROLS_DB": str(controls)}):
                for action in ("paused", "archived"):
                    device_controls(controls, "device", action)
                    self.assertTrue(monitor(agent, ["device"], None, 1, 5, True, 1, 1))
            ping.assert_not_called()
            self.assertEqual(device_controls(controls, "device", "active"), {})
