import unittest
from unittest.mock import patch

from agent.internet_health import health_status, internet_health


class InternetHealthTest(unittest.TestCase):
    def test_http_response_confirms_connectivity_even_without_icmp(self):
        observation = {"http_status": 403, "tcp_ok": True, "ping": {"status": "no_reply"}}
        self.assertEqual(health_status([observation, observation]), "online")
        with_loss = {**observation, "ping": {"status": "success", "loss_percent": 15}}
        self.assertEqual(health_status([observation, with_loss]), "degraded")

    @patch("agent.internet_health.kernel_tunnels", return_value={"tun0": "tun"})
    @patch("agent.internet_health.measure_destination")
    @patch("agent.internet_health.check_url")
    def test_two_wans_stay_unmeasured_and_optional_echo_is_inactive(self, url, measure, tunnels):
        measure.side_effect = lambda target, _: {
            "name": target[0], "http_status": 200, "tcp_ok": True,
            "route": {"interface": "tun0", "tunnel": "tun"}, "ping": {"status": "success"},
        }
        report = internet_health(("Principal", "Reserva"), None)
        self.assertEqual(report["public_ipv4_status"], "unconfigured")
        self.assertEqual(report["targets"][0]["route"]["interface"], "tun0")
        self.assertEqual(report["wans"], [
            {"name": "Principal", "status": "unmeasured"},
            {"name": "Reserva", "status": "unmeasured"},
        ])
        url.assert_not_called()

    @patch("agent.internet_health.check_url")
    def test_cloudflare_supplies_ipv4_when_ipinfo_is_rate_limited(self, check_url):
        from agent.internet_health import measure_public_ipv4

        check_url.side_effect = [
            {"http_status": 429},
            {"http_status": 200, "public_ipv4": "1.1.1.1", "public_asn": None},
        ]
        result = measure_public_ipv4("https://ipinfo.io/json")
        self.assertEqual(result["public_ipv4"], "1.1.1.1")
        self.assertEqual(result["source"], "Cloudflare")
        self.assertIsNone(result["public_asn"])
        self.assertEqual(check_url.call_count, 2)
