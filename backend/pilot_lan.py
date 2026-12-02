"""Select the directly connected Ethernet or Wi-Fi LAN for the local pilot."""

from ipaddress import IPv4Interface, IPv4Network

from agent.discovery import ip_json


def lan_scope(interface=None):
    links = ip_json("-details", "link", "show", "up")
    allowed = {
        link["ifname"] for link in links
        if link.get("link_type") == "ether"
        and "LOWER_UP" in link.get("flags", [])
        and (not link.get("linkinfo", {}).get("info_kind") or link["ifname"] == interface)
    }
    routes = sorted(ip_json("route", "show", "default"), key=lambda row: row.get("metric", 0))
    preferred = [interface] if interface else [row.get("dev") for row in routes] + sorted(allowed)
    addresses = {row["ifname"]: row["addr_info"] for row in ip_json("addr", "show", "up")}
    for name in preferred:
        if name not in allowed:
            continue
        for row in addresses.get(name, []):
            if row.get("family") != "inet" or row.get("scope") != "global":
                continue
            address = IPv4Interface(f"{row['local']}/{row['prefixlen']}")
            network = address.network
            if network.prefixlen < 24:
                network = IPv4Network(f"{address.ip}/24", strict=False)
            return str(network), name
    raise ValueError("Nenhuma interface LAN ativa com IPv4 foi encontrada.")
