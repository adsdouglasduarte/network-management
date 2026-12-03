import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import httpx

from backend.pilot_web import create_app


class PilotAccountsTest(unittest.IsolatedAsyncioTestCase):
    async def test_logout_permissions_and_temporary_password(self):
        address = "192.168.1.5"
        origin = f"https://{address}:5173"
        admin = {"username": "douglas", "password": "senha-adm"}
        collaborator = {"username": "tecnico", "password": "senha-tec"}
        action = {"username": "tecnico", "action": "reset"}
        accounts = MagicMock()
        current_password = collaborator["password"]

        def authenticate(username, supplied):
            if username == collaborator["username"] and supplied == current_password:
                return (None, True) if supplied == "12345678" else ("token", False)
            return None

        def set_collaborator(username, password, **kwargs):
            nonlocal current_password
            current_password = password

        async def call_sync(function, *args, **kwargs):
            return function(*args, **kwargs)

        accounts.authenticate.side_effect = authenticate
        accounts.set_collaborator.side_effect = set_collaborator
        with TemporaryDirectory() as folder, patch("backend.pilot_web.run_in_threadpool", new=call_sync):
            dist = Path(folder)
            (dist / "assets").mkdir()
            app = create_app(address, "192.168.1.0/24", admin["password"], dist,
                             accounts=accounts, password_file=dist / "password")
            transport = httpx.ASGITransport(app=app, client=("192.168.1.10", 1000))
            async with (
                httpx.AsyncClient(transport=transport, base_url=origin, headers={"Origin": origin}) as owner,
                httpx.AsyncClient(transport=transport, base_url=origin, headers={"Origin": origin}) as tech,
                asyncio.timeout(5),
            ):
                url = "/api/pilot-collaborators"
                login = "/api/pilot-login"
                billing = "/api/pilot-billing"
                self.assertEqual((await owner.get(billing)).status_code, 401)
                self.assertEqual((await owner.get(url)).status_code, 401)
                owner_login = await owner.post(login, json=admin)
                self.assertEqual(owner_login.status_code, 204)
                self.assertIn("HttpOnly", owner_login.headers["set-cookie"])
                self.assertIn("Secure", owner_login.headers["set-cookie"])
                self.assertEqual((await tech.post(login, json=collaborator)).status_code, 204)
                self.assertEqual((await tech.get(billing)).status_code, 403)
                self.assertEqual((await owner.get(billing)).json(), {"status": "unconfigured", "plan": None})
                for method in ("GET", "POST", "PUT"):
                    response = await tech.request(method, url, json=action)
                    self.assertEqual(response.status_code, 403)
                self.assertEqual((await owner.put(url, json=action)).status_code, 204)
                self.assertEqual((await tech.get(url)).status_code, 401)
                self.assertEqual((await tech.post(login, json=collaborator)).status_code, 401)
                temporary = {**collaborator, "password": "12345678"}
                self.assertEqual((await tech.post(login, json=temporary)).status_code, 204)
                self.assertTrue((await tech.get("/api/pilot-account")).json()["must_change_password"])
                self.assertEqual((await tech.get("/api/devices")).status_code, 403)
                change = {"current_password": "12345678", "new_password": "nova1234"}
                self.assertEqual((await tech.put("/api/pilot-password", json=change)).status_code, 204)
                self.assertEqual((await tech.post(login, json=temporary)).status_code, 401)
                self.assertEqual((await tech.post(login, json={**collaborator, "password": "nova1234"})).status_code, 204)
                self.assertEqual((await owner.put(url, json={**action, "action": "revoke"})).status_code, 204)
                accounts.set_revoked.assert_called_once_with("tecnico", True)
                self.assertEqual((await tech.get(url)).status_code, 401)
                before_logout = owner.cookies.get("__Host-monitor-pilot")
                self.assertEqual((await owner.post("/api/pilot-logout")).status_code, 204)
                self.assertEqual((await owner.get(url, headers={"Cookie": f"__Host-monitor-pilot={before_logout}"})).status_code, 401)
                self.assertEqual((await owner.post(login, json=admin)).status_code, 204)
                change_admin = {"current_password": admin["password"], "new_password": "mudou123"}
                self.assertEqual((await owner.put("/api/pilot-password", json=change_admin)).status_code, 204)
                self.assertEqual((dist / "password").read_text(), "mudou123\n")
                self.assertEqual((await owner.post(login, json=admin)).status_code, 401)
