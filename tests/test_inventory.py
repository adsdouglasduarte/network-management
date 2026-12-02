import tempfile
import unittest
from pathlib import Path

from agent.inventory import list_inventory, record_discovery, rename_inventory
from agent.storage import open_database


class InventoryTest(unittest.TestCase):
    def test_dhcp_moves_and_reuse_preserve_user_alias(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "inventory.sqlite3"
            def capture(*rows):
                with open_database(file) as db:
                    record_discovery(db, {
                        "subnet": "192.0.2.0/24", "interface": "wlan0", "hosts": rows,
                    })
                    return list_inventory(db)

            def host(mac, ip, confirmed=True):
                return {"mac": mac, "ip": ip, "hostname": "nome-dns", "mac_confirmed": confirmed}

            first = "02:01:02:03:04:05"
            second = "02:11:12:13:14:15"
            original, = capture(host(first, "192.0.2.5"))
            with open_database(file) as db:
                rename_inventory(db, original["id"], "Caixa")
            reused = capture(host(second, "192.0.2.5"))
            prior = next(row for row in reused if row["mac"] == first)
            self.assertEqual(prior["state"], "conflict")
            recovered = capture(host(first, "192.0.2.7"), host(second, "192.0.2.5"))
            prior = next(row for row in recovered if row["mac"] == first)
            self.assertEqual((prior["id"], prior["name"], prior["ip_address"]),
                             (original["id"], "Caixa", "192.0.2.7"))
            ambiguous = capture(host(first, "192.0.2.8"), host(first, "192.0.2.9"),
                                host("02:01:02:03:04:06", "192.0.2.10", False))
            prior = next(row for row in ambiguous if row["mac"] == first)
            self.assertEqual((prior["state"], prior["ip_address"]), ("conflict", "192.0.2.7"))
            self.assertEqual(len(ambiguous), 2)

    def test_monitor_refuses_ping_when_ip_belongs_to_another_mac(self):
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch

        from agent.inventory import bind_inventory, identity_batch
        from agent.monitor import monitor
        from agent.storage import add_device, pending_batch

        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "inventory.sqlite3"
            with open_database(file) as db:
                device = add_device(db, "Caixa", "192.0.2.10")
            with open_database(file) as db:
                record_discovery(db, {
                    "interface": "wlan0", "subnet": "192.0.2.0/24",
                    "hosts": [{"ip": "192.0.2.10", "mac": "02:00:00:00:00:01", "mac_confirmed": True}],
                })
                inventory, = list_inventory(db)
            with open_database(file) as db:
                bind_inventory(db, inventory["id"], device)
            with (
                patch("agent.monitor.verify_neighbor", return_value="conflict"),
                patch("agent.monitor.probe_icmp") as probe,
                redirect_stdout(io.StringIO()),
            ):
                self.assertTrue(monitor(file, [device], None, 2, 60, True, 1, 1))
                probe.assert_not_called()
            with open_database(file) as db:
                self.assertEqual(pending_batch(db), [])
                self.assertEqual(identity_batch(db)[0]["state"], "conflict")
