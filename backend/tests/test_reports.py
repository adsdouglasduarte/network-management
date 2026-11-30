import csv
import io
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from backend.reports import write_report
from backend.storage import (
    initialize, provision, receive_events, receive_heartbeat, register_device, token_digest,
)


class TechnicalReportTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "backend.sqlite3"
        initialize(self.path)
        self.agent_id, token = provision(self.path)
        self.digest = token_digest(token)
        self.device = str(uuid4())
        self.name = " =1+1 <script>alert(1)</script>"
        register_device(self.path, self.agent_id, self.device, self.name, "192.0.2.10")
        device_belonging_to_another_agent = str(uuid4())
        another_agent, _ = provision(self.path)
        register_device(self.path, another_agent, device_belonging_to_another_agent, "FORA DO ESCOPO")
        receive_heartbeat(self.path, self.digest, "0.1.0")
        now = datetime.now(timezone.utc)
        self.start = (now - timedelta(minutes=2)).isoformat()
        self.end = (now - timedelta(minutes=1)).isoformat()
        receive_events(self.path, self.digest, [
            {"device_id": self.device, "event_id": str(uuid4()), "status": status,
             "observed_at": at, "type": "status_changed"}
            for status, at in (("unavailable", self.start), ("online", self.end))
        ])

    def render(self, kind):
        output = io.StringIO()
        write_report(self.path, self.agent_id, kind, output)
        return output.getvalue()

    def test_html_escapes_name_and_includes_evidence_and_limitations(self):
        report = self.render("html")
        self.assertIn("&lt;script&gt;", report)
        self.assertNotIn("<script>", report)
        self.assertNotIn("FORA DO ESCOPO", report)
        self.assertIn("falha de sondagem", report)
        self.assertIn(self.start, report)
        self.assertIn(self.end, report)

    def test_csv_includes_incident_and_escapes_formula_name(self):
        rows = list(csv.DictReader(io.StringIO(self.render("csv"))))
        device, incident = rows
        self.assertEqual(device["Dispositivo"], "'" + self.name)
        self.assertEqual(device["Última observação UTC"], self.end)
        self.assertEqual(incident["Estado"], "Recuperado")
        self.assertEqual(incident["Início UTC"], self.start)
        self.assertEqual(incident["Recuperação UTC"], self.end)
        self.assertTrue(incident["Evidência"])
        self.assertTrue(incident["Limitações"])
