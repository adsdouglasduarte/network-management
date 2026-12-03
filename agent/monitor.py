import json
import os
import subprocess
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from time import monotonic, perf_counter, sleep

from .diagnostic_report import ping_report
from .discovery import discover
from .inventory import mark_conflict, probe_targets, record_discovery, verify_neighbor
from .pilot_controls import device_controls
from .probes import probe_icmp, probe_tcp
from .storage import open_database, save_observation


def monitor(
    db: Path,
    device_ids: list[str],
    tcp_port: int | None,
    timeout: int,
    interval: int,
    once: bool,
    failure_threshold: int,
    recovery_threshold: int,
    *, rediscovery: tuple[str, str, int] | None = None, all_registered: bool = False,
) -> bool:
    with open_database(db) as connection:
        addresses = probe_targets(connection)
    missing = dict.fromkeys(device_id for device_id in device_ids if device_id not in addresses)
    if missing:
        raise ValueError(f"Dispositivos não encontrados: {', '.join(missing)}")

    controls = os.getenv("MONITOR_PILOT_CONTROLS_DB")
    pilot_subnet = os.getenv("MONITOR_PILOT_LAN")
    pilot_interface = os.getenv("MONITOR_PILOT_INTERFACE")
    network = IPv4Network(pilot_subnet) if pilot_subnet else None
    next_discovery = 0.0
    while True:
        started_at = monotonic()
        cycle_ok = True
        if rediscovery and started_at >= next_discovery:
            subnet, interface, seconds = rediscovery
            next_discovery = started_at + seconds
            try:
                report = discover(subnet, interface, details=True)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                print(json.dumps({"result": "discovery_error", "error": str(error)}), flush=True)
                cycle_ok = False
            else:
                with open_database(db) as connection:
                    record_discovery(connection, report)
        with open_database(db) as connection:
            addresses = probe_targets(connection)
        paused = device_controls(controls) if controls else {}
        for device_id in (addresses if all_registered else dict.fromkeys(device_ids)):
            if device_id in paused:
                continue
            target = addresses[device_id]
            address, state, mac, interface, subnet = target
            if network:
                try:
                    if IPv4Address(address) not in network:
                        continue
                except ValueError:
                    continue
            observation = {"device_id": device_id}
            if mac and state != "confirmed":
                print(json.dumps({**observation, "result": "identity_unconfirmed"}), flush=True)
                continue
            initial_evidence = verify_neighbor(address, interface, subnet, mac) if mac else "confirmed"
            if initial_evidence == "out_of_scope":
                print(json.dumps({**observation, "result": "identity_unconfirmed"}), flush=True)
                continue
            if initial_evidence == "conflict":
                with open_database(db) as connection:
                    mark_conflict(connection, device_id, target)
                print(json.dumps({**observation, "result": "identity_conflict"}), flush=True)
                continue
            probe_started = perf_counter()
            try:
                success = (
                    (probe_icmp(address, timeout, interface=interface or pilot_interface)
                     if interface or pilot_interface else probe_icmp(address, timeout))
                    if tcp_port is None
                    else probe_tcp(address, tcp_port, timeout)
                )
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                cycle_ok = False
                observation.update(result="error", error=str(error))
            else:
                latency_ms = round((perf_counter() - probe_started) * 1000, 3) if success else None
                icmp_replies = None
                if success and tcp_port is None and network and (interface or pilot_interface):
                    quality = ping_report(address, interface or pilot_interface, count=5)
                    if quality["status"] == "success" and quality["sent"] == 5:
                        icmp_replies = quality["received"]
                evidence = verify_neighbor(address, interface, subnet, mac) if mac else "confirmed"
                if evidence in ("conflict", "out_of_scope") or (success and evidence != "confirmed"):
                    if evidence == "conflict":
                        with open_database(db) as connection:
                            mark_conflict(connection, device_id, target)
                    print(json.dumps({**observation, "result": "identity_unconfirmed"}), flush=True)
                    continue
                with open_database(db) as connection:
                    connection.execute("BEGIN IMMEDIATE")
                    if controls and device_id in device_controls(controls):
                        continue
                    if probe_targets(connection).get(device_id) != target:
                        continue
                    status = save_observation(
                        connection, device_id, success, failure_threshold, recovery_threshold, latency_ms,
                        transaction_started=True, icmp_replies=icmp_replies,
                    )
                observation.update(result="success" if success else "failure", status=status)
            print(json.dumps(observation, ensure_ascii=False), flush=True)
        if once:
            return cycle_ok
        elapsed = monotonic() - started_at
        sleep(max(0, interval - elapsed))
