"""Client for a separately deployed, trusted TCP verifier."""

import json
from ipaddress import IPv4Address
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from agent.port_report import COMMON_PORTS

PORTCHECKER_URL = "https://portchecker.io/api/query"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def configured_wans(raw):
    entries = json.loads(raw)
    if not isinstance(entries, dict):
        raise ValueError("MONITOR_EXTERNAL_PORT_WANS deve ser um objeto JSON.")
    wans = []
    for name, value in entries.items():
        if not isinstance(value, str):
            raise ValueError("Informe o IPv4 público da WAN como texto.")
        address = IPv4Address(value)
        if not name.strip() or not address.is_global or address.is_multicast:
            raise ValueError("Informe nomes e IPv4 públicos válidos para as WANs.")
        wans.append({"name": name, "ip_address": str(address)})
    return wans


def verifier_url(value):
    if value:
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.fragment:
            raise ValueError("Configure um endpoint HTTPS válido para o verificador externo.")
    return value


def verifier_ready(url, token):
    return url == PORTCHECKER_URL or bool(url and token)


def verify_ports(url, token, address, port):
    ports = [port] if port is not None else list(COMMON_PORTS)
    hosted = url == PORTCHECKER_URL
    payload = {"host" if hosted else "ip_address": address, "ports": ports}
    headers = {"Content-Type": "application/json"}
    if not hosted:
        headers["Authorization"] = "Bearer " + token
    request = Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=12) as response:
        result = json.loads(response.read(8193))
    if hosted:
        checks = result.get("check") if isinstance(result, dict) else None
        if (not isinstance(checks, list) or result.get("host") != address or result.get("error") is not False
                or len(checks) != len(ports)):
            raise ValueError("Resposta inválida do PortChecker.io.")
        statuses = {}
        for item in checks:
            if not isinstance(item, dict) or type(item.get("port")) is not int or type(item.get("status")) is not bool:
                raise ValueError("Resultado inválido do PortChecker.io.")
            statuses[str(item["port"])] = "open" if item["status"] else "not_reachable"
    else:
        statuses = result.get("results") if isinstance(result, dict) else None
    if not isinstance(statuses, dict) or set(statuses) != set(map(str, ports)):
        raise ValueError("Resposta inválida do verificador.")
    if any(status not in ("open", "refused", "no_response", "not_reachable") for status in statuses.values()):
        raise ValueError("Estado inválido do verificador.")
    return {"ip_address": address, "results": [{"port": p, "status": statuses[str(p)]} for p in ports]}


def available_wans(configured, internet):
    address = internet.get("public_ipv4")
    if not address:
        return configured
    route = internet.get("public_ipv4_route") or {}
    label = "Saída observada por túnel" if route.get("tunnel") else "Saída observada"
    asn = internet.get("public_asn")
    if asn:
        label += f" (AS{asn})"
    return [{"name": label, "ip_address": address},
            *(wan for wan in configured if wan["ip_address"] != address)]
