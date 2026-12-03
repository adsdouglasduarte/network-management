import unittest
from datetime import datetime, timedelta, timezone

from backend.pilot_internet import InternetIncident
from backend.telegram import formatted_message


class InternetIncidentTest(unittest.TestCase):
    def test_confirms_and_reports_once_after_return(self):
        monitor = InternetIncident()
        base = datetime(2026, 12, 2, 21, tzinfo=timezone.utc)
        gateway = "192.168.18.1"
        self.assertIsNone(monitor.observe((gateway, base, "available")))
        self.assertIsNone(monitor.observe((gateway, base + timedelta(seconds=30), "unavailable")))
        self.assertIsNone(monitor.observe((gateway, base + timedelta(seconds=60), "unavailable")))
        _, started, recovered, _ = monitor.observe((gateway, base + timedelta(seconds=90), "available"))
        message = formatted_message({
            "kind": "internet_recovered", "ip": gateway, "observed_at": recovered.isoformat(),
            "internet_started_at": started.isoformat(),
        })
        self.assertIn("18:00:30 (Brasília, UTC-03:00)", message)
        self.assertIn("00h 01min 00s", message)
        self.assertIsNone(monitor.observe((gateway, base + timedelta(seconds=120), "available")))

    def test_missing_gateway_or_interrupted_sampling_does_not_report_wan_failure(self):
        base = datetime(2026, 12, 2, 21, tzinfo=timezone.utc)
        gateway = "192.168.18.1"
        for interrupted, return_after in ((True, 90), (False, 180)):
            with self.subTest(interrupted=interrupted):
                monitor = InternetIncident()
                monitor.observe((gateway, base, "available"))
                monitor.observe((gateway, base + timedelta(seconds=30), "unavailable"))
                monitor.observe((gateway, base + timedelta(seconds=60), "unavailable"))
                if interrupted:
                    monitor.observe(None)
                self.assertIsNone(monitor.observe(
                    (gateway, base + timedelta(seconds=return_after), "available")
                ))


class InternetQualityTest(unittest.TestCase):
    def test_two_degraded_readings_alert_once_with_latency_and_loss(self):
        from backend.pilot_internet import InternetQuality

        monitor = InternetQuality()
        base = datetime(2026, 12, 2, 21, tzinfo=timezone.utc)
        gateway = "192.168.18.1"
        target = {
            "name": "Google", "destination": "https://google.com.br/", "address": "8.8.8.8",
            "ping": {"status": "success", "average_ms": 185, "loss_percent": 15, "received": 17, "sent": 20},
        }
        self.assertEqual(monitor.observe((gateway, base, "available"), [target]), [])
        later = base + timedelta(seconds=30)
        alerts = monitor.observe((gateway, later, "available"), [target])
        message = formatted_message({
            "kind": "internet_quality", "observed_at": later.isoformat(), "internet_quality": alerts,
        })
        self.assertIn("Latência média 185 ms", message)
        self.assertIn("Perda 15% (17/20 respostas)", message)
        self.assertEqual(monitor.observe((gateway, later + timedelta(seconds=30), "available"), [target]), [])

    def test_accepts_two_public_targets_and_rejects_private_literal(self):
        from pydantic import ValidationError

        from backend.internet_targets import TargetList

        targets = [
            {"name": "Portal", "destination": "https://example.com/login"},
            {"name": "DNS", "destination": "1.1.1.1"},
        ]
        self.assertEqual(TargetList.model_validate({"targets": targets}).model_dump()["targets"], targets)
        for invalid in (targets * 2, [{"name": "LAN", "destination": "http://192.168.18.1/"}]):
            with self.assertRaises(ValidationError):
                TargetList.model_validate({"targets": invalid})
