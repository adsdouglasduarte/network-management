import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from httpx import ASGITransport, AsyncClient

from backend.api import create_app
from backend.queries import Reader
from backend.storage import initialize, provision, receive_events, receive_heartbeat, register_device, token_digest


TEST_DAY = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def recent_time(minute: int) -> str:
    return TEST_DAY.replace(minute=minute).isoformat()


class ReadAPITest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "backend.sqlite3"
        initialize(self.path)
        self.agent, self.write_token = provision(self.path)
        self.digest = token_digest(self.write_token)
        self.device_ids = sorted(str(uuid4()) for _ in range(2))
        for device_id in self.device_ids:
            register_device(self.path, self.agent, device_id, "Caixa", "192.0.2.10")
        other_agent, _ = provision(self.path)
        register_device(self.path, other_agent, str(uuid4()), "Outro", "192.0.2.11")
        reader = Reader(self.agent, "r" * 43)
        app = create_app(self.path, reader=reader)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")
        )
        self.headers = {"Authorization": f"Bearer {reader.token}"}

    def record(self, device_id, status, timestamp):
        event_id = str(uuid4())
        receive_events(self.path, self.digest, [{
            "event_id": event_id, "device_id": device_id, "status": status,
            "observed_at": timestamp, "type": "status_changed",
        }])
        return event_id

    async def test_devices_scope_pagination_and_stale_agent(self):
        self.record(self.device_ids[0], "online", recent_time(0))
        receive_heartbeat(self.path, self.digest, "0.1.0")
        response = await self.client.get("/v1/devices", headers=self.headers, params={"limit": 1})
        self.assertEqual(response.status_code, 200)
        first = response.json()
        self.assertEqual(first["items"][0]["device_id"], self.device_ids[0])
        self.assertEqual(first["items"][0]["status"], "online")
        self.assertEqual(first["items"][0]["name"], "Caixa")
        response = await self.client.get(
            "/v1/devices", headers=self.headers, params={"limit": 1, "cursor": first["next_cursor"]}
        )
        self.assertEqual([item["device_id"] for item in response.json()["items"]], self.device_ids[1:])
        self.assertIsNone(response.json()["next_cursor"])
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("UPDATE agents SET last_heartbeat = '2000-01-01T00:00:00+00:00'")
        response = await self.client.get("/v1/devices", headers=self.headers)
        item = response.json()["items"][0]
        self.assertEqual(item["status"], "unknown")
        self.assertEqual(item["last_observed_at"], recent_time(0))
        response = await self.client.get("/v1/incidents", headers=self.headers)
        self.assertEqual(response.json()["items"], [])

    async def test_incidents_are_derived_in_observation_order_and_cursor_is_scoped(self):
        device_id = self.device_ids[0]
        recovery = recent_time(3)
        self.record(device_id, "online", recovery)
        first_open = self.record(device_id, "unavailable", recent_time(1))
        self.record(device_id, "unavailable", recent_time(2))
        newest = self.record(device_id, "unavailable", recent_time(4))
        url = "/v1/incidents"
        params = {"limit": 1, "device_id": device_id}
        response = await self.client.get(url, headers=self.headers, params=params)
        page = response.json()
        self.assertEqual(page["items"][0]["incident_id"], newest)
        self.assertIsNone(page["items"][0]["closed_at"])
        cursor = page["next_cursor"]
        response = await self.client.get(url, headers=self.headers, params={**params, "cursor": cursor})
        self.assertEqual(response.json()["items"][0]["incident_id"], first_open)
        self.assertEqual(response.json()["items"][0]["closed_at"], recovery)
        response = await self.client.get(url, headers=self.headers, params={"cursor": cursor})
        self.assertEqual(response.status_code, 422)

    async def test_reads_reject_agent_token_and_invalid_page_size(self):
        response = await self.client.get(
            "/v1/devices", headers={"Authorization": f"Bearer {self.write_token}"}
        )
        self.assertEqual(response.status_code, 401)
        response = await self.client.get("/v1/devices", headers=self.headers, params={"limit": 101})
        self.assertEqual(response.status_code, 422)
        response = await self.client.post(
            "/v1/agents/heartbeat", headers=self.headers, json={"agent_version": "0.1.0"}
        )
        self.assertEqual(response.status_code, 401)


    async def test_snapshots_refresh_timestamp_and_latency_without_regressing(self):
        device_id = self.device_ids[0]
        self.record(device_id, "online", recent_time(0))
        receive_heartbeat(self.path, self.digest, "0.1.0")
        write_headers = {"Authorization": f"Bearer {self.write_token}"}
        latest = {
            "device_id": device_id, "status": "online",
            "observed_at": recent_time(2), "latency_ms": 5.25,
        }
        url = "/v1/agents/snapshots"
        for observation in (latest, {**latest, "observed_at": recent_time(1),
                                     "status": "unavailable", "latency_ms": None}):
            response = await self.client.post(url, headers=write_headers, json={"snapshots": [observation]})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["acknowledged_device_ids"], [device_id])
        response = await self.client.get("/v1/devices", headers=self.headers)
        item = response.json()["items"][0]
        self.assertEqual(item["status"], "online")
        self.assertEqual(item["last_observed_at"], recent_time(2))
        self.assertEqual(item["latency_ms"], 5.25)
        response = await self.client.get("/v1/incidents", headers=self.headers)
        self.assertEqual(response.json()["items"], [])
        self.record(device_id, "unavailable", recent_time(3))
        response = await self.client.get("/v1/devices", headers=self.headers)
        item = response.json()["items"][0]
        self.assertEqual(item["status"], "unavailable")
        self.assertIsNone(item["latency_ms"])

    async def test_snapshots_reject_invalid_latency_and_unlinked_devices(self):
        observation = {
            "device_id": self.device_ids[0], "status": "online",
            "observed_at": recent_time(2), "latency_ms": 5.25,
        }
        write_headers = {"Authorization": f"Bearer {self.write_token}"}
        url = "/v1/agents/snapshots"
        for batch, status in (
            ([observation, {**observation, "device_id": str(uuid4())}], 404),
            ([{**observation, "latency_ms": -1}], 422),
            ([observation, observation], 422),
        ):
            response = await self.client.post(url, headers=write_headers, json={"snapshots": batch})
            self.assertEqual(response.status_code, status)
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM device_snapshots").fetchone()[0], 0)
