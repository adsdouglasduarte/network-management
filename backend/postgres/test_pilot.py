import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg
from psycopg.conninfo import make_conninfo

from backend.pg_agents import rotate_token

TENANT = UUID(int=1)
SITE = UUID("20000000-0000-0000-0000-000000000001")


class PackagedPilotTest(unittest.TestCase):
    def test_https_interruption_preserves_and_drains_queue(self):
        folder = self.enterContext(tempfile.TemporaryDirectory(prefix="monitor piloto "))
        stage = Path(folder)
        config = stage / "config/monitor-de-rede"
        state = stage / "state/monitor-de-rede"
        database = state / "agent.sqlite3"
        launch = stage / "data/monitor-de-rede/current/launch.py"
        self.run_command(sys.executable, "scripts/install-agent.py", "install", "--root", folder)
        cert, key = stage / "ca.pem", stage / "key.pem"
        self.run_command(
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
            "-keyout", str(key), "-out", str(cert),
        )
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            api_port = reserve.getsockname()[1]

        listener = self.open_probe()
        probe_port = listener.getsockname()[1]
        cli = [sys.executable, "-m", "agent", "--db", str(database)]
        device = UUID(self.run_command(*cli, "add", "Loopback do ensaio", "127.0.0.1").stdout.strip())
        agent, token, admin, service = self.provision(device)
        (config / "agent.json").write_text(json.dumps({
            "device_ids": [str(device)], "protocol": "tcp", "tcp_port": probe_port,
            "api_host": "localhost", "api_port": api_port, "api_ca_file": str(cert),
        }))
        (config / "token").touch(mode=0o600)
        (config / "token").write_text(token)

        def cycle(mode, check=True):
            return self.run_command(sys.executable, str(launch), "--config-dir", str(config),
                                    "--state-dir", str(state), mode, "--once", check=check)

        api = self.start_api(api_port, cert, key, service)
        cycle("heartbeat")
        for _ in range(2):
            cycle("run")
        cycle("sync")
        self.stop_api(api)

        listener.close()
        for _ in range(3):
            cycle("run")
        offline = cycle("sync", check=False)
        self.assertEqual(offline.returncode, 1)
        self.assertEqual(json.loads(offline.stdout)["code"], "connection_error")
        self.assertEqual(json.loads(self.run_command(*cli, "queue").stdout), {
            "pending": 1, "pending_snapshots": 1,
        })

        self.start_api(api_port, cert, key, service)
        cycle("heartbeat")
        cycle("sync")
        self.open_probe(probe_port)
        for _ in range(2):
            cycle("run")
        cycle("sync")
        self.assertEqual(json.loads(self.run_command(*cli, "queue").stdout), {
            "pending": 0, "pending_snapshots": 0,
        })
        with psycopg.connect(admin) as connection:
            self.assertEqual([row[0] for row in connection.execute("""
                SELECT status FROM monitor.device_events WHERE tenant_id = %s AND agent_id = %s
                ORDER BY observed_at, event_id
            """, (TENANT, agent))], ["online", "unavailable", "online"])
            self.assertEqual(connection.execute("""
                SELECT status FROM monitor.device_snapshots WHERE tenant_id = %s AND device_id = %s
            """, (TENANT, device)).fetchone(), ("online",))
            self.assertEqual([row[0] for row in connection.execute("""
                SELECT kind FROM monitor.alerts WHERE tenant_id = %s AND agent_id = %s ORDER BY observed_at
            """, (TENANT, agent))], ["outage", "recovery"])

    def test_postgres_telegram_rehearsal_with_mocked_delivery(self):
        from unittest.mock import patch

        from backend.pg_telegram_check import run_trial
        from backend.telegram import DeliveryResult, TelegramDestination

        with (
            patch("backend.pg_telegram_check.sleep"),
            patch("backend.pg_telegram.send_message", side_effect=[
                DeliveryResult("sent", 101), DeliveryResult("sent", 102),
            ]) as send,
        ):
            self.assertEqual(run_trial(TelegramDestination("100:" + "a" * 32, 10)), (101, 102))
        self.assertEqual(send.call_count, 2)
        self.assertIn("sem resposta", send.call_args_list[0].args[1])
        self.assertIn("respondeu novamente", send.call_args_list[1].args[1])
        self.assertTrue(all("[TESTE PostgreSQL]" in call.args[1] for call in send.call_args_list))

    def provision(self, device):
        common = {"host": os.environ["MONITOR_PG_TEST_SOCKET"], "port": 5432, "dbname": "postgres"}
        admin = make_conninfo(user="monitor_test_admin", **common)
        service = make_conninfo(
            user="monitor_test_a", password=os.environ["MONITOR_PG_TEST_PASSWORD_A"], **common,
        )
        agent = uuid4()
        with psycopg.connect(admin) as connection:
            connection.execute("""
                INSERT INTO monitor.agents (tenant_id, site_id, id, token_digest)
                VALUES (%s, %s, %s, %s)
            """, (TENANT, SITE, agent, uuid4().hex * 2))
            connection.execute("""
                INSERT INTO monitor.devices (tenant_id, site_id, agent_id, id, name)
                VALUES (%s, %s, %s, %s, 'Loopback do ensaio')
            """, (TENANT, SITE, agent, device))
            token = rotate_token(connection, TENANT, agent)
        return agent, token, admin, service

    def open_probe(self, port=0):
        listener = self.enterContext(socket.socket())
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen()
        return listener

    def start_api(self, port, cert, key, service):
        env = dict(os.environ, MONITOR_PG_TENANT_CONNECTIONS=json.dumps({str(TENANT): service}))
        api = subprocess.Popen([
            sys.executable, "-m", "uvicorn", "backend.pg_api:create_app", "--factory",
            "--host", "127.0.0.1", "--port", str(port),
            "--ssl-certfile", str(cert), "--ssl-keyfile", str(key), "--no-access-log",
        ], env=env, stdout=subprocess.DEVNULL)
        self.addCleanup(self.stop_api, api)
        import ssl

        context = ssl.create_default_context(cafile=str(cert))
        with httpx.Client(verify=context, trust_env=False, timeout=0.5) as client:
            for _ in range(50):
                if api.poll() is not None:
                    self.fail("A API HTTPS encerrou antes de ficar disponível.")
                try:
                    if client.get(f"https://localhost:{port}/openapi.json").status_code == 200:
                        return api
                except httpx.RequestError:
                    pass
                time.sleep(0.1)
        self.fail("A API HTTPS não ficou disponível.")

    @staticmethod
    def stop_api(api):
        if api.poll() is None:
            api.terminate()
            api.wait(timeout=5)

    @staticmethod
    def run_command(*args, check=True):
        return subprocess.run(args, check=check, capture_output=True, text=True, timeout=10)
