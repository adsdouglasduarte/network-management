"""Bounded TCP and UDP availability checks for devices registered on the local site."""

import errno
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from ipaddress import IPv4Address

from .diagnostic_report import Scope, ip_json
from .probes import probe_tcp

COMMON_PORTS = {
    22: "SSH", 23: "Telnet", 53: "DNS", 80: "HTTP", 139: "NetBIOS", 443: "HTTPS", 445: "SMB",
    1433: "SQL Server", 3306: "MySQL", 3389: "Área de trabalho remota",
    5432: "PostgreSQL", 5555: "ADB", 8000: "HTTP alternativo", 8080: "HTTP alternativo",
    8443: "HTTPS alternativo", 9100: "Impressão",
}


COMMON_UDP_PORTS = {
    53: "DNS", 123: "NTP", 161: "SNMP", 1900: "SSDP (UPnP)", 5353: "mDNS",
}

UDP_PAYLOADS = {
    53: bytes.fromhex("4d5200000001000000000000") + b"\x07example\x03com\x00\x00\x01\x00\x01",
    123: b"\x23" + bytes(47),
    1900: (b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n'
           b'MAN: "ssdp:discover"\r\nMX: 1\r\nST: upnp:rootdevice\r\n\r\n'),
    5353: (bytes.fromhex("4d5200000001000000000000")
           + b"\x09_services\x07_dns-sd\x04_udp\x05local\x00\x00\x0c\x00\x01"),
}


def probe_udp(address: str, port: int) -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(1.5)
            client.connect((address, port))
            client.send(UDP_PAYLOADS.get(port, b""))
            client.recv(2048)
            return "open"
    except TimeoutError:
        return "no_response"
    except OSError as exc:
        return "refused" if exc.errno == errno.ECONNREFUSED else "error"


def port_report(scope: Scope, devices: list[dict], *, port: int | None = None, protocol: str = "tcp") -> dict:
    default_ports = COMMON_UDP_PORTS if protocol == "udp" else COMMON_PORTS
    ports = list(default_ports) if port is None else [port]
    local_addresses = scope.local_addresses()
    for device in devices:
        address = device["ip_address"]
        if not address or not scope.includes(address):
            raise ValueError("Um dos equipamentos está fora da sub-rede habilitada.")
        interface = "lo" if IPv4Address(address) in local_addresses else scope.interface
        rows = ip_json("route", "get", address)
        if not rows or rows[0].get("dev") != interface or rows[0].get("gateway"):
            raise ValueError("Um dos equipamentos está fora da rota local do agente.")

    def check(address, port):
        if protocol == "udp":
            return probe_udp(address, port)
        try:
            return "open" if probe_tcp(address, port, 0.75) else "no_connection"
        except OSError:
            return "error"

    with ThreadPoolExecutor(max_workers=6) as pool:
        pending = [
            (device, [(port, pool.submit(check, device["ip_address"], port)) for port in ports])
            for device in devices
        ]
        results = []
        for device, checks in pending:
            statuses = [(port, future.result()) for port, future in checks]
            results.append({
                **device,
                "open_ports": [{"port": port, "service_hint": default_ports.get(port)}
                               for port, status in statuses if status == "open"],
                "errors": sum(status == "error" for _, status in statuses),
                **({"udp_results": [{"port": port, "status": status, "service_hint": default_ports.get(port)}
                                    for port, status in statuses]} if protocol == "udp" else {}),
            })
    return {"observed_at": datetime.now(timezone.utc).isoformat(),
            "protocol": protocol, "checked_ports": ports, "devices": results}
