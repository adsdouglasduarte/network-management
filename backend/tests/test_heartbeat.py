import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from backend.api import create_app
from backend.storage import provision, revoke, token_digest


class HeartbeatTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "backend.sqlite3"
        app = create_app(self.path)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")
        )
        self.agent_id, self.token = provision(self.path)
        self.headers = {"Authorization": f"Bearer {self.token}"}

    async def heartbeat(self, **kwargs):
        return await self.client.post("/v1/agents/heartbeat", **kwargs)

    async def test_persists_heartbeat_only_for_credential_owner(self):
        other_id, _ = provision(self.path)
        response = await self.heartbeat(headers=self.headers, json={"agent_version": "0.1.0"})
        self.assertEqual(response.status_code, 200)
        received_at = datetime.fromisoformat(response.json()["received_at"])
        self.assertEqual(received_at.utcoffset(), timedelta(0))
        with closing(sqlite3.connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, token_digest, last_heartbeat, agent_version FROM agents"
            ).fetchall()
        stored = {row[0]: row[1:] for row in rows}
        self.assertEqual(stored[self.agent_id], (token_digest(self.token), received_at.isoformat(), "0.1.0"))
        self.assertEqual(stored[other_id][1:], (None, None))

    async def test_missing_invalid_and_revoked_credentials_return_401(self):
        invalid = self.token[:-1] + ("A" if self.token[-1] != "A" else "B")
        for headers in ({}, {"Authorization": f"Bearer {invalid}"}, self.headers):
            if headers is self.headers:
                self.assertTrue(revoke(self.path, self.agent_id))
            with self.subTest(auth_present=bool(headers)):
                response = await self.heartbeat(headers=headers, json={"agent_version": "0.1.0"})
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["error"]["code"], "invalid_credentials")
                self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
                self.assertNotIn(self.token, response.text)

    async def test_json_schema_and_body_limit(self):
        json_headers = {**self.headers, "Content-Type": "application/json"}
        cases = [
            (self.headers, b"{}", 415, "unsupported_media_type"),
            (json_headers, b"{", 400, "invalid_json"),
            (json_headers, b'{"agent_version": 7}', 422, "validation_error"),
            (json_headers, b'{"agent_version":"0.1.0","agent_id":"override"}', 422, "validation_error"),
            (json_headers, b" " * 4097, 413, "payload_too_large"),
        ]
        for headers, content, status, code in cases:
            with self.subTest(code=code):
                response = await self.heartbeat(headers=headers, content=content)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["error"]["code"], code)
        response = await self.heartbeat(
            headers=json_headers, content=b'{"agent_version":"1"}'.ljust(4096)
        )
        self.assertEqual(response.status_code, 200)

    async def test_health_checks_persistence(self):
        response = await self.client.get("/health")
        self.assertEqual(response.json(), {"status": "ok"})
        self.path.rename(self.path.with_suffix(".backup"))
        response = await self.client.get("/health")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "unavailable")
