import ssl
import unittest
from unittest.mock import MagicMock, patch

from agent.url_check import check_url, parse_public_ip_echo


class UrlCheckTest(unittest.TestCase):

    @patch("agent.url_check.resolve_ipv4")
    def test_rejects_invalid_urls_before_dns(self, resolve):
        for url in (
            "https://localhost/", "https://user@cloudflare.com/",
            "http://cloudflare.com:443/", "https://cloudflare.com:8080/",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                check_url(url)
        resolve.assert_not_called()

    @patch("agent.url_check.connect_ipv4")
    @patch("agent.url_check.resolve_ipv4", return_value=["1.1.1.1", "192.168.1.10"])
    def test_rejects_dns_with_private_address(self, resolve, connect):
        report = check_url("https://cloudflare.com/")
        self.assertEqual(report["steps"]["dns"]["status"], "error")
        self.assertEqual(report["public_ipv4_addresses"], [])
        connect.assert_not_called()

    @patch("agent.url_check.ssl.create_default_context")
    @patch("agent.url_check.connect_ipv4")
    @patch("agent.url_check.resolve_ipv4", return_value=["1.1.1.1"])
    def test_tls_error_keeps_http_skipped(self, resolve, connect, context):
        connect.return_value = (MagicMock(), "1.1.1.1")
        context.return_value.wrap_socket.side_effect = ssl.SSLCertVerificationError()
        report = check_url("https://cloudflare.com/")
        self.assertEqual(report["steps"]["tcp"]["status"], "ok")
        self.assertEqual(report["steps"]["tls"]["status"], "error")
        self.assertEqual(report["steps"]["http"]["status"], "skipped")

    @patch("agent.url_check.http.client.HTTPConnection")
    @patch("agent.url_check.connect_ipv4")
    @patch("agent.url_check.resolve_ipv4", return_value=["8.8.8.8", "1.1.1.1"])
    def test_http_status_and_redirect(self, resolve, connect, client_class):
        connect.return_value = (MagicMock(), "1.1.1.1")
        client = client_class.return_value
        response = client.getresponse.return_value.__enter__.return_value
        for status, expected in ((301, "ok"), (404, "error"), (503, "error")):
            with self.subTest(status=status):
                client.request.reset_mock()
                response.status = status
                report = check_url("http://servico.empresa.example/test?q=1#pagina")
                self.assertEqual(report["public_ipv4_addresses"], ["8.8.8.8", "1.1.1.1"])
                self.assertEqual(report["connected_ipv4"], "1.1.1.1")
                self.assertEqual(report["http_status"], status)
                self.assertEqual(report["steps"]["http"]["status"], expected)
                client.request.assert_called_once_with("HEAD", "/test?q=1", headers={"Connection": "close"})
                client.close.assert_called()

    @patch("agent.url_check.public_route")
    @patch("agent.url_check.connect_ipv4")
    def test_bare_ip_checks_tcp_and_explains_icmp_silence(self, connect, route):
        connect.return_value = (MagicMock(), "1.1.1.1")
        route.return_value = {
            "address": "1.1.1.1", "kernel_route": "found",
            "ping": {"status": "no_reply"},
            "route": {"status": "unavailable"}, "traceroute": {"status": "unavailable"},
        }
        report = check_url("1.1.1.1", include_network=True)
        route.assert_called_once_with("1.1.1.1")
        self.assertEqual(connect.call_args.args[1], 443)
        self.assertEqual(report["steps"]["http"]["status"], "skipped")
        self.assertTrue(any("por TCP" in item for item in report["findings"]))
        self.assertTrue(any("ICMP pode estar filtrado" in item for item in report["findings"]))

    @patch("agent.url_check.public_route")
    @patch("agent.url_check.connect_ipv4")
    def test_bare_private_ip_never_runs_probes(self, connect, route):
        report = check_url("192.168.18.1", include_network=True)
        self.assertEqual(report["steps"]["dns"]["status"], "error")
        connect.assert_not_called()
        route.assert_not_called()

    def test_echo_reads_address_and_as_and_ignores_other_metadata(self):
        report = parse_public_ip_echo(
            b'{"clientIp":"1.1.1.1","asn":13335,"asOrganization":"Cloudflare","city":"Example"}'
        )
        self.assertEqual(report, {"public_ipv4": "1.1.1.1", "public_asn": 13335,
                                  "public_as_organization": "Cloudflare"})
        self.assertEqual(parse_public_ip_echo(b'192.168.18.1'), {})
        self.assertIsNone(parse_public_ip_echo(b'1.1.1.1')["public_asn"])
        self.assertEqual(parse_public_ip_echo(b"fl=example\nip=1.1.1.1\ncolo=AAA")["public_ipv4"], "1.1.1.1")

    def test_ipinfo_echo_extracts_legacy_org(self):
        report = parse_public_ip_echo(b'{"ip":"1.1.1.1","org":"AS13335 Cloudflare, Inc.","city":"Example"}')
        self.assertEqual(report, {"public_ipv4": "1.1.1.1", "public_asn": 13335,
                                  "public_as_organization": "Cloudflare, Inc."})
