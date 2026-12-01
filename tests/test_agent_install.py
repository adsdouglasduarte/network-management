import json
import os
import pwd
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


class AgentInstallTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(prefix="monitor teste % "))
        self.root = Path(directory)
        self.staging = self.root / "stage"
        self.checkout = self.root / "source"
        self.checkout.mkdir()
        for part in ("agent", "packaging", "scripts"):
            shutil.copytree(REPO / part, self.checkout / part, ignore=shutil.ignore_patterns("__pycache__"))
        self.installer = self.checkout / "scripts" / "install-agent.py"
        self.data = self.staging / "data" / "monitor-de-rede"
        self.config = self.staging / "config" / "monitor-de-rede"
        self.state = self.staging / "state" / "monitor-de-rede"
        self.units = self.staging / "config" / "systemd" / "user"

    def command(self, action, *, check=True):
        return subprocess.run(
            [sys.executable, str(self.installer), action, "--root", str(self.staging)],
            capture_output=True, text=True, check=check,
        )

    def test_update_and_uninstall_preserve_token_config_and_database(self):
        self.command("install")
        old_release = (self.data / "current").resolve()
        config = self.config / "agent.json"
        content = json.dumps({"device_ids": [], "api_port": 8001})
        config.write_text(content)
        token = self.config / "token"
        token.write_text("a" * 43)
        token.chmod(0o600)
        database = self.state / "agent.sqlite3"
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("CREATE TABLE preserved (value TEXT)")
            connection.execute("INSERT INTO preserved VALUES ('original')")

        version_file = self.checkout / "agent" / "heartbeat.py"
        version_file.write_text(version_file.read_text() + "\n# versão de teste\n")
        self.command("install")
        self.assertNotEqual((self.data / "current").resolve(), old_release)
        self.assertEqual(config.read_text(), content)
        unit = (self.units / "monitor-de-rede-heartbeat.service").read_text()
        self.assertIn("monitor teste %% ", unit)
        self.assertNotIn(token.read_text(), unit)

        self.command("uninstall")
        self.assertFalse((self.data / "current").exists())
        self.assertFalse((self.units / "monitor-de-rede.target").exists())
        self.assertEqual(config.read_text(), content)
        self.assertEqual(token.read_text(), "a" * 43)
        with closing(sqlite3.connect(database)) as connection:
            self.assertEqual(connection.execute("SELECT value FROM preserved").fetchone(), ("original",))

    def test_refuses_token_with_relaxed_permissions_and_preserves_foreign_unit(self):
        self.command("install")
        token = self.config / "token"
        token.write_text("a" * 43)
        token.chmod(0o644)
        proc = subprocess.run(
            [sys.executable, str(self.data / "current" / "launch.py"), "heartbeat",
             "--config-dir", str(self.config), "--state-dir", str(self.state), "--once"],
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 78)
        self.assertNotIn(token.read_text(), proc.stderr)
        unit = self.units / "monitor-de-rede-probe.service"
        unit.write_text("[Service]\n")
        self.assertEqual(self.command("install", check=False).returncode, 1)
        self.command("uninstall")
        self.assertEqual(unit.read_text(), "[Service]\n")


    @unittest.skipIf(os.geteuid() == 0, "Requer uma conta de serviço não privilegiada.")
    def test_staged_system_units_use_an_unprivileged_account(self):
        username = pwd.getpwuid(os.getuid()).pw_name
        subprocess.run(
            [sys.executable, str(self.installer), "install", "--root", str(self.staging),
             "--system-user", username],
            capture_output=True, text=True, check=True,
        )
        units = self.staging / "systemd" / "system"
        self.assertIn("WantedBy=multi-user.target", (units / "monitor-de-rede.target").read_text())
        self.assertIn(f"User={username}\n", (units / "monitor-de-rede-probe.service").read_text())
        self.assertEqual(self.state.stat().st_uid, os.getuid())
        self.assertTrue((self.data / "current" / "launch.py").is_file())
        self.assertFalse(self.units.exists())
