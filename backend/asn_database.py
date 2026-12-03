"""Local ASN enrichment for public IPv4 reported by the central API."""

import os
from pathlib import Path

import maxminddb
from maxminddb.errors import InvalidDatabaseError


def database_path():
    return Path(os.environ.get("MONITOR_DBIP_ASN_MMDB", ".env.pilot/dbip-asn-lite.mmdb")).expanduser()


def network_identity(number, organization):
    if type(number) is int and 0 < number < 2**32 and isinstance(organization, str) and organization.strip():
        return number, organization.strip()
    return None


def read_asn(reader, address):
    record = reader.get(address)
    if not isinstance(record, dict):
        return None
    return network_identity(record.get("autonomous_system_number"), record.get("autonomous_system_organization"))


def enrich_asn(report, path):
    number, organization = report["public_asn"], report["public_as_organization"]
    source = report.get("public_ipv4_source")
    identity = network_identity(number, organization) if report["public_ipv4"] else None
    if not identity and report["public_ipv4"]:
        try:
            with maxminddb.open_database(str(path)) as reader:
                identity = read_asn(reader, report["public_ipv4"])
        except (OSError, InvalidDatabaseError, ValueError):
            pass
        source = "DB-IP"
    number, organization = identity or (None, None)
    return {**report, "public_asn": number, "public_as_organization": organization,
            "public_asn_source": source if identity else None}
