import csv
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import TextIO

from .queries import devices_page, incidents_page
from .storage import connect_existing

STATUS = {
    "online": "Disponível",
    "unavailable": "Sem resposta",
    "degraded": "Atenção",
    "unknown": "Sem confirmação",
}
LIMITATIONS = (
    "Os horários estão em UTC. O estado reflete a última observação recebida e pode ficar sem confirmação "
    "se o agente perder comunicação. Uma falha de sondagem não identifica a causa nem confirma desligamento. "
    "A duração representa o tempo medido pelo agente, incluindo a execução do ping quando aplicável. "
    "O histórico segue a política de retenção do servidor."
)
COLUMNS = (
    "Tipo", "Dispositivo", "IP", "Estado", "Última observação UTC", "Duração (ms)",
    "Início UTC", "Recuperação UTC", "Evidência",
)


def report_rows(path: Path, agent_id: str, connection: sqlite3.Connection) -> list[tuple]:
    devices = {}
    after = ""
    while page := devices_page(path, agent_id, after, 100, read_connection=connection):
        for device in page:
            devices[device["device_id"]] = device
        after = page[-1]["device_id"]

    rows = []
    for device in devices.values():
        rows.append((
            "Dispositivo", label(device), device["ip_address"], STATUS[device["status"]],
            device["last_observed_at"], device["latency_ms"], None, None,
            "Última sondagem ou transição recebida pelo servidor",
        ))

    before = ["", ""]
    while page := incidents_page(path, agent_id, None, before, 100, read_connection=connection):
        for incident in page:
            device = devices[incident["device_id"]]
            closed = incident["closed_at"]
            rows.append((
                "Incidente", label(device), device["ip_address"], "Recuperado" if closed else "Em aberto",
                None, None, incident["opened_at"], closed, "Transições de estado registradas pelo agente",
            ))
        last = page[-1]
        before = [last["opened_at"], last["incident_id"]]
    return rows


def label(device: dict) -> str:
    return device["name"] or device["ip_address"] or device["device_id"]


def safe_csv_cell(value: object) -> object:
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value


def write_report(path: Path, agent_id: str, format_name: str, output: TextIO) -> None:
    generated = datetime.now(timezone.utc).isoformat()
    with closing(connect_existing(path)) as connection, connection:
        connection.execute("BEGIN")
        if connection.execute("SELECT 1 FROM agents WHERE id = ?", (agent_id,)).fetchone() is None:
            raise ValueError("Agente desconhecido.")
        rows = report_rows(path, agent_id, connection)

    if format_name == "csv":
        writer = csv.writer(output, lineterminator="\r\n")
        writer.writerow((*COLUMNS, "Agente", "Emissão UTC", "Limitações"))
        for row in rows or [("Sem dados", *([None] * (len(COLUMNS) - 1)))]:
            writer.writerow(safe_csv_cell(value) for value in (*row, agent_id, generated, LIMITATIONS))
        return

    output.write(
        '<!doctype html>\n<html lang="pt-BR"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Relatório técnico de rede</title><style>'
        'body{font:16px system-ui,sans-serif;margin:2rem;color:#172143}table{border-collapse:collapse;width:100%}'
        'th,td{padding:.5rem;border:1px solid #dfe5f2;text-align:left}th{background:#eef2fa}'
        '.table{overflow:auto}</style><main><h1>Relatório técnico de rede</h1>'
        f'<p>Agente {escape(agent_id)} · Emitido em <time>{escape(generated)}</time></p>'
        f'<p>{escape(LIMITATIONS)}</p><div class="table"><table><thead><tr>'
    )
    output.write("".join(f"<th scope='col'>{escape(column)}</th>" for column in COLUMNS))
    output.write("</tr></thead><tbody>")
    for row in rows:
        output.write("<tr>")
        output.write("".join(f"<td>{escape(str(value)) if value is not None else '—'}</td>" for value in row))
        output.write("</tr>")
    if not rows:
        output.write(f'<tr><td colspan="{len(COLUMNS)}">Nenhum dispositivo ou incidente registrado.</td></tr>')
    output.write("</tbody></table></div></main></html>\n")
