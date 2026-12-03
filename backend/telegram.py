import hashlib
import http.client
import json
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import sleep
from zoneinfo import ZoneInfo

from .alerts import ALERT_MAX_AGE
from .storage import connect_existing

POLL_SECONDS = 5
SEND_TIMEOUT = 10
CLAIM_TIMEOUT = timedelta(seconds=60)


def valid_bot_token(token: str) -> bool:
    return re.fullmatch(r"[0-9]{1,16}:[A-Za-z0-9_-]{20,100}", token) is not None


@dataclass(frozen=True)
class TelegramDestination:
    token: str = field(repr=False)
    chat_id: int = field(repr=False)

    @classmethod
    def from_environment(cls):
        token = os.environ.get("MONITOR_TELEGRAM_BOT_TOKEN", "")
        chat_id = os.environ.get("MONITOR_TELEGRAM_CHAT_ID", "")
        if not valid_bot_token(token):
            raise ValueError("Configure MONITOR_TELEGRAM_BOT_TOKEN.")
        if not re.fullmatch(r"-?[0-9]{1,16}", chat_id) or not 0 < abs(int(chat_id)) < 2**52:
            raise ValueError("Configure MONITOR_TELEGRAM_CHAT_ID com o ID numérico do chat.")
        return cls(token, int(chat_id))

    @property
    def fingerprint(self) -> str:
        bot_id = self.token.split(":", 1)[0]
        return hashlib.sha256(f"{bot_id}:{self.chat_id}".encode()).hexdigest()


@dataclass(frozen=True)
class DeliveryResult:
    status: str
    message_id: int | None = None
    retry_after: int | None = None
    http_status: int | None = None


