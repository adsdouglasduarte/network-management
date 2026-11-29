import unittest
from unittest.mock import patch

from agent.discovery import discover


class DiscoveryTest(unittest.TestCase):
    @patch("agent.discovery.probe_icmp")
    @patch("agent.discovery.ip_json")
    def test_only_probes_eligible_addresses_and_labels_evidence(self, ip_json, probe):
        ip_json.side_effect = [
            [{"addr_info": [{"family": "inet", "local": "192.0.2.2", "prefixlen": 24}]}],
            [
                {"dst": "192.0.2.1", "lladdr": "02:00:00:00:00:01", "state": ["STALE"]},
                {"dst": "192.0.2.10", "lladdr": "02:00:00:00:00:02", "state": ["REACHABLE"]},
            ],
            [{"gateway": "192.0.2.1"}],
        ]
        probe.return_value = True
        result = discover("192.0.2.0/30", "wlan0")
        probe.assert_called_once_with("192.0.2.1", 1, interface="wlan0")
        self.assertEqual(result["hosts"], [
            {"ip": "192.0.2.1", "evidence": ["icmp_reply", "neighbor_cache"], "gateway": True},
            {"ip": "192.0.2.2", "evidence": ["local_interface"], "gateway": False},
        ])

    @patch("agent.discovery.probe_icmp")
    @patch("agent.discovery.ip_json")
    def test_rejects_large_and_nonlocal_networks_before_probing(self, ip_json, probe):
        ip_json.return_value = [
            {"addr_info": [{"family": "inet", "local": "192.0.2.2", "prefixlen": 24}]},
        ]
        for network in ("192.0.2.0/23", "203.0.113.0/24"):
            with self.subTest(network=network), self.assertRaises(ValueError):
                discover(network, "wlan0")
        probe.assert_not_called()
