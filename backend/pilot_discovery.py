"""Reconcile evidence from the directly connected pilot subnet."""

from collections import Counter
import sqlite3
import subprocess
from ipaddress import IPv4Address
from time import monotonic, sleep
from uuid import uuid4

import psycopg

from agent.discovery import discover, normalized_mac
from agent.inventory import PILOT_IDENTITIES
from agent.storage import open_database


def reconcile(db, connection, tenant, site, agent, report):
    observations = []
    for item in report["hosts"]:
        mac = normalized_mac(item.get("mac")) if item.get("mac_confirmed") else None
        if mac or {"icmp_reply", "local_interface"}.intersection(item["evidence"]):
            observations.append((str(IPv4Address(item["ip"])), mac, item["gateway"]))
    counts = Counter(mac for _, mac, _ in observations if mac)
    added = 0
    with open_database(db) as local:
        local.execute(PILOT_IDENTITIES)
        local.execute("BEGIN IMMEDIATE")
        with connection.transaction():
            rows = connection.execute("""
                SELECT id, host(ip_address), inventory_mac, inventory_state FROM monitor.devices
                WHERE tenant_id=%s AND site_id=%s AND agent_id=%s
            """, (tenant, site, agent)).fetchall()
            by_ip = {
                address: (identifier, state)
                for identifier, address, mac, state in rows if address and not mac
            }
            by_mac = {mac: (identifier, address) for identifier, address, mac, _ in rows if mac}
            occupied = {address for _, address, mac, _ in rows if mac}
            confirmed = {address: mac for address, mac, _ in observations if mac and counts[mac] == 1}
            for old_mac, (identifier, address) in by_mac.items():
                if address in confirmed and confirmed[address] != old_mac:
                    connection.execute("""
                        UPDATE monitor.devices SET inventory_state='conflict'
                        WHERE tenant_id=%s AND id=%s
                    """, (tenant, identifier))
                    local.execute("UPDATE pilot_lan_identities SET state='conflict' WHERE device_id=?",
                                  (str(identifier),))
            for address, mac, gateway in observations:
                if mac and counts[mac] != 1:
                    continue
                previous = by_mac.get(mac) if mac else None
                first_discovery = False
                if previous is None:
                    legacy = by_ip.pop(address, None)
                    if legacy is None and not mac and address in occupied:
                        continue
                    if legacy is None:
                        first_discovery = True
                        identifier = uuid4()
                        name = "Roteador" if gateway else f"Dispositivo {address}"
                        connection.execute("""
                            INSERT INTO monitor.devices (tenant_id, site_id, agent_id, id, name, ip_address)
                            VALUES (%s,%s,%s,%s,%s,%s)
                        """, (tenant, site, agent, identifier, name, address))
                        added += 1
                    else:
                        identifier, state = legacy
                        first_discovery = state == "unconfirmed"
                else:
                    identifier = previous[0]
                if mac:
                    connection.execute("""
                        UPDATE monitor.devices SET ip_address=%s::inet, inventory_mac=%s, inventory_state='confirmed',
                            inventory_updated_at=CASE WHEN ip_address IS DISTINCT FROM %s::inet
                                OR inventory_state IS DISTINCT FROM 'confirmed' THEN statement_timestamp()
                                ELSE inventory_updated_at END
                        WHERE tenant_id=%s AND id=%s
                    """, (address, mac, address, tenant, identifier))
                    if first_discovery:
                        connection.execute("""
                            INSERT INTO monitor.alerts
                                (tenant_id, site_id, agent_id, device_id, event_id, kind, observed_at)
                            VALUES (%s,%s,%s,%s,%s,'discovery',statement_timestamp())
                        """, (tenant, site, agent, identifier, uuid4()))
                    local.execute("""
                        INSERT INTO pilot_lan_identities VALUES (?, ?, ?, ?, 'confirmed')
                        ON CONFLICT(device_id) DO UPDATE SET mac=excluded.mac, interface=excluded.interface,
                            subnet=excluded.subnet, state=excluded.state
                    """, (str(identifier), mac, report["interface"], report["subnet"]))
                local.execute("""
                    INSERT INTO devices (id, name, ip_address) VALUES (?, ?, ?)
                    ON CONFLICT (id) DO UPDATE SET ip_address=excluded.ip_address,
                        streak=0 WHERE devices.ip_address != excluded.ip_address
                """, (str(identifier), f"Dispositivo {address}", address))
    return added


def run_discovery(db, dsn, tenant, site, agent, subnet, interface, interval=120):
    while True:
        started = monotonic()
        try:
            report = discover(subnet, interface, details=True)
            with psycopg.connect(dsn, connect_timeout=3, autocommit=True) as connection:
                added = reconcile(db, connection, tenant, site, agent, report)
            print(f"Descoberta automática: {len(report['hosts'])} observados, {added} novos.", flush=True)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, psycopg.Error, sqlite3.Error) as exc:
            print(f"Descoberta automática adiada: {type(exc).__name__}.", flush=True)
        sleep(max(1, interval - (monotonic() - started)))
