import json
import subprocess
from pathlib import Path
from time import monotonic, perf_counter, sleep

from .probes import probe_icmp, probe_tcp
from .storage import list_devices, open_database, save_observation


def monitor(
    db: Path,
    device_ids: list[str],
    tcp_port: int | None,
    timeout: int,
    interval: int,
    once: bool,
    failure_threshold: int,
    recovery_threshold: int,
) -> bool:
    with open_database(db) as connection:
        addresses = {device["id"]: device["ip_address"] for device in list_devices(connection)}
    missing = dict.fromkeys(device_id for device_id in device_ids if device_id not in addresses)
    if missing:
        raise ValueError(f"Dispositivos não encontrados: {', '.join(missing)}")

    while True:
        started_at = monotonic()
        cycle_ok = True
        for device_id in dict.fromkeys(device_ids):
            address = addresses[device_id]
            observation = {"device_id": device_id}
            probe_started = perf_counter()
            try:
                success = (
                    probe_icmp(address, timeout)
                    if tcp_port is None
                    else probe_tcp(address, tcp_port, timeout)
                )
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                cycle_ok = False
                observation.update(result="error", error=str(error))
            else:
                latency_ms = round((perf_counter() - probe_started) * 1000, 3) if success else None
                with open_database(db) as connection:
                    status = save_observation(
                        connection, device_id, success, failure_threshold, recovery_threshold, latency_ms
                    )
                observation.update(result="success" if success else "failure", status=status)
            print(json.dumps(observation, ensure_ascii=False), flush=True)
        if once:
            return cycle_ok
        elapsed = monotonic() - started_at
        sleep(max(0, interval - elapsed))
