import sqlite3
import subprocess
from collections import Counter
from datetime import datetime, timezone
from uuid import uuid4

from .discovery import ip_json, normalized_mac


SCHEMA = """
CREATE TABLE IF NOT EXISTS discovery_inventory (
    id TEXT PRIMARY KEY NOT NULL,
    interface TEXT NOT NULL,
    subnet TEXT NOT NULL,
    mac TEXT NOT NULL,
    ip_address TEXT NOT NULL,
    discovered_name TEXT,
    alias TEXT,
    observed_at TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('confirmed', 'unconfirmed', 'conflict')),
    UNIQUE (interface, subnet, mac)
)
"""


BINDINGS = """
CREATE TABLE IF NOT EXISTS monitored_identity (
    device_id TEXT PRIMARY KEY NOT NULL,
    inventory_id TEXT UNIQUE NOT NULL,
    ip_address TEXT NOT NULL,
    state TEXT NOT NULL,
    hostname TEXT,
    updated_at TEXT NOT NULL,
    revision TEXT NOT NULL,
    pending INTEGER NOT NULL
)
"""


PILOT_IDENTITIES = """
CREATE TABLE IF NOT EXISTS pilot_lan_identities (
    device_id TEXT PRIMARY KEY, mac TEXT NOT NULL, interface TEXT NOT NULL,
    subnet TEXT NOT NULL, state TEXT NOT NULL
)
"""


def refresh_bindings(connection: sqlite3.Connection) -> None:
    connection.execute(BINDINGS)
    rows = connection.execute("""
        SELECT b.device_id, i.ip_address, i.state, i.discovered_name
        FROM monitored_identity b JOIN discovery_inventory i ON i.id = b.inventory_id
        WHERE (b.ip_address, b.state, b.hostname) IS NOT (i.ip_address, i.state, i.discovered_name)
    """).fetchall()
    for row in rows:
        confirmed = row["state"] == "confirmed"
        if confirmed:
            connection.execute("""
                UPDATE devices SET ip_address = ?, streak = 0
                WHERE id = ? AND ip_address != ?
            """, (row["ip_address"], row["device_id"], row["ip_address"]))
        connection.execute("""
            UPDATE monitored_identity SET ip_address = ?, state = ?, hostname = ?,
                updated_at = ?, revision = ?, pending = 1 WHERE device_id = ?
        """, (row["ip_address"], row["state"], row["discovered_name"],
              datetime.now(timezone.utc).isoformat(), str(uuid4()), row["device_id"]))


def bind_inventory(connection: sqlite3.Connection, identifier: str, device_id: str) -> None:
    connection.execute(SCHEMA)
    connection.execute(BINDINGS)
    connection.execute("BEGIN IMMEDIATE")
    row = connection.execute("""
        SELECT i.ip_address, i.state, i.discovered_name
        FROM discovery_inventory i JOIN devices d ON d.ip_address = i.ip_address
        WHERE i.id = ? AND d.id = ?
    """, (identifier, device_id)).fetchone()
    if row is None or row["state"] != "confirmed":
        raise ValueError("O vínculo inicial exige um MAC confirmado e o mesmo IP cadastrado.")
    connection.execute("""
        INSERT INTO monitored_identity VALUES (?, ?, ?, ?, ?, ?, ?, 1)
        ON CONFLICT (device_id) DO NOTHING
    """, (device_id, identifier, row["ip_address"], row["state"], row["discovered_name"],
          datetime.now(timezone.utc).isoformat(), str(uuid4())))
    bound = connection.execute("SELECT inventory_id FROM monitored_identity WHERE device_id = ?", (device_id,)).fetchone()
    if bound[0] != identifier:
        raise ValueError("O dispositivo já está vinculado a outra identidade.")


def identity_batch(connection: sqlite3.Connection) -> list[dict]:
    connection.execute(SCHEMA)
    connection.execute(BINDINGS)
    return [dict(row) for row in connection.execute("""
        SELECT b.device_id, b.ip_address, b.state, b.hostname, b.updated_at, b.revision, i.mac
        FROM monitored_identity b JOIN discovery_inventory i ON i.id = b.inventory_id
        WHERE b.pending = 1 ORDER BY b.updated_at, b.device_id LIMIT 50
    """)]


def probe_targets(connection: sqlite3.Connection) -> dict:
    connection.execute(PILOT_IDENTITIES)
    connection.execute(SCHEMA)
    connection.execute(BINDINGS)
    rows = connection.execute("""
        SELECT d.id, d.ip_address, COALESCE(b.state, p.state), COALESCE(i.mac, p.mac),
            COALESCE(i.interface, p.interface), COALESCE(i.subnet, p.subnet)
        FROM devices d LEFT JOIN monitored_identity b ON b.device_id = d.id
        LEFT JOIN discovery_inventory i ON i.id = b.inventory_id
        LEFT JOIN pilot_lan_identities p ON p.device_id = d.id
    """)
    return {row[0]: tuple(row)[1:] for row in rows}


