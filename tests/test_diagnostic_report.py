import subprocess
import unittest
from ipaddress import IPv4Network
from unittest.mock import patch
from uuid import uuid4

from agent.diagnostic_report import Scope, diagnose_network, ping_report


class DiagnosticReportTest(unittest.TestCase):
    @patch("agent.diagnostic_report.run_probe")
    def test_ping_reports_partial_loss_and_errors_separately(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, """
64 bytes from 192.0.2.1: icmp_seq=1 ttl=64 time=2.0 ms
64 bytes from 192.0.2.1: icmp_seq=2 ttl=64 time=5.0 ms
64 bytes from 192.0.2.1: icmp_seq=4 ttl=64 time=3.5 ms
20 packets transmitted, 3 received, 85% packet loss
rtt min/avg/max/mdev = 1.000/3.500/5.000/0.200 ms
""")
        self.assertEqual(ping_report("192.0.2.1", "wlan0"), {
            "status": "success", "sent": 20, "received": 3, "loss_percent": 85.0, "average_ms": 3.5, "jitter_ms": 3.0, "min_ms": 1.0, "max_ms": 5.0,
        })
        run.return_value = subprocess.CompletedProcess([], 2, "")
        self.assertEqual(ping_report("192.0.2.1", "wlan0"), {"status": "error"})

    @patch("agent.diagnostic_report.ping_report")
    @patch("agent.diagnostic_report.ip_json")
    def test_host_route_via_gateway_never_sends_probe(self, ip, probe):
        ip.side_effect = [
            [{"addr_info": [{"local": "192.0.2.2", "prefixlen": 24, "family": "inet"}]}],
            [],
            [{"dev": "wlan0", "gateway": "192.0.2.1"}],
        ]
        scope = Scope(IPv4Network("192.0.2.0/24"), "wlan0")
        device = {"device_id": uuid4(), "name": "Caixa", "ip_address": "192.0.2.5"}
        report = diagnose_network(scope, [device], selected=device)
        self.assertEqual(report["devices"][0]["ping"]["status"], "outside_scope")
        probe.assert_not_called()

    @patch("agent.diagnostic_report.run_probe")
    @patch("agent.diagnostic_report.ip_json", return_value=[{"dev": "wlan0"}])
    def test_traceroute_preserves_unanswered_hop(self, route, run):
        from agent.diagnostic_report import traceroute_report

        run.side_effect = [
            subprocess.CompletedProcess([], 0, "traceroute (GNU inetutils) 2.5\n"),
            subprocess.CompletedProcess([], 0, "traceroute to 192.0.2.5\n  1   *\n  2   192.0.2.5  2.938ms\n"),
        ]
        report = traceroute_report("192.0.2.5", "wlan0")
        self.assertEqual(report["hops"], [
            {"hop": 1, "host": None, "time_ms": None},
            {"hop": 2, "host": "192.0.2.5", "time_ms": 2.938},
        ])
        self.assertNotIn("-n", run.call_args.args[0])
