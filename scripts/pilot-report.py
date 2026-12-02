#!/usr/bin/env python3
import argparse
import json
from collections import Counter
from datetime import datetime
from statistics import median
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

DASHBOARD = "http://127.0.0.1:5173"


def parse_instant(value: str) -> datetime:
    try:
        instant = datetime.fromisoformat(value)
        if instant.utcoffset() is not None:
            return instant
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Informe data, hora e fuso, por exemplo 2026-12-01T00:38:00-03:00.")


def pages(client, route: str) -> list[dict]:
    rows = []
    cursors = set()
    parameters = {"limit": "100"}
    while True:
        with client.open(f"{DASHBOARD}/api/{route}?{urlencode(parameters)}", timeout=4) as response:
            page = json.load(response)
        rows.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return rows
        if cursor in cursors:
            raise ValueError("A API repetiu um cursor de paginação.")
        cursors.add(cursor)
        parameters["cursor"] = cursor


def summarize(devices: list[dict], incidents: list[dict], since: datetime) -> dict:
    observed_now = datetime.now().astimezone()
    state_counts = Counter(device["status"] for device in devices)
    openings = 0
    carried = 0
    open_now = 0
    durations = []
    for incident in incidents:
        opened = parse_instant(incident["opened_at"])
        closed = parse_instant(incident["closed_at"]) if incident["closed_at"] else None
        if opened > observed_now or (closed is not None and closed < since):
            continue
        if opened >= since:
            openings += 1
            if closed is not None and closed <= observed_now:
                durations.append((closed - opened).total_seconds())
        else:
            carried += 1
        if closed is None or closed > observed_now:
            open_now += 1
    return {
        "inicio": since.isoformat(),
        "apurado_em": observed_now.isoformat(timespec="seconds"),
        "dispositivos": len(devices),
        "estados_atuais": dict(sorted(state_counts.items())),
        "incidentes_iniciados_no_periodo": openings,
        "incidentes_herdados": carried,
        "incidentes_em_aberto": open_now,
        "incidentes_iniciados_e_encerrados_no_periodo": len(durations),
        "duracao_mediana_dos_encerrados_segundos": round(median(durations), 1) if durations else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Resumir o acompanhamento pela GUI local")
    parser.add_argument("--since", required=True, type=parse_instant, help="início do acompanhamento, com fuso")
    args = parser.parse_args()
    if args.since > datetime.now().astimezone():
        parser.error("o início precisa estar no passado")
    client = build_opener(ProxyHandler({}))
    try:
        report = summarize(pages(client, "devices"), pages(client, "incidents"), args.since)
    except (URLError, TimeoutError, ValueError, KeyError, TypeError, argparse.ArgumentTypeError) as error:
        parser.exit(1, f"Não foi possível ler o painel local: {error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
