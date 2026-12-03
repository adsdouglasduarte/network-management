import json
import os
import re
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from ipaddress import IPv4Address, IPv4Interface, IPv4Network

from .discovery import ip_json, normalized_mac
from .network_info import network_info

PING_COUNT = 20
MAX_HOSTS = 6


@dataclass(frozen=True)
class Scope:
    subnet: IPv4Network
    interface: str

    def local_addresses(self) -> set[IPv4Address]:
        links = ip_json("addr", "show", "dev", self.interface)
        addresses = {
            IPv4Interface(f"{item['local']}/{item['prefixlen']}")
            for link in links for item in link["addr_info"] if item["family"] == "inet"
        }
        if not any(self.subnet.subnet_of(item.network) for item in addresses):
            raise ValueError("A sub-rede autorizada não está conectada à interface configurada.")
        return {item.ip for item in addresses if item.ip in self.subnet}

    def includes(self, value: str) -> bool:
        try:
            address = IPv4Address(value)
        except ValueError:
            return False
        return address in self.subnet and address not in (self.subnet.network_address, self.subnet.broadcast_address)


def run_probe(command: list[str], timeout: int):
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, "LC_ALL": "C"})


def ping_report(address: str, interface: str, *, count: int = PING_COUNT) -> dict:
    try:
        result = run_probe(["ping", "-4", "-n", "-I", interface, "-c", str(count),
                            "-i", "0.2", "-W", "1", "--", address], 10)
    except (OSError, subprocess.SubprocessError):
        return {"status": "error"}
    counts = re.search(r"(\d+) packets transmitted, (\d+) received", result.stdout)
    if result.returncode not in (0, 1) or not counts:
        return {"status": "error"}
    sent, received = map(int, counts.groups())
    if not sent:
        return {"status": "error"}
    rtt = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)/[\d.]+ ms", result.stdout)
    samples = sorted(
        (int(sequence), float(latency))
        for sequence, latency in re.findall(r"icmp_seq=(\d+).*?time=([\d.]+) ms", result.stdout)
    )
    differences = [
        abs(right - left) for (seq, left), (next_seq, right) in zip(samples, samples[1:])
        if next_seq == seq + 1
    ]
    return {"status": "success" if received else "no_reply", "sent": sent, "received": received,
            "jitter_ms": round(sum(differences) / len(differences), 3) if differences else None,
            "loss_percent": round((sent - received) * 100 / sent, 1),
            "min_ms": float(rtt[1]) if rtt else None,
            "average_ms": float(rtt[2]) if rtt else None,
            "max_ms": float(rtt[3]) if rtt else None}


def route_report(address: str, interface: str, *, public: bool = False) -> dict:
    max_hops = 24 if public else 8
    try:
        result = run_probe(["mtr", "-4", "-n", "-r", "-j", "-c", "3", "-m", str(max_hops),
                            "-G", "1", "-I", interface, "--", address], 30 if public else 10)
        if result.returncode != 0:
            return {"status": "unavailable", "tool": "mtr"}
        hubs = json.loads(result.stdout)["report"]["hubs"]
        return {"status": "success", "tool": "mtr", "hops": [
            {"hop": entry.get("count"), "host": entry.get("host"), "loss_percent": entry.get("Loss%"),
             "average_ms": entry.get("Avg")} for entry in hubs[:max_hops]
        ]}
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
        return {"status": "unavailable", "tool": "mtr"}


def traceroute_report(address: str, interface: str, *, public: bool = False) -> dict:
    max_hops = 24 if public else 8
    try:
        tool = run_probe(["traceroute", "--version"], 2)
        if tool.returncode != 0:
            return {"status": "unavailable"}
        # GNU inetutils already prints numeric hops by default. Other variants need -n.
        options = [] if "GNU inetutils" in tool.stdout else ["-n"]
        routes = ip_json("route", "get", address)
        if not routes or routes[0].get("dev") != interface or (not public and routes[0].get("gateway")):
            return {"status": "outside_scope"}
        result = run_probe(["traceroute", *options, "-I", "-m", str(max_hops), "-q", "1",
                            "-w", "1", "--", address], 30 if public else 12)
        if result.returncode != 0:
            return {"status": "unavailable"}
        hops = []
        for line in result.stdout.splitlines():
            match = re.match(r"^\s*(\d+)\s+(.*)$", line)
            if not match:
                continue
            host = re.search(r"\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b", match[2])
            elapsed = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*ms", match[2])
            hops.append({"hop": int(match[1]), "host": host[0] if host else None,
                         "time_ms": float(elapsed[1]) if elapsed else None})
        return {"status": "success" if hops else "unavailable", "hops": hops[:max_hops]}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"status": "unavailable"}


def assess_conflicts(scope: Scope, devices: list[dict]) -> list[dict]:
    claims = defaultdict(set)
    entries = ip_json("neigh", "show", "dev", scope.interface)
    for entry in entries:
        address = entry.get("dst")
        mac = normalized_mac(entry.get("lladdr"))
        if address and scope.includes(address) and mac and "REACHABLE" in entry.get("state", []):
            claims[address].add(mac)
    configured = defaultdict(set)
    hints = []
    for item in devices:
        address, mac = item["ip_address"], item.get("mac")
        if not address or not scope.includes(address):
            continue
        configured[address].add(item["device_id"])
        if mac and claims[address] and claims[address] != {mac}:
            hints.append({"ip": address, "kind": "different_mac", "observed_macs": sorted(claims[address])})
    for address, identities in configured.items():
        if len(identities) > 1:
            hints.append({"ip": address, "kind": "duplicate_registration"})
    for address, macs in claims.items():
        if len(macs) > 1:
            hints.append({"ip": address, "kind": "multiple_neighbor_macs", "observed_macs": sorted(macs)})
    return hints


def diagnose_network(scope: Scope, devices: list[dict], *, selected: dict | None = None) -> dict:
    local = scope.local_addresses()

    def check(item: dict, *, trace: bool = False) -> dict:
        address = item["ip_address"]
        if not address or not scope.includes(address):
            return {**item, "ping": {"status": "outside_scope"}}
        interface = "lo" if IPv4Address(address) in local else scope.interface
        rows = ip_json("route", "get", address)
        if not rows or rows[0].get("dev") != interface or rows[0].get("gateway"):
            return {**item, "ping": {"status": "outside_scope"}}
        probe = {**item, "ping": ping_report(address, interface)}
        if trace:
            probe["route"] = route_report(address, interface)
            probe["traceroute"] = traceroute_report(address, interface)
        return probe

    report = {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "interface": scope.interface,
        "subnet": str(scope.subnet),
        "conflicts": assess_conflicts(scope, devices),
    }
    if selected:
        report["devices"] = [check(selected, trace=True)]
        return report
    report.update(network_info())
    candidates = [
        route for route in report["default_ipv4_routes"]
        if route["interface"] == scope.interface and route["gateway"] and scope.includes(route["gateway"])
    ]
    gateway = min(candidates, key=lambda route: route["metric"] or 0)["gateway"] if candidates else None
    report["gateway"] = check({"name": "Gateway", "ip_address": gateway}, trace=True) if gateway else None
    eligible = [item for item in devices if item["ip_address"] and scope.includes(item["ip_address"])]
    with ThreadPoolExecutor(max_workers=3) as pool:
        report["devices"] = list(pool.map(check, eligible[:MAX_HOSTS]))
    report["devices_not_tested"] = max(0, len(devices) - MAX_HOSTS)
    return report
