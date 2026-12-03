"""On-demand HTTP diagnostics for public destinations."""

import http.client
import ipaddress
import json
import re
import socket
import ssl
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from threading import Timer
from time import monotonic
from urllib.parse import quote, urlsplit

from .diagnostic_report import ip_json, ping_report, route_report, traceroute_report
from .network_info import kernel_tunnels

TIMEOUT = 4


def resolve_ipv4(host):
    result = subprocess.run(
        [sys.executable, "-I", "-c",
         "import json,socket,sys; print(json.dumps(socket.gethostbyname_ex(sys.argv[1])[2]))", host],
        capture_output=True, check=True, timeout=TIMEOUT,
    )
    return json.loads(result.stdout)


def connect_ipv4(addresses, port):
    deadline = monotonic() + TIMEOUT
    for address in addresses:
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        try:
            return socket.create_connection((str(address), port), min(remaining, 2)), str(address)
        except OSError:
            continue
    raise OSError("Nenhum endereço respondeu")


def interrupt_http(connection):
    with suppress(OSError):
        connection.shutdown(socket.SHUT_RDWR)


def public_route(address):
    report = {"address": address, "interface": None, "gateway": None,
              "kernel_route": "unknown", "ping": {"status": "error"},
              "route": {"status": "unavailable"}, "traceroute": {"status": "unavailable"}}
    try:
        routes = ip_json("route", "get", address)
    except subprocess.CalledProcessError as exc:
        if "Network is unreachable" in (exc.stderr or ""):
            report["kernel_route"] = "unreachable"
        return report
    except (OSError, ValueError, subprocess.SubprocessError):
        return report
    if not routes or not routes[0].get("dev"):
        return report
    interface = routes[0]["dev"]
    tunnels = kernel_tunnels()
    report.update(interface=interface, gateway=routes[0].get("gateway"), kernel_route="found",
                  tunnel_type=(tunnels or {}).get(interface))
    with ThreadPoolExecutor(max_workers=3) as pool:
        ping = pool.submit(ping_report, address, interface)
        mtr = pool.submit(route_report, address, interface, public=True)
        trace = pool.submit(traceroute_report, address, interface, public=True)
        report.update(ping=ping.result(), route=mtr.result(), traceroute=trace.result())
    return report


def summarize(report):
    path = report["network"]
    address = path["address"]
    ping = path["ping"]
    hops = path["route"].get("hops", []) + path["traceroute"].get("hops", [])
    reached = ping["status"] == "success" or any(hop["host"] == address for hop in hops)
    same_tcp = report["connected_ipv4"] == address
    findings = []
    if ping["status"] == "no_reply":
        findings.append("O ping ficou sem resposta. ICMP pode estar filtrado ou limitado no caminho ou no destino.")
    if same_tcp or reached:
        findings.append("Há evidência de alcance do IP analisado por " + ("TCP." if same_tcp else "ICMP."))
    elif report["connected_ipv4"]:
        findings.append("O serviço respondeu à conexão TCP em outro IP. O alcance do IP analisado na rota ficou inconclusivo.")
    else:
        findings.append("O alcance do destino ficou inconclusivo. Confira o serviço e compare o teste com o agente conectado a outra rede de internet.")
    if path["kernel_route"] == "unreachable":
        findings.append("O sistema local informou que a rede está inalcançável. Verifique a rota padrão, o gateway e a VPN.")
    if not any(hop["host"] == address for hop in hops):
        findings.append("MTR e traceroute não confirmaram o último salto. Filtragem, limite de saltos ou falha de rota podem explicar o resultado.")
        if not same_tcp and not reached:
            findings.append("Se o destino responder em outra rede, envie os dois relatórios ao provedor para investigar o caminho da conexão original.")
    if report["http_status"] is not None:
        findings.append(f"O serviço devolveu HTTP {report['http_status']}.")
    return findings


def parse_public_ip_echo(raw):
    text = raw.decode("utf-8").strip()
    if text.startswith("{"):
        data = json.loads(text)
    elif (match := re.search(r"^ip=([^\s]+)$", text, re.MULTILINE)):
        data = {"clientIp": match[1]}
    else:
        data = {"clientIp": text}
    address = ipaddress.IPv4Address(data.get("clientIp") or data.get("ip"))
    if not address.is_global or address.is_multicast:
        return {}
    asn = data.get("asn")
    organization = data.get("asOrganization")
    legacy_org = data.get("org")
    if not asn and isinstance(legacy_org, str):
        match = re.fullmatch(r"AS([0-9]{1,10})(?:\s+(.+))?", legacy_org.strip())
        if match:
            asn = int(match[1])
            organization = match[2]
    return {
        "public_ipv4": str(address),
        "public_asn": asn if type(asn) is int and 0 < asn < 2**32 else None,
        "public_as_organization": organization.strip()[:160] if isinstance(organization, str) else None,
    }


