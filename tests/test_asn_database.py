from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.asn_database import enrich_asn
from backend.update_asn_database import update_database


class AsnDatabaseTest(TestCase):
    @patch("backend.asn_database.maxminddb.open_database")
    def test_cloudflare_uses_current_ipv4_and_preserves_connectivity_on_miss(self, open_database):
        report = {"status": "online", "public_ipv4": "1.1.1.1", "public_ipv4_source": "Cloudflare",
                  "public_asn": None, "public_as_organization": None}
        reader = open_database.return_value.__enter__.return_value
        reader.get.side_effect = [
            {"autonomous_system_number": 13335, "autonomous_system_organization": "Cloudflare"},
            None,
        ]
        enriched = enrich_asn(report, Path("test.mmdb"))
        self.assertEqual(enriched["public_asn"], 13335)
        self.assertEqual(enriched["public_as_organization"], "Cloudflare")
        self.assertEqual(enriched["public_asn_source"], "DB-IP")
        self.assertEqual(enriched["public_ipv4_source"], "Cloudflare")
        changed = enrich_asn({**report, "public_ipv4": "8.8.8.8"}, Path("test.mmdb"))
        reader.get.assert_called_with("8.8.8.8")
        self.assertEqual(changed["public_ipv4"], "8.8.8.8")
        self.assertEqual(changed["status"], "online")
        self.assertIsNone(changed["public_asn_source"])

    @patch("backend.asn_database.maxminddb.open_database")
    def test_keeps_complete_ipinfo_identity_without_opening_database(self, open_database):
        report = {"public_ipv4": "1.1.1.1", "public_ipv4_source": "IPinfo",
                  "public_asn": 13335, "public_as_organization": "Cloudflare"}
        self.assertEqual(enrich_asn(report, Path("test.mmdb"))["public_asn_source"], "IPinfo")
        open_database.assert_not_called()

    @patch("backend.update_asn_database.urlopen")
    def test_invalid_download_leaves_the_existing_database(self, urlopen):
        urlopen.return_value = BytesIO(b"not a gzip archive")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "asn.mmdb"
            path.write_bytes(b"existing database")
            with self.assertRaises(OSError):
                update_database(path, "2026-12")
            self.assertEqual(path.read_bytes(), b"existing database")
