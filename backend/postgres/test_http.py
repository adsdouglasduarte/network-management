import asyncio
import json
import subprocess
import sys
import os
import unittest
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import httpx
import psycopg
from httpx import ASGITransport, AsyncClient
from psycopg.conninfo import make_conninfo

from backend.pg_api import create_app
from backend.pg_sessions import issue_session, revoke_session
from backend.storage import token_digest


class PostgresHTTPTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        socket_dir = os.environ["MONITOR_PG_TEST_SOCKET"]
        common = {"host": socket_dir, "port": 5432, "dbname": "postgres"}
        self.admin = make_conninfo(user="monitor_test_admin", **common)
        self.a, self.b = [UUID(int=value) for value in (1, 2)]
        self.sites = {
            self.a: UUID("20000000-0000-0000-0000-000000000001"),
            self.b: UUID("20000000-0000-0000-0000-000000000002"),
        }
        self.agents = {
            self.a: UUID("30000000-0000-0000-0000-000000000001"),
            self.b: UUID("30000000-0000-0000-0000-000000000002"),
        }
        dsns = {
            self.a: make_conninfo(user="monitor_test_a", password=os.environ["MONITOR_PG_TEST_PASSWORD_A"], **common),
            self.b: make_conninfo(user="monitor_test_b", password=os.environ["MONITOR_PG_TEST_PASSWORD_B"], **common),
        }
        self.dsns = dsns
        app = create_app(dsns)
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost"),
        )

    def issue(self, tenant, role="owner", age=15):
        user = uuid4()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=age)
        with psycopg.connect(self.admin) as connection:
            connection.execute("INSERT INTO monitor.users VALUES (%s, %s)", (user, f"{user}@example.test"))
            connection.execute("INSERT INTO monitor.memberships VALUES (%s, %s, %s)", (tenant, user, role))
            return issue_session(connection, tenant, user, expires_at)

    def read_url(self, tenant):
        return f"/v1/sites/{self.sites[tenant]}/devices"

    def write_url(self, tenant, agent=None):
        return f"/v1/sites/{self.sites[tenant]}/agents/{agent or self.agents[tenant]}/devices"

    async def test_isolation_for_reads_and_writes_from_both_companies(self):
        for tenant, other in ((self.a, self.b), (self.b, self.a)):
            _, token = self.issue(tenant)
            headers = {"Authorization": f"Bearer {token}"}
            response = await self.client.get(self.read_url(tenant), headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(all(row["site_id"] == str(self.sites[tenant]) for row in response.json()["items"]))
            response = await self.client.get(self.read_url(other), headers=headers)
            self.assertEqual(response.status_code, 404)
            payload = {"name": "Próprio", "ip_address": "2001:db8::10"}
            for url in (self.write_url(other), self.write_url(tenant, self.agents[other])):
                response = await self.client.post(url, headers=headers, json=payload)
                self.assertEqual(response.status_code, 404)
            response = await self.client.post(
                self.write_url(tenant), headers=headers, json={**payload, "tenant_id": str(other)}
            )
            self.assertEqual(response.status_code, 422)
            response = await self.client.post(self.write_url(tenant), headers=headers, json=payload)
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()["site_id"], str(self.sites[tenant]))
            with psycopg.connect(self.admin) as connection:
                entry = connection.execute("""
                    SELECT a.actor_user_id, s.user_id FROM monitor.audit_log a
                    JOIN monitor.http_sessions s ON s.tenant_id = a.tenant_id
                    WHERE a.subject_id = %s AND s.token_digest = %s AND a.action = 'device_created'
                """, (response.json()["device_id"], token_digest(token))).fetchone()
            self.assertIsNotNone(entry[0])
            self.assertEqual(*entry)

    async def test_viewer_cannot_write_and_technician_can(self):
        for role, expected in (("viewer", 403), ("technician", 201)):
            _, token = self.issue(self.a, role)
            headers = {"Authorization": f"Bearer {token}"}
            response = await self.client.get(self.read_url(self.a), headers=headers)
            self.assertEqual(response.status_code, 200)
            response = await self.client.post(
                self.write_url(self.a), headers=headers, json={"name": role, "ip_address": "192.0.2.20"}
            )
            self.assertEqual(response.status_code, expected)

    async def test_revoked_expired_missing_and_forged_sessions_fail(self):
        session_id, token = self.issue(self.a)
        _, expired = self.issue(self.a, age=-1)
        a_url = self.read_url(self.a)
        self.assertEqual((await self.client.get(a_url)).status_code, 401)
        headers = {"Authorization": f"Bearer {token}"}
        self.assertEqual((await self.client.get(a_url, headers=headers)).status_code, 200)
        with psycopg.connect(self.admin) as connection:
            digest, = connection.execute(
                "SELECT token_digest FROM monitor.http_sessions WHERE id = %s", (session_id,)
            ).fetchone()
            self.assertNotEqual(digest, token)
            self.assertTrue(revoke_session(connection, session_id))
        self.assertEqual((await self.client.get(a_url, headers=headers)).status_code, 401)
        self.assertEqual(
            (await self.client.get(a_url, headers={"Authorization": f"Bearer {expired}"})).status_code, 401,
        )
        _, active = self.issue(self.a)
        forged = f"{self.b}.{active.split('.')[1]}"
        response = await self.client.get(self.read_url(self.b), headers={"Authorization": f"Bearer {forged}"})
        self.assertEqual(response.status_code, 401)

    async def test_agent_heartbeat_is_scoped_and_rejects_rotated_and_revoked_tokens(self):
        from backend.pg_agents import revoke_token, rotate_token
        from agent.transport import require_token

        agent_id = uuid4()
        other_agent = uuid4()
        with psycopg.connect(self.admin) as connection:
            for tenant, agent in ((self.a, agent_id), (self.b, other_agent)):
                connection.execute("""
                    INSERT INTO monitor.agents (tenant_id, site_id, id, token_digest)
                    VALUES (%s, %s, %s, %s)
                """, (tenant, self.sites[tenant], agent, uuid4().hex * 2))
            token = rotate_token(connection, self.a, agent_id)
        require_token(token)

        async def send(value, **kwargs):
            return await self.client.post(
                "/v1/agents/heartbeat", headers={"Authorization": f"Bearer {value}"}, **kwargs
            )

        payload = {"agent_version": "0.1.0"}
        forged = token.replace(str(self.a), str(self.b), 1)
        self.assertEqual((await send(forged, json=payload)).status_code, 401)
        self.assertEqual((await send(token, json={**payload, "agent_id": str(other_agent)})).status_code, 422)
        self.assertEqual((await send(token, json={"agent_version": "\x00"})).status_code, 422)
        self.assertEqual((await send(token, json={"agent_version": "a" * 4096})).status_code, 413)
        response = await send(token, json=payload)
        self.assertEqual(response.status_code, 200)
        with psycopg.connect(self.admin) as connection:
            received, version = connection.execute(
                "SELECT last_heartbeat, agent_version FROM monitor.agents WHERE id = %s", (agent_id,)
            ).fetchone()
            self.assertEqual(received, datetime.fromisoformat(response.json()["received_at"]))
            self.assertEqual(version, payload["agent_version"])
            self.assertEqual(connection.execute(
                "SELECT last_heartbeat FROM monitor.agents WHERE id = %s", (other_agent,)
            ).fetchone(), (None,))
            new_token = rotate_token(connection, self.a, agent_id)
        self.assertEqual((await send(token, json=payload)).status_code, 401)
        self.assertEqual((await send(new_token, json=payload)).status_code, 200)
        with psycopg.connect(self.admin) as connection:
            self.assertTrue(revoke_token(connection, self.a, agent_id))
            self.assertIsNone(rotate_token(connection, self.a, agent_id))
        self.assertEqual((await send(new_token, json=payload)).status_code, 401)

    async def test_events_and_snapshots_are_idempotent_and_scoped(self):
        from backend.pg_agents import revoke_token, rotate_token

        device = uuid4()
        primary_agent = uuid4()
        foreign_device = UUID("40000000-0000-0000-0000-000000000002")
        same_tenant_device = uuid4()
        with psycopg.connect(self.admin) as connection:
            connection.execute("""
                INSERT INTO monitor.agents (tenant_id, site_id, id, token_digest)
                VALUES (%s, %s, %s, %s)
            """, (self.a, self.sites[self.a], primary_agent, uuid4().hex * 2))
            connection.execute("""
                INSERT INTO monitor.devices (tenant_id, site_id, agent_id, id, name)
                VALUES (%s, %s, %s, %s, 'Dispositivo do ensaio')
            """, (self.a, self.sites[self.a], primary_agent, device))
            token = rotate_token(connection, self.a, primary_agent)
            second_agent = uuid4()
            connection.execute("""
                INSERT INTO monitor.agents (tenant_id, site_id, id, token_digest)
                VALUES (%s, %s, %s, %s)
            """, (self.a, self.sites[self.a], second_agent, uuid4().hex * 2))
            connection.execute("""
                INSERT INTO monitor.devices (tenant_id, site_id, agent_id, id, name)
                VALUES (%s, %s, %s, %s, 'Outro agente')
            """, (self.a, self.sites[self.a], second_agent, same_tenant_device))
        headers = {"Authorization": f"Bearer {token}"}
        event = {
            "event_id": str(uuid4()), "device_id": str(device), "type": "status_changed",
            "observed_at": "2026-11-30T15:00:00Z", "status": "online",
        }
        events_url = "/v1/agents/events"
        responses = await asyncio.gather(*(
            self.client.post(events_url, headers=headers, json={"events": [event]}) for _ in range(2)
        ))
        for response in responses:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["acknowledged_ids"], [event["event_id"]])
        fresh = {**event, "event_id": str(uuid4())}
        for bad, code in (
            ({**event, "status": "unavailable"}, 409),
            ({**event, "device_id": str(foreign_device)}, 404),
            ({**event, "device_id": str(same_tenant_device)}, 404),
        ):
            response = await self.client.post(events_url, headers=headers, json={"events": [fresh, bad]})
            self.assertEqual(response.status_code, code)

        snapshot = {
            "device_id": str(device), "observed_at": "2026-11-30T15:00:05Z",
            "status": "online", "latency_ms": 3.25,
        }
        snapshots_url = "/v1/agents/snapshots"
        for item in (snapshot, {**snapshot, "observed_at": event["observed_at"], "latency_ms": 50}):
            response = await self.client.post(snapshots_url, headers=headers, json={"snapshots": [item]})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["acknowledged_device_ids"], [str(device)])
        response = await self.client.post(snapshots_url, headers=headers, json={"snapshots": [
            {**snapshot, "latency_ms": 100, "observed_at": "2026-11-30T15:00:10Z"},
            {**snapshot, "device_id": str(foreign_device)},
        ]})
        self.assertEqual(response.status_code, 404)
        with psycopg.connect(self.admin) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM monitor.device_events").fetchone(), (1,))
            self.assertEqual(connection.execute(
                "SELECT latency_ms FROM monitor.device_snapshots WHERE device_id = %s", (device,)
            ).fetchone(), (3.25,))
            self.assertTrue(revoke_token(connection, self.a, primary_agent))
        response = await self.client.post(events_url, headers=headers, json={"events": [event]})
        self.assertEqual(response.status_code, 401)

    async def test_operational_dashboard_alerts_audit_retention_rate(self):
        from unittest.mock import patch

        from backend.pg_agents import rotate_token
        from backend.pg_alerts import set_silence
        from backend.pg_retention import cleanup
        from backend.pg_telegram import activate, deliver
        from backend.telegram import DeliveryResult, TelegramDestination

        now = datetime.now(timezone.utc)
        agent = uuid4()
        device = uuid4()
        site = self.sites[self.a]
        with psycopg.connect(self.admin) as connection:
            connection.execute("""
                INSERT INTO monitor.agents (tenant_id, site_id, id, token_digest)
                VALUES (%s, %s, %s, %s)
            """, (self.a, site, agent, uuid4().hex * 2))
            connection.execute("""
                INSERT INTO monitor.devices (tenant_id, site_id, agent_id, id, name)
                VALUES (%s, %s, %s, %s, 'Caixa operacional')
            """, (self.a, site, agent, device))
            token = rotate_token(connection, self.a, agent)
        destination = TelegramDestination("100:" + "a" * 32, 10)
        with psycopg.connect(self.dsns[self.a]) as connection:
            activate(connection, self.a, agent, destination)
        headers = {"Authorization": f"Bearer {token}"}
        response = await self.client.post("/v1/agents/heartbeat", headers=headers, json={"agent_version": "0.1.0"})
        self.assertEqual(response.status_code, 200)
        events = [
            {"event_id": str(uuid4()), "device_id": str(device), "type": "status_changed",
             "status": status, "observed_at": (now - timedelta(seconds=offset)).isoformat()}
            for status, offset in (("unavailable", 10), ("online", 5))
        ]
        response = await self.client.post("/v1/agents/events", headers=headers, json={"events": events})
        self.assertEqual(response.status_code, 200)
        _, reader = self.issue(self.a, "viewer")
        read_headers = {"Authorization": f"Bearer {reader}"}
        response = await self.client.get(self.read_url(self.a), headers=read_headers)
        entries = {item["device_id"]: item for item in response.json()["items"]}
        self.assertEqual(entries[str(device)]["status"], "online")
        response = await self.client.get(f"/v1/sites/{site}/incidents", headers=read_headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["incident_id"], events[0]["event_id"])
        self.assertIsNotNone(response.json()["items"][0]["closed_at"])
        response = await self.client.get(f"/v1/sites/{site}/alerts", headers=read_headers)
        self.assertEqual({item["kind"] for item in response.json()["items"]}, {"outage", "recovery"})
        response = await self.client.get(f"/v1/sites/{self.sites[self.b]}/alerts", headers=read_headers)
        self.assertEqual(response.status_code, 404)
        with patch("backend.pg_telegram.send_message", side_effect=[
            DeliveryResult("sent", 12), DeliveryResult("sent", 13)
        ]) as sender:
            self.assertEqual(deliver(self.dsns[self.a], self.a, agent, destination).message_id, 12)
            self.assertEqual(deliver(self.dsns[self.a], self.a, agent, destination).message_id, 13)
            self.assertIsNone(deliver(self.dsns[self.a], self.a, agent, destination))
            self.assertEqual(sender.call_count, 2)

        corrected_destination = TelegramDestination(destination.token, 11)
        with psycopg.connect(self.dsns[self.a]) as connection:
            with self.assertRaisesRegex(ValueError, "Confirme a troca"):
                activate(connection, self.a, agent, corrected_destination)
            activate(connection, self.a, agent, corrected_destination, rebind=True)
        with self.assertRaisesRegex(ValueError, "O destino mudou"):
            deliver(self.dsns[self.a], self.a, agent, destination)
        self.assertIsNone(deliver(self.dsns[self.a], self.a, agent, corrected_destination))

        with psycopg.connect(self.admin) as connection:
            self.assertIsNotNone(set_silence(connection, self.a, device, 5))
        suppressed = {**events[0], "event_id": str(uuid4()), "observed_at": datetime.now(timezone.utc).isoformat()}
        response = await self.client.post("/v1/agents/events", headers=headers, json={"events": [suppressed]})
        self.assertEqual(response.status_code, 200)
        response = await self.client.get(f"/v1/sites/{site}/alerts", headers=read_headers)
        self.assertEqual(len(response.json()["items"]), 2)
        with psycopg.connect(self.admin) as connection:
            self.assertIsNone(set_silence(connection, self.a, device, 0))

        old_events = [
            {**events[0], "event_id": str(uuid4()), "status": status,
             "observed_at": (now - timedelta(days=days)).isoformat()}
            for status, days in (("unavailable", 99), ("online", 96))
        ]
        response = await self.client.post("/v1/agents/events", headers=headers, json={"events": old_events})
        self.assertEqual(response.status_code, 200)
        with psycopg.connect(self.admin) as connection:
            self.assertEqual(cleanup(connection, now - timedelta(days=90)), 1)
            actions = {row[0] for row in connection.execute(
                "SELECT action FROM monitor.audit_log WHERE tenant_id = %s", (self.a,)
            ).fetchall()}
        self.assertTrue({"device_created", "agent_token_rotated", "session_issued"} <= actions)
        response = await self.client.post("/v1/agents/events", headers=headers, json={"events": old_events[:1]})
        self.assertEqual(response.json()["expired_ids"], [old_events[0]["event_id"]])
        with psycopg.connect(self.admin) as connection:
            connection.execute("""
                UPDATE monitor.agents SET last_heartbeat = statement_timestamp() - interval '181 seconds'
                WHERE tenant_id = %s AND id = %s
            """, (self.a, agent))
            connection.execute("""
                UPDATE monitor.agent_rate SET requests = 120, bucket = date_trunc('minute', clock_timestamp()) + interval '1 minute'
                WHERE tenant_id = %s AND agent_id = %s
            """, (self.a, agent))
        response = await self.client.get(self.read_url(self.a), headers=read_headers)
        entries = {item["device_id"]: item for item in response.json()["items"]}
        self.assertEqual(entries[str(device)]["status"], "unknown")
        response = await self.client.post("/v1/agents/heartbeat", headers=headers, json={"agent_version": "0.1.0"})
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response.headers["Retry-After"]), 0)

    async def test_vite_proxy_routes_to_postgresql_without_putting_token_in_page(self):
        if os.environ.get("MONITOR_PG_TEST_DASHBOARD") != "1":
            self.skipTest("Defina MONITOR_PG_TEST_DASHBOARD=1 para subir o Vite local.")
        _, token = self.issue(self.a, "viewer")
        env = dict(os.environ, MONITOR_PG_TENANT_CONNECTIONS=json.dumps({
            str(tenant): dsn for tenant, dsn in self.dsns.items()
        }))
        api = self.launch([sys.executable, "-m", "uvicorn", "backend.pg_api:create_app",
                           "--factory", "--host", "127.0.0.1", "--port", "8001"], env)
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8001", trust_env=False) as client:
            for _ in range(60):
                if api.poll() is not None:
                    self.fail("A API encerrou antes da verificação.")
                try:
                    if (await client.get("/openapi.json")).status_code == 200:
                        break
                except httpx.RequestError:
                    pass
                await asyncio.sleep(0.15)
            else:
                self.fail("A API local não ficou disponível.")
        vite_env = dict(os.environ, MONITOR_API_READ_TOKEN=token, MONITOR_DASHBOARD_PG_SITE=str(self.sites[self.a]))
        vite = self.launch(["node", "frontend/node_modules/vite/bin/vite.js", "frontend",
                            "--config", "frontend/vite.config.ts", "--port", "5177"], vite_env)
        async with httpx.AsyncClient(base_url="http://127.0.0.1:5177", trust_env=False) as client:
            for _ in range(60):
                if api.poll() is not None or vite.poll() is not None:
                    self.fail("API ou Vite encerrou antes da verificação.")
                try:
                    records = await client.get("/api/devices?limit=1")
                    if records.status_code == 200:
                        break
                except httpx.RequestError:
                    pass
                await asyncio.sleep(0.15)
            else:
                self.fail("Proxy local não ficou disponível.")
            self.assertEqual(records.json()["items"][0]["site_id"], str(self.sites[self.a]))
            incidents = await client.get("/api/incidents?limit=1")
            self.assertEqual(incidents.status_code, 200)
            page = await client.get("/")
            self.assertEqual(page.status_code, 200)
            self.assertNotIn(token, page.text)

    def launch(self, command, env):
        child = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL)
        self.addCleanup(self.stop, child)
        return child

    @staticmethod
    def stop(child):
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)
