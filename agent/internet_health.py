"""Measurements of the internet path visible from the local agent."""

import subprocess
from concurrent.futures import ThreadPoolExecutor
from ipaddress import IPv4Address
from datetime import datetime, timezone

from .diagnostic_report import ip_json, ping_report
from .network_info import kernel_tunnels
from .url_check import check_url

TARGETS = (("Google", "https://google.com.br/"), ("Cloudflare", "https://cloudflare.com/"))


def route_for(address, tunnels):
    try:
        route = next(iter(ip_json("route", "get", address)), {})
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    interface = route.get("dev")
    if not interface:
        return None
    return {"interface": interface, "gateway": route.get("gateway"), "tunnel": tunnels.get(interface)}


def measure_destination(target, tunnels):
    name, destination = target
    web = None
    if destination.startswith(("http://", "https://")):
        web = check_url(destination)
        address = web["connected_ipv4"] or next(iter(web["public_ipv4_addresses"]), None)
    else:
        ip = IPv4Address(destination)
        address = str(ip) if ip.is_global and not ip.is_multicast else None
    route = route_for(address, tunnels) if address else None
    ping = ping_report(address, route["interface"]) if route else {"status": "error"}
    return {"name": name, "destination": destination, "address": address, "route": route, "ping": ping,
            "http_status": web["http_status"] if web else None,
            "tcp_ok": bool(web and web["steps"]["tcp"]["status"] == "ok")}


def health_status(targets):
    available = sum(target["http_status"] is not None for target in targets)
    if available == len(targets) and available:
        degraded = any(
            target["ping"]["status"] == "success"
            and ((target["ping"].get("loss_percent") or 0) > 0
                 or (target["ping"].get("average_ms") or 0) >= 100)
            for target in targets
        )
        return "degraded" if degraded else "online"
    if available or any(target["tcp_ok"] or target["ping"]["status"] == "success" for target in targets):
        return "degraded"
    return "unconfirmed"


def measure_public_ipv4(echo_url):
    result = check_url(echo_url, public_ip_echo=True)
    if echo_url == "https://ipinfo.io/json" and not result.get("public_ipv4"):
        fallback = check_url("https://www.cloudflare.com/cdn-cgi/trace", public_ip_echo=True)
        if fallback.get("public_ipv4"):
            return {**fallback, "source": "Cloudflare"}
    return {**result, "source": "IPinfo" if echo_url == "https://ipinfo.io/json" else None}


def internet_health(wans, echo_url, extra=()):
    tunnels = kernel_tunnels() or {}
    with ThreadPoolExecutor(max_workers=len(TARGETS) + len(extra) + 1) as pool:
        jobs = [pool.submit(measure_destination, target, tunnels) for target in (*TARGETS, *extra)]
        echo = pool.submit(measure_public_ipv4, echo_url) if echo_url else None
        targets = [job.result() for job in jobs]
        egress = echo.result() if echo else None
    return {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "status": health_status(targets[:len(TARGETS)]),
        "public_ipv4": egress.get("public_ipv4") if egress else None,
        "public_ipv4_source": egress.get("source") if egress and egress.get("public_ipv4") else None,
        "public_asn": egress.get("public_asn") if egress else None,
        "public_as_organization": egress.get("public_as_organization") if egress else None,
        "public_ipv4_status": "measured" if egress and egress.get("public_ipv4") else
                              "unavailable" if echo_url else "unconfigured",
        "public_ipv4_route": route_for(egress["connected_ipv4"], tunnels)
                             if egress and egress["connected_ipv4"] else None,
        "targets": targets,
        "wans": [{"name": name, "status": "unmeasured"} for name in wans],
    }
