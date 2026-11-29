import subprocess
from collections.abc import Callable

from .probes import probe_icmp, probe_tcp


def resolve_name(name: str, timeout: int) -> bool:
    try:
        result = subprocess.run(
            ["getent", "ahosts", "--", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False
    if result.returncode in (0, 2):
        return result.returncode == 0
    raise RuntimeError(f"getent terminou com código {result.returncode}")


def observation(target: str, probe: Callable[[], bool]) -> dict:
    try:
        result = "success" if probe() else "failure"
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        return {"target": target, "result": "error", "detail": str(error)}
    return {"target": target, "result": result}


def diagnose(
    gateway: str,
    timeout: int,
    *,
    external: tuple[str, int] | None = None,
    dns_name: str | None = None,
) -> dict:
    checks = {"gateway_icmp": observation(gateway, lambda: probe_icmp(gateway, timeout))}
    if external is not None:
        address, port = external
        checks["external_tcp"] = observation(
            f"{address} porta {port}", lambda: probe_tcp(address, port, timeout)
        )
    if dns_name is not None:
        checks["system_resolution"] = observation(
            dns_name, lambda: resolve_name(dns_name, timeout)
        )

    gateway_result = checks["gateway_icmp"]["result"]
    tcp_result = checks.get("external_tcp", {}).get("result")
    dns_result = checks.get("system_resolution", {}).get("result")
    hypotheses = []
    if gateway_result == "failure" and tcp_result == "success":
        hypotheses.append({
            "message": "O gateway pode filtrar ICMP. A conexão ao destino externo funcionou.",
            "confidence": "low",
        })
    if gateway_result == "success" and tcp_result == "failure":
        hypotheses.append({
            "message": "O destino, a porta ou o caminho externo podem estar indisponíveis.",
            "confidence": "low",
        })
    if tcp_result == "success" and dns_result == "failure":
        hypotheses.append({
            "message": "Pode haver um problema na resolução desse nome pelo sistema.",
            "confidence": "medium",
        })
    if gateway_result == "failure" and tcp_result == "failure":
        hypotheses.append({
            "message": "Pode haver uma falha de conectividade local. As sondagens falharam e a origem ainda é incerta.",
            "confidence": "low",
        })
    return {"checks": checks, "hypotheses": hypotheses}
