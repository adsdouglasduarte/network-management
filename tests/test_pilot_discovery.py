import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

from agent.storage import list_devices, open_database
from backend.pilot_discovery import reconcile


class PilotDiscoveryTest(unittest.TestCase):
    def test_adds_hosts_with_live_evidence_and_preserves_id_on_rescan(self):
        central = MagicMock()
        result = central.execute.return_value
        result.fetchall.return_value = []
        report = {"hosts": [
            {"ip": "192.168.18.15", "evidence": ["icmp_reply"], "gateway": False},
            {"ip": "192.168.18.16", "evidence": ["neighbor_cache"], "gateway": False},
        ]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "agent.sqlite")
            scope = [uuid4() for _ in range(3)]
            self.assertEqual(reconcile(path, central, *scope, report), 1)
            with open_database(path) as local:
                device, = list_devices(local)
            self.assertEqual(device["ip_address"], "192.168.18.15")
            result.fetchall.return_value = [(device["id"], device["ip_address"], None, "unconfirmed")]
            self.assertEqual(reconcile(path, central, *scope, report), 0)
            with open_database(path) as local:
                self.assertEqual(list_devices(local), [device])

    def test_dhcp_move_preserves_uuid_when_another_mac_takes_old_address(self):
        central = MagicMock()
        tenant, site, agent, existing = [uuid4() for _ in range(4)]
        original_mac = "02:00:00:00:00:15"
        central.execute.return_value.fetchall.return_value = [(existing, "192.168.18.15", original_mac, "confirmed")]
        report = {"interface": "wlan0", "subnet": "192.168.18.0/24", "hosts": [
            {"ip": "192.168.18.15", "mac": "02:00:00:00:00:16", "mac_confirmed": True, "gateway": False},
            {"ip": "192.168.18.20", "mac": original_mac, "mac_confirmed": True, "gateway": False},
        ]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "agent.sqlite")
            self.assertEqual(reconcile(path, central, tenant, site, agent, report), 1)
            alerts = [
                call.args[1] for call in central.execute.call_args_list
                if "INSERT INTO monitor.alerts" in call.args[0]
            ]
            self.assertEqual(len(alerts), 1)
            self.assertNotEqual(alerts[0][3], existing)
            with open_database(path) as local:
                rows = {row["ip_address"]: row["id"] for row in list_devices(local)}
            self.assertEqual(rows["192.168.18.20"], str(existing))
            self.assertNotEqual(rows["192.168.18.15"], str(existing))

    def test_uses_lan_subnet_with_nondefault_prefix_and_ignores_tunnel(self):
        from unittest.mock import patch
        from backend.pilot_lan import lan_scope

        with patch("backend.pilot_lan.ip_json", side_effect=[
            [{"ifname": "tun0", "link_type": "none", "flags": ["LOWER_UP"]},
             {"ifname": "enp1s0", "link_type": "ether", "flags": ["LOWER_UP"]}],
            [{"dev": "tun0", "metric": 1}, {"dev": "enp1s0", "metric": 100}],
            [{"ifname": "enp1s0", "addr_info": [
                {"family": "inet", "scope": "global", "local": "10.42.9.67", "prefixlen": 26}
            ]}],
        ]):
            self.assertEqual(lan_scope(), ("10.42.9.64/26", "enp1s0"))