def parse_target(url):
    if any(character.isspace() or ord(character) < 32 or ord(character) == 127 for character in url):
        raise ValueError("Informe uma URL sem espaços ou caracteres de controle.")
    try:
        literal = str(ipaddress.IPv4Address(url))
    except ipaddress.AddressValueError:
        literal = None
    try:
        parts = urlsplit("https://" + literal if literal else url)
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise ValueError("Informe uma URL válida.") from exc
    default_port = {"http": 80, "https": 443}.get(parts.scheme)
    if (default_port is None or not host or parts.netloc.lower() not in (host, f"{host}:{default_port}")
            or port not in (None, default_port)):
        raise ValueError("Use uma URL HTTP ou HTTPS em porta padrão, sem credenciais.")
    host = host.encode("idna").decode("ascii").lower().removesuffix(".")
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host) or len(host) > 253:
        raise ValueError("Informe um domínio completo ou um endereço IPv4 público.")
    target = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    if parts.query:
        target += "?" + quote(parts.query, safe="/?%:@!$&'()*+,;=-._~")

    return parts.scheme, host, default_port, target, literal


def check_url(url, *, include_network=False, public_ip_echo=False):
    scheme, host, default_port, target, literal = parse_target(url)
    report = {"host": host, "connected_ipv4": None, "public_ipv4_addresses": [],
              "http_status": None, "steps": {}}
    steps = report["steps"]
    for step in ("dns", "tcp", "tls", "http"):
        steps[step] = {"status": "skipped", "message": "Etapa não executada."}

    def record(step, status, message):
        steps[step] = {"status": status, "message": message}

    try:
        try:
            addresses = [ipaddress.IPv4Address(host)]
        except ipaddress.AddressValueError:
            addresses = [ipaddress.IPv4Address(item) for item in resolve_ipv4(host + ".")]
    except (OSError, ValueError, subprocess.SubprocessError):
        record("dns", "error", "Não foi possível resolver o endereço IPv4.")
        return report
    if not addresses or any(not address.is_global or address.is_multicast for address in addresses):
        record("dns", "error", "O teste exige que todos os endereços IPv4 do destino sejam públicos.")
        return report
    report["public_ipv4_addresses"] = list(dict.fromkeys(map(str, addresses)))
    record("dns", "ok", "Endereço IPv4 público validado.")

    if include_network:
        with ThreadPoolExecutor(max_workers=1) as pool:
            network = pool.submit(public_route, str(addresses[0]))
            check_service(report, addresses, host, default_port, scheme, target, literal, public_ip_echo)
            report["network"] = network.result()
        report["findings"] = summarize(report)
    else:
        check_service(report, addresses, host, default_port, scheme, target, literal, public_ip_echo)
    return report


def check_service(report, addresses, host, default_port, scheme, target, literal, public_ip_echo):
    def record(step, status, message):
        report["steps"][step] = {"status": status, "message": message}

    if literal:
        record("dns", "skipped", "Foi informado diretamente um IPv4 público.")
        record("tls", "skipped", "Informe uma URL HTTPS para verificar o certificado.")
        record("http", "skipped", "Informe uma URL HTTP ou HTTPS para verificar o serviço web.")
    try:
        connection, connected_ipv4 = connect_ipv4(addresses, default_port)
    except OSError:
        record("tcp", "error", f"Não foi possível conectar à porta {default_port}.")
        return report
    report["connected_ipv4"] = connected_ipv4
    record("tcp", "ok", f"Conexão estabelecida na porta {default_port}.")

    with connection:
        if literal:
            return
        connection.settimeout(TIMEOUT)
        client = http.client.HTTPConnection(host, default_port, timeout=TIMEOUT)
        client.auto_open = 0
        if scheme == "https":
            try:
                client.sock = ssl.create_default_context().wrap_socket(connection, server_hostname=host)
            except ssl.SSLCertVerificationError:
                record("tls", "error", "O certificado HTTPS não passou na validação.")
                return report
            except OSError:
                record("tls", "error", "Não foi possível estabelecer a conexão segura.")
                return report
            record("tls", "ok", "Conexão segura estabelecida e certificado validado.")
        else:
            client.sock = connection
            record("tls", "skipped", "HTTP não usa TLS.")
        deadline = Timer(TIMEOUT, interrupt_http, (client.sock,))
        deadline.start()
        try:
            client.request("GET" if public_ip_echo else "HEAD", target, headers={"Connection": "close"})
            with client.getresponse() as response:
                status = response.status
                if public_ip_echo and status == 200:
                    raw = response.read(4097)
                    if len(raw) <= 4096:
                        with suppress(ValueError):
                            report.update(parse_public_ip_echo(raw))
            report["http_status"] = status
            if status in (405, 501):
                record("http", "error", f"HTTP {status}. O servidor não aceitou o método HEAD.")
            elif 300 <= status < 400:
                record("http", "ok", f"HTTP {status}. O servidor respondeu com redirecionamento.")
            else:
                record("http", "ok" if 200 <= status < 300 else "error", f"O servidor retornou HTTP {status}.")
        except (OSError, http.client.HTTPException, ValueError):
            record("http", "error", "Não foi possível ler uma resposta HTTP válida.")
        finally:
            deadline.cancel()
            client.close()
    return report