def verify_neighbor(address: str, interface: str, subnet: str, mac: str) -> str:
    try:
        return _verify_neighbor(address, interface, subnet, mac)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return "out_of_scope"


def _verify_neighbor(address: str, interface: str, subnet: str, mac: str) -> str:
    from ipaddress import IPv4Interface, IPv4Network

    network = IPv4Network(subnet)
    interface_data = ip_json("addr", "show", "dev", interface)
    current = [
        IPv4Interface(f"{entry['local']}/{entry['prefixlen']}")
        for link in interface_data for entry in link["addr_info"] if entry["family"] == "inet"
    ]
    if not any(network.subnet_of(item.network) for item in current):
        return "out_of_scope"
    if any(str(item.ip) == address for item in current):
        candidates = {normalized_mac(link.get("address")) for link in ip_json("link", "show", "dev", interface)}
    else:
        candidates = {
            normalized_mac(row.get("lladdr"))
            for row in ip_json("neigh", "show", "to", address, "dev", interface)
            if row.get("dst") == address and set(row.get("state", [])) & {"REACHABLE", "STALE", "DELAY", "PROBE", "PERMANENT"}
        }
    candidates.discard(None)
    return "confirmed" if candidates == {mac} else "conflict" if candidates else "unconfirmed"


def mark_conflict(connection: sqlite3.Connection, device_id: str, target: tuple) -> None:
    connection.execute("BEGIN IMMEDIATE")
    if probe_targets(connection).get(device_id) != target:
        return
    connection.execute("""
        UPDATE monitored_identity SET state = 'conflict', updated_at = ?, revision = ?, pending = 1
        WHERE device_id = ?
    """, (datetime.now(timezone.utc).isoformat(), str(uuid4()), device_id))


def record_discovery(connection: sqlite3.Connection, report: dict) -> None:
    connection.execute(SCHEMA)
    connection.execute("BEGIN IMMEDIATE")
    scope = (report["interface"], report["subnet"])
    hosts = report["hosts"]
    mac_count = Counter(record["mac"] for record in hosts if record.get("mac"))
    seen_ips = {row["ip"]: row for row in hosts}
    existing = connection.execute("""
        SELECT mac, ip_address FROM discovery_inventory WHERE interface = ? AND subnet = ?
    """, scope).fetchall()
    for known in existing:
        observed = seen_ips.get(known["ip_address"])
        reused = observed and observed.get("mac_confirmed") and observed["mac"] != known["mac"]
        state = "conflict" if reused or mac_count[known["mac"]] > 1 else "unconfirmed"
        connection.execute("""
            UPDATE discovery_inventory SET state = ? WHERE interface = ? AND subnet = ? AND mac = ?
        """, (state, *scope, known["mac"]))

    observed_at = datetime.now(timezone.utc).isoformat()
    for record in hosts:
        mac = record.get("mac")
        if not record.get("mac_confirmed") or not mac or mac_count[mac] != 1:
            continue
        connection.execute("""
            INSERT INTO discovery_inventory
                (id, interface, subnet, mac, ip_address, discovered_name, observed_at, state)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'confirmed')
            ON CONFLICT (interface, subnet, mac) DO UPDATE SET
                ip_address = excluded.ip_address,
                discovered_name = COALESCE(excluded.discovered_name, discovery_inventory.discovered_name),
                observed_at = excluded.observed_at, state = 'confirmed'
        """, (str(uuid4()), *scope, mac, record["ip"], record.get("hostname"), observed_at))
    refresh_bindings(connection)


def list_inventory(connection: sqlite3.Connection) -> list[dict]:
    connection.execute(SCHEMA)
    return [dict(row) for row in connection.execute("""
        SELECT id, interface, subnet, mac, ip_address,
               COALESCE(alias, discovered_name, ip_address) AS name,
               discovered_name, observed_at, state
        FROM discovery_inventory ORDER BY interface, subnet, name, mac
    """)]


def rename_inventory(connection: sqlite3.Connection, identifier: str, name: str) -> None:
    connection.execute(SCHEMA)
    updated = connection.execute(
        "UPDATE discovery_inventory SET alias = ? WHERE id = ?", (name, identifier)
    )
    if not updated.rowcount:
        raise ValueError("Identidade descoberta não encontrada.")
