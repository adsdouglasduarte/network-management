import subprocess

from .discovery import ip_json

TUNNEL_TYPES = {"vpn", "wireguard", "tun", "ip-tunnel"}
KERNEL_TUNNEL_TYPES = {"wireguard", "tun", "ipip", "sit", "gre", "gretap", "vti", "xfrm"}


def kernel_tunnels() -> dict[str, str] | None:
    try:
        links = ip_json("-details", "link", "show", "up")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return {
        link["ifname"]: kind
        for link in links
        if link.get("ifname")
        and (kind := link.get("linkinfo", {}).get("info_kind")) in KERNEL_TUNNEL_TYPES
    }


def nmcli(*args: str) -> list[str] | None:
    try:
        result = subprocess.run(["nmcli", "--terse", "--escape", "no", *args],
                                capture_output=True, text=True, check=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.splitlines()


def network_info() -> dict:
    routes = ip_json("route", "show", "default")
    connections = nmcli("--fields", "TYPE,DEVICE", "connection", "show", "--active")
    wifi = nmcli("--fields", "IN-USE,SSID", "device", "wifi", "list", "--rescan", "no")
    kernel = kernel_tunnels()
    tunnels = dict(kernel or {})
    tunnels.update(
        (interface, kind)
        for line in connections or []
        for kind, _, interface in [line.partition(":")]
        if kind in TUNNEL_TYPES and interface and interface != "--"
    )
    wireless = None
    if wifi is not None:
        networks: dict[str, bool] = {}
        for line in wifi:
            active, _, ssid = line.partition(":")
            if ssid:
                networks[ssid] = networks.get(ssid, False) or active == "*"
        wireless = [{"ssid": ssid, "active": active} for ssid, active in sorted(networks.items())]
    return {
        "default_ipv4_routes": [
            {"gateway": route.get("gateway"), "interface": route.get("dev"), "metric": route.get("metric")}
            for route in routes
        ],
        "vpn_or_tunnel_indicators": None if connections is None and kernel is None else [
            {"type": kind, "interface": interface} for interface, kind in sorted(tunnels.items())
        ],
        "wifi_cached": wireless,
    }
