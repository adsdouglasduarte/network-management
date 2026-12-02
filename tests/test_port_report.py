import unittest
from ipaddress import IPv4Network
from unittest.mock import patch

from agent.diagnostic_report import Scope
from agent.port_report import COMMON_PORTS, port_report


class PortReportTest(unittest.TestCase):
    scope = Scope(IPv4Network("192.168.18.0/24"), "wlan0")

    @patch("agent.port_report.probe_tcp", side_effect=lambda _, port, timeout: port == 443)
    @patch("agent.port_report.ip_json", return_value=[{"dev": "wlan0"}])
    @patch.object(Scope, "local_addresses", return_value=set())
    def test_reports_only_ports_that_accepted_tcp(self, local, routes, probe):
        devices = [{"device_id": "one", "ip_address": "192.168.18.5"}]
        report = port_report(self.scope, devices)
        self.assertEqual(report["checked_ports"], list(COMMON_PORTS))
        self.assertEqual(report["devices"][0]["open_ports"], [{"port": 443, "service_hint": "HTTPS"}])
        self.assertEqual(probe.call_count, len(COMMON_PORTS))

    @patch("agent.port_report.probe_tcp")
    @patch("agent.port_report.ip_json", return_value=[{"dev": "wlan0", "gateway": "192.168.18.1"}])
    @patch.object(Scope, "local_addresses", return_value=set())
    def test_rejects_targets_outside_the_subnet_or_direct_route(self, local, routes, probe):
        for address in ("192.168.19.5", "192.168.18.5"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                port_report(self.scope, [{"ip_address": address}])
        probe.assert_not_called()

    @patch("agent.port_report.probe_tcp", return_value=True)
    @patch("agent.port_report.ip_json", return_value=[{"dev": "wlan0"}])
    @patch.object(Scope, "local_addresses", return_value=set())
    def test_checks_only_the_requested_port(self, local, routes, probe):
        report = port_report(self.scope, [{"ip_address": "192.168.18.5"}], port=12345)
        self.assertEqual(report["checked_ports"], [12345])
        self.assertEqual(report["devices"][0]["open_ports"], [{"port": 12345, "service_hint": None}])
        probe.assert_called_once_with("192.168.18.5", 12345, 0.75)

    @patch("agent.port_report.probe_udp", return_value="no_response")
    @patch("agent.port_report.ip_json", return_value=[{"dev": "wlan0"}])
    @patch.object(Scope, "local_addresses", return_value=set())
    def test_udp_silence_remains_inconclusive(self, local, routes, probe):
        report = port_report(self.scope, [{"ip_address": "192.168.18.5"}], protocol="udp")
        self.assertEqual(report["checked_ports"], [53, 123, 161, 1900, 5353])
        self.assertEqual(report["devices"][0]["open_ports"], [])
        self.assertTrue(all(item["status"] == "no_response" for item in report["devices"][0]["udp_results"]))
