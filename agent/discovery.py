import json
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


def discover(subnet: str, interface: str) -> dict:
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

    def check(address: IPv4Address) -> tuple[IPv4Address, bool]:
        nonlocal next_probe
        with lock:
            sleep(max(0, next_probe - monotonic()))
            next_probe = monotonic() + 1 / PROBES_PER_SECOND
        return address, probe_icmp(str(address), 1, interface=interface)

    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        for address, replied in executor.map(check, sorted(candidates)):
            if replied:
                hosts[address] = ["icmp_reply"]

    for entry in ip_json("neigh", "show", "dev", interface):
        address = IPv4Address(entry["dst"])
        states = set(entry.get("state", []))
        if address in candidates and entry.get("lladdr") and states & {
            "REACHABLE", "STALE", "DELAY", "PROBE", "PERMANENT",
        }:
            hosts.setdefault(address, []).append("neighbor_cache")

    gateways = {
        IPv4Address(route["gateway"])
        for route in ip_json("route", "show", "default", "dev", interface)
        if "gateway" in route
    }
    return {
        "subnet": str(network),
        "interface": interface,
        "hosts": [
            {"ip": str(address), "evidence": hosts[address], "gateway": address in gateways}
            for address in sorted(hosts)
        ],
    }
