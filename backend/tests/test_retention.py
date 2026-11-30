import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from httpx import ASGITransport, AsyncClient

from backend.api import create_app
from backend.queries import incidents_page
from backend.retention import prune_events
from backend.storage import IngestionError, initialize, provision, receive_events, register_device, token_digest


class RetentionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "backend.sqlite3"
        initialize(self.path)
        self.agent, self.token = provision(self.path)
        self.digest = token_digest(self.token)
        self.device = str(uuid4())
        register_device(self.path, self.agent, self.device)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def event(self, age, status):
        return {
            "event_id": str(uuid4()),
            "device_id": self.device,
            "observed_at": (self.now - timedelta(days=age)).isoformat(),
            "type": "status_changed",
            "status": status,
        }

    def count(self, table):
        with closing(sqlite3.connect(self.path)) as connection:
            query = {
                "events": "SELECT COUNT(*) FROM events",
                "receipts": "SELECT COUNT(*) FROM expired_event_receipts",
            }[table]
            return connection.execute(query).fetchone()[0]

    async def test_expiration_preserves_incident_crossing_cutoff_and_later_expires_it(self):
        old_open = self.event(130, "unavailable")
        old_close = self.event(125, "online")
        active = self.event(110, "unavailable")
        repeated = self.event(100, "unavailable")
        later = self.event(95, "unknown")
        boundary = self.event(90, "online")
        receive_events(self.path, self.digest, [old_open, old_close, active, repeated, later, boundary])
        self.assertEqual(prune_events(self.path, 90, now=self.now), 3)
        self.assertEqual(self.count("events"), 3)
        incident, = incidents_page(self.path, self.agent, self.device, ["", ""], 10)
        self.assertEqual(incident["incident_id"], active["event_id"])
        self.assertEqual(incident["closed_at"], boundary["observed_at"])
        self.assertEqual(prune_events(self.path, 90, now=self.now), 0)
        self.assertEqual(prune_events(self.path, 90, now=self.now + timedelta(days=1)), 2)
        self.assertEqual(incidents_page(self.path, self.agent, self.device, ["", ""], 10), [])

    async def test_open_incident_remains_open_after_pruning(self):
        active = self.event(110, "unavailable")
        self.assertEqual(
            receive_events(self.path, self.digest, [self.event(130, "online"), active, self.event(95, "degraded")])[1],
            [],
        )
        self.assertEqual(prune_events(self.path, 90, now=self.now), 1)
        incident, = incidents_page(self.path, self.agent, self.device, ["", ""], 10)
        self.assertEqual(incident["incident_id"], active["event_id"])
        self.assertIsNone(incident["closed_at"])

    async def test_startup_expires_old_event_and_recognizes_duplicate_and_conflict(self):
        old = self.event(130, "unavailable")
        receive_events(self.path, self.digest, [old, self.event(110, "online")])
        app = create_app(self.path)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")
        )
        headers = {"Authorization": f"Bearer {self.token}"}
        path = "/v1/agents/events"
        late = self.event(100, "unavailable")
        for _ in range(2):
            response = await client.post(path, headers=headers, json={"events": [old, late]})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {
                "acknowledged_ids": [old["event_id"], late["event_id"]],
                "expired_ids": [old["event_id"], late["event_id"]],
            })
        changed = {**old, "observed_at": self.event(1, "online")["observed_at"]}
        response = await client.post(path, headers=headers, json={"events": [changed]})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.count("events"), 1)
        self.assertEqual(self.count("receipts"), 2)

    async def test_longer_retention_does_not_move_cutoff_backwards(self):
        prune_events(self.path, 90, now=self.now)
        self.assertEqual(prune_events(self.path, 180, now=self.now), 0)
        late = self.event(120, "unavailable")
        self.assertEqual(receive_events(self.path, self.digest, [late])[1], [late["event_id"]])
