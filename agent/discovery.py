import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from threading import Lock
from time import monotonic, sleep

from .probes import probe_icmp

PROBES_PER_SECOND = 10
WORKERS = 12


def ip_json(*args: str) -> list:
    result = subprocess.run(
        ["ip", "-j", "-4", *args],
        capture_output=True, text=True, check=True, timeout=5,
    )
    return json.loads(result.stdout)


def normalized_mac(value: str | None) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", value):
        return None
    if int(value[:2], 16) & 1 or value == "00:00:00:00:00:00":
        return None
    return value.lower()


def reverse_name(address: IPv4Address) -> str | None:
    try:
        result = subprocess.run(
            ["getent", "hosts", str(address)], capture_output=True, text=True, timeout=2
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    fields = result.stdout.split()
    return fields[1] if result.returncode == 0 and len(fields) > 1 else None


def discover(subnet: str, interface: str, *, details: bool = False, resolve_names: bool = False) -> dict:
    network = IPv4Network(subnet)
    if network.prefixlen < 24:
        raise ValueError("Informe uma sub-rede IPv4 /24 ou menor.")
    links = ip_json("addr", "show", "dev", interface)
    local = [
        IPv4Interface(f"{entry['local']}/{entry['prefixlen']}")
        for link in links
        for entry in link["addr_info"]
        if entry["family"] == "inet"
    ]
    if not any(network.subnet_of(address.network) for address in local):
        raise ValueError("A sub-rede precisa estar diretamente conectada à interface indicada.")

    local_ips = {address.ip for address in local if address.ip in network}
    hosts = {address: ["local_interface"] for address in local_ips}
    candidates = set(network.hosts()) - local_ips
    lock = Lock()
    next_probe = 0.0
    fresh_replies = {}

    def check(address: IPv4Address) -> tuple[IPv4Address, bool, str | None]:
        nonlocal next_probe
        with lock:
            sleep(max(0, next_probe - monotonic()))
            next_probe = monotonic() + 1 / PROBES_PER_SECOND
        replied = probe_icmp(str(address), 1, interface=interface)
        mac = None
        if replied and (details or resolve_names):
            try:
                rows = ip_json("neigh", "show", "to", str(address), "dev", interface)
                mac = next((normalized_mac(row.get("lladdr")) for row in rows
                            if "REACHABLE" in row.get("state", [])), None)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        return address, replied, mac

    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        for address, replied, mac in executor.map(check, sorted(candidates)):
            if replied:
                hosts[address] = ["icmp_reply"]
                if mac:
                    fresh_replies[address] = mac

    neighbors = {}
    for entry in ip_json("neigh", "show", "dev", interface):
        address = IPv4Address(entry["dst"])
        states = set(entry.get("state", []))
        if address in candidates and entry.get("lladdr") and states & {
            "REACHABLE", "STALE", "DELAY", "PROBE", "PERMANENT",
        }:
            hosts.setdefault(address, []).append("neighbor_cache")
            neighbors[address] = (normalized_mac(entry["lladdr"]), "REACHABLE" in states)

    gateways = {
        IPv4Address(route["gateway"])
        for route in ip_json("route", "show", "default", "dev", interface)
        if "gateway" in route
    }
    records = [
        {"ip": str(address), "evidence": hosts[address], "gateway": address in gateways}
        for address in sorted(hosts)
    ]
    if details or resolve_names:
        macs = [
            normalized_mac(link.get("address"))
            for link in (ip_json("link", "show", "dev", interface) if local_ips else [])
        ]
        local_mac = next((mac for mac in macs if mac is not None), None)
        for address, record in zip(sorted(hosts), records):
            mac, fresh = neighbors.get(address, (None, False))
            if mac and fresh_replies.get(address) == mac:
                fresh = True
            if address in local_ips:
                mac, fresh = local_mac, True
            record.update(mac=mac, mac_confirmed=bool(
                mac and fresh and (address in local_ips or "icmp_reply" in hosts[address])
            ))
            if resolve_names:
                record["hostname"] = reverse_name(address)

    return {"subnet": str(network), "interface": interface, "hosts": records}
