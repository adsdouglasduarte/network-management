import io
import json
import unittest
from unittest.mock import patch

from backend.external_ports import configured_wans, verify_ports


class ExternalPortsTest(unittest.TestCase):
    def test_only_public_wans_are_allowed(self):
        self.assertEqual(configured_wans('{"Principal":"1.1.1.1","Reserva":"8.8.8.8"}')[1]["ip_address"], "8.8.8.8")
        for address in ("192.168.18.1", "100.64.0.1", "224.0.0.1"):
            with self.assertRaises(ValueError):
                configured_wans(json.dumps({"WAN": address}))

    @patch("backend.external_ports.build_opener")
    def test_reports_remote_outcome_for_the_requested_port(self, opener):
        client = opener.return_value
        client.open.return_value = io.BytesIO(b'{"results":{"8443":"no_response"}}')
        report = verify_ports("https://verifier.example/check", "token", "1.1.1.1", 8443)
        self.assertEqual(report["results"], [{"port": 8443, "status": "no_response"}])
        request = client.open.call_args.args[0]
        self.assertEqual(json.loads(request.data), {"ip_address": "1.1.1.1", "ports": [8443]})

    @patch("backend.external_ports.build_opener")
    def test_portchecker_maps_boolean_without_claiming_connection_refusal(self, opener):
        from backend.external_ports import PORTCHECKER_URL

        client = opener.return_value
        client.open.return_value = io.BytesIO(
            b'{"host":"1.1.1.1","error":false,"check":[{"port":8443,"status":false}]}'
        )
        report = verify_ports(PORTCHECKER_URL, None, "1.1.1.1", 8443)
        self.assertEqual(report["results"], [{"port": 8443, "status": "not_reachable"}])
        request = client.open.call_args.args[0]
        self.assertEqual(json.loads(request.data), {"host": "1.1.1.1", "ports": [8443]})
        self.assertIsNone(request.get_header("Authorization"))

    def test_observed_egress_replaces_previous_detected_address(self):
        from backend.external_ports import available_wans

        configured = [{"name": "Reserva", "ip_address": "8.8.8.8"}]
        first = available_wans(configured, {"public_ipv4": "1.1.1.1"})
        second = available_wans(configured, {"public_ipv4": "9.9.9.9", "public_asn": 19281,
                                             "public_ipv4_route": {"tunnel": "tun"}})
        self.assertEqual(first[0]["ip_address"], "1.1.1.1")
        self.assertEqual(second, [{"name": "Saída observada por túnel (AS19281)", "ip_address": "9.9.9.9"},
                                  *configured])
