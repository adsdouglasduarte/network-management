import subprocess
import unittest
from unittest.mock import patch

from agent.network_info import network_info


class NetworkInfoTest(unittest.TestCase):
    @patch("agent.network_info.ip_json", return_value=[{"gateway": "192.0.2.1", "dev": "wlan0"}])
    @patch("agent.network_info.nmcli")
    def test_preserves_ssid_and_distinguishes_tunnels_from_wifi(self, nmcli, ip):
        nmcli.side_effect = [
            ["wireguard:wg0", "802-11-wireless:wlan0"], [":Rede:Loja", "*:Rede:Loja", "*:"],
        ]
        report = network_info()
        self.assertEqual(report["default_ipv4_routes"][0]["gateway"], "192.0.2.1")
        self.assertEqual(report["vpn_or_tunnel_indicators"], [{"type": "wireguard", "interface": "wg0"}])
        self.assertEqual(report["wifi_cached"], [{"ssid": "Rede:Loja", "active": True}])
        self.assertEqual(nmcli.call_args.args[-2:], ("--rescan", "no"))

    @patch("agent.network_info.ip_json", return_value=[])
    @patch("agent.network_info.nmcli", return_value=None)
    def test_unavailable_manager_reports_unknown(self, nmcli, ip):
        ip.side_effect = [[], subprocess.CalledProcessError(1, "ip")]
        report = network_info()
        self.assertIsNone(report["vpn_or_tunnel_indicators"])
        self.assertIsNone(report["wifi_cached"])

    @patch("agent.network_info.ip_json")
    @patch("agent.network_info.nmcli", return_value=None)
    def test_detects_kernel_tunnel_without_network_manager(self, nmcli, ip):
        ip.side_effect = [
            [{"dev": "wlan0", "gateway": "192.168.1.1"}],
            [{"ifname": "tun0", "linkinfo": {"info_kind": "tun"}}, {"ifname": "wlan0"}],
        ]
        report = network_info()
        self.assertEqual(report["vpn_or_tunnel_indicators"], [{"type": "tun", "interface": "tun0"}])
        self.assertEqual(report["default_ipv4_routes"][0]["interface"], "wlan0")
