import subprocess
import unittest
from unittest.mock import patch

from agent.diagnosis import diagnose, resolve_name


class DiagnosisTest(unittest.TestCase):
    @patch("agent.diagnosis.resolve_name", return_value=False)
    @patch("agent.diagnosis.probe_tcp", return_value=True)
    @patch("agent.diagnosis.probe_icmp", return_value=False)
    def test_successful_tcp_qualifies_gateway_and_resolution_failures(self, icmp, tcp, dns):
        report = diagnose("192.0.2.1", 2, external=("198.51.100.1", 443), dns_name="example.test.")
        self.assertEqual(
            [check["result"] for check in report["checks"].values()],
            ["failure", "success", "failure"],
        )
        self.assertEqual([item["confidence"] for item in report["hypotheses"]], ["low", "medium"])
        icmp.assert_called_once_with("192.0.2.1", 2)
        tcp.assert_called_once_with("198.51.100.1", 443, 2)
        dns.assert_called_once_with("example.test.", 2)

    @patch("agent.diagnosis.probe_icmp", side_effect=PermissionError("sem permissão"))
    def test_local_error_is_reported_without_a_network_hypothesis(self, icmp):
        report = diagnose("192.0.2.1", 2)
        self.assertEqual(list(report["checks"]), ["gateway_icmp"])
        self.assertEqual(report["checks"]["gateway_icmp"]["result"], "error")
        self.assertEqual(report["hypotheses"], [])

    @patch("agent.diagnosis.subprocess.run")
    def test_system_resolution_distinguishes_failure_and_execution_error(self, run):
        for code, expected in ((0, True), (2, False)):
            run.return_value = subprocess.CompletedProcess([], code)
            self.assertIs(resolve_name("example.test.", 2), expected)
        run.return_value = subprocess.CompletedProcess([], 3)
        with self.assertRaises(RuntimeError):
            resolve_name("example.test.", 2)
        run.side_effect = subprocess.TimeoutExpired([], 2)
        self.assertFalse(resolve_name("example.test.", 2))