def send_message(destination: TelegramDestination, text: str) -> DeliveryResult:
    connection = http.client.HTTPSConnection("api.telegram.org", timeout=SEND_TIMEOUT)
    try:
        try:
            connection.connect()
        except (OSError, http.client.HTTPException):
            return DeliveryResult("retry", retry_after=15)
        body = json.dumps({
            "chat_id": destination.chat_id,
            "text": text,
            "link_preview_options": {"is_disabled": True},
        })
        connection.request(
            "POST", f"/bot{destination.token}/sendMessage", body,
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status not in (200, 429):
            return DeliveryResult("rejected" if 400 <= response.status < 500 else "uncertain", http_status=response.status)
        raw = response.read(32769)
        if len(raw) > 32768:
            return DeliveryResult("uncertain")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return DeliveryResult("uncertain")
        if response.status == 429 and payload.get("ok") is False:
            parameters = payload.get("parameters")
            retry = parameters.get("retry_after") if isinstance(parameters, dict) else None
            if type(retry) is int and 1 <= retry <= 86400:
                return DeliveryResult("retry", retry_after=retry)
            return DeliveryResult("retry", retry_after=60)
        result = payload.get("result")
        if response.status == 200 and payload.get("ok") is True and isinstance(result, dict):
            message_id = result.get("message_id")
            if type(message_id) is int:
                return DeliveryResult("sent", message_id=message_id)
        return DeliveryResult("uncertain")
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return DeliveryResult("uncertain")
    finally:
        connection.close()


def activate(path: Path, agent_id: str, destination: TelegramDestination, now: datetime) -> None:
    with closing(connect_existing(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS telegram_subscriptions (
                agent_id TEXT PRIMARY KEY NOT NULL REFERENCES agents (id),
                destination TEXT NOT NULL,
                enabled_at TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS telegram_deliveries (
                agent_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                status TEXT NOT NULL,
                attempted_at TEXT NOT NULL,
                retry_at TEXT,
                message_id INTEGER,
                PRIMARY KEY (agent_id, event_id),
                FOREIGN KEY (agent_id, event_id) REFERENCES simulated_alerts (agent_id, event_id)
            )
        """)
        if connection.execute(
            "SELECT 1 FROM agents WHERE id = ? AND revoked = 0", (agent_id,)
        ).fetchone() is None:
            raise ValueError("Agente inexistente ou revogado.")
        connection.execute("""
            INSERT INTO telegram_subscriptions VALUES (?, ?, ?) ON CONFLICT DO NOTHING
        """, (agent_id, destination.fingerprint, now.isoformat()))
        binding = connection.execute(
            "SELECT destination FROM telegram_subscriptions WHERE agent_id = ?", (agent_id,)
        ).fetchone()
        if binding[0] != destination.fingerprint:
            raise ValueError("O bot ou chat informado difere do destino já vinculado a este agente.")


def claim(path: Path, agent_id: str, now: datetime) -> dict | None:
    timestamp = now.isoformat()
    with closing(connect_existing(path)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            UPDATE telegram_deliveries SET status = 'uncertain'
            WHERE agent_id = ? AND status = 'sending' AND attempted_at <= ?
        """, (agent_id, (now - CLAIM_TIMEOUT).isoformat()))
        if connection.execute("""
            SELECT 1 FROM telegram_deliveries WHERE agent_id = ? AND status = 'sending'
        """, (agent_id,)).fetchone() is not None:
            return None
        row = connection.execute("""
            SELECT s.event_id, s.kind, s.observed_at,
                   COALESCE(d.name, 'Dispositivo ' || substr(d.device_id, 1, 8)) AS device,
                   t.retry_at
            FROM telegram_subscriptions p
            JOIN agents a ON a.id = p.agent_id AND a.revoked = 0
            JOIN simulated_alerts s ON s.agent_id = p.agent_id AND s.simulated_at >= p.enabled_at
            JOIN agent_devices d ON d.agent_id = s.agent_id AND d.device_id = s.device_id
            LEFT JOIN telegram_deliveries t ON t.agent_id = s.agent_id AND t.event_id = s.event_id
            LEFT JOIN telegram_deliveries outage ON outage.agent_id = s.agent_id
                AND outage.event_id = s.outage_event_id
            LEFT JOIN alert_silences silence ON silence.agent_id = s.agent_id
                AND silence.device_id = s.device_id
            WHERE p.agent_id = ? AND s.observed_at > ?
              AND (silence.device_id IS NULL OR NOT (
                    (s.observed_at >= silence.starts_at AND s.observed_at < silence.ends_at)
                    OR (? >= silence.starts_at AND ? < silence.ends_at)
              ))
              AND (t.status IS NULL OR t.status = 'retry')
              AND (s.kind = 'outage' OR outage.status = 'sent')
            ORDER BY s.simulated_at, s.observed_at, s.event_id LIMIT 1
        """, (agent_id, (now - ALERT_MAX_AGE).isoformat(), timestamp, timestamp)).fetchone()
        if row is None or (row["retry_at"] is not None and row["retry_at"] > timestamp):
            return None
        connection.execute("""
            INSERT INTO telegram_deliveries (agent_id, event_id, status, attempted_at)
            VALUES (?, ?, 'sending', ?)
            ON CONFLICT (agent_id, event_id) DO UPDATE SET status = 'sending',
                attempted_at = excluded.attempted_at, retry_at = NULL
        """, (agent_id, row["event_id"], timestamp))
        return dict(row)


def finish(path: Path, agent_id: str, alert_id: str, result: DeliveryResult, now: datetime) -> None:
    retry_at = (now + timedelta(seconds=result.retry_after)).isoformat() if result.retry_after else None
    with closing(connect_existing(path)) as connection, connection:
        connection.execute("""
            UPDATE telegram_deliveries SET status = ?, retry_at = ?, message_id = ?
            WHERE agent_id = ? AND event_id = ? AND status = 'sending'
        """, (result.status, retry_at, result.message_id, agent_id, alert_id))


def delivery_status(path: Path, agent_id: str) -> list[dict]:
    with closing(connect_existing(path)) as connection:
        connection.row_factory = sqlite3.Row
        if connection.execute("""
            SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'telegram_deliveries'
        """).fetchone() is None:
            return []
        rows = connection.execute("""
            SELECT event_id, status, attempted_at, retry_at, message_id
            FROM telegram_deliveries WHERE agent_id = ?
            ORDER BY attempted_at DESC, event_id DESC LIMIT 25
        """, (agent_id,)).fetchall()
        return [dict(row) for row in rows]


def brasilia_time(observed: datetime) -> str:
    local_time = observed.astimezone(ZoneInfo("America/Sao_Paulo"))
    offset = local_time.strftime("%z")
    return f"{local_time:%d/%m/%Y às %H:%M:%S} (Brasília, UTC{offset[:3]}:{offset[3:]})"


def formatted_message(alert: dict) -> str:
    observed = datetime.fromisoformat(alert["observed_at"])
    if alert["kind"] == "internet_quality":
        lines = ["⚠️ Qualidade da internet degradada", f"Observação: {brasilia_time(observed)}"]
        for target in alert["internet_quality"]:
            name = " ".join(target["name"].split())
            lines.append(
                f"{name} ({target['ip']}) · Latência média {target['average_ms']:g} ms · "
                f"Perda {target['loss_percent']:g}% ({target['received']}/{target['sent']} respostas)"
            )
        lines.append("Confira se os serviços apresentaram lentidão no mesmo horário.")
        return "\n".join(lines)
    if alert["kind"] == "internet_recovered":
        started = datetime.fromisoformat(alert["internet_started_at"])
        minutes, seconds = divmod(int((observed - started).total_seconds()), 60)
        hours, minutes = divmod(minutes, 60)
        return "\n".join((
            "✅ Conexão com a internet restabelecida",
            f"Início da falha observada: {brasilia_time(started)}",
            f"Retorno observado: {brasilia_time(observed)}",
            f"Tempo sem acesso observado: {hours:02d}h {minutes:02d}min {seconds:02d}s",
            f"Gateway local: {alert.get('ip') or 'Não identificado'}",
            "Durante a falha, o agente alcançou o gateway local, mas Google e Cloudflare ficaram sem resposta.",
        ))
    title = {
        "outage": "❌ Equipamento sem resposta",
        "recovery": "✅ Equipamento respondeu novamente",
        "discovery": "🆕 Novo dispositivo na rede",
        "device_loss": "⚠️ Perda persistente de pacotes no equipamento",
    }[alert["kind"]]
    device = " ".join(alert["device"].split())[:128]
    lines = [
        title,
        f"Equipamento: {device}",
        f"IP: {alert.get('ip') or 'Não identificado'}",
        f"MAC: {alert.get('mac') or 'Não identificado'}",
        f"Observação: {brasilia_time(observed)}",
    ]
    if alert["kind"] == "device_loss":
        replies = alert["device_icmp_replies"]
        lines.append(f"Perda na última amostra: {(5 - replies) * 20}% ({replies}/5 respostas ICMP)")
        lines.append("Houve perda em duas leituras. Verifique a conexão do equipamento.")
    return "\n".join(lines)


def run_telegram(path: Path, agent_id: str, destination: TelegramDestination, once: bool) -> bool:
    activate(path, agent_id, destination, datetime.now(timezone.utc))
    while True:
        alert = claim(path, agent_id, datetime.now(timezone.utc))
        if alert is None:
            if once:
                print(json.dumps({"status": "no_delivery"}))
                return True
            sleep(POLL_SECONDS)
            continue
        result = send_message(destination, formatted_message(alert))
        finish(path, agent_id, alert["event_id"], result, datetime.now(timezone.utc))
        print(json.dumps({"event_id": alert["event_id"], "status": result.status}), flush=True)
        if once or result.status == "rejected":
            return result.status == "sent"
        sleep(1)
