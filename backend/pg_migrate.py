import argparse
import json
import os
import secrets
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path
from uuid import UUID

import psycopg

from .api import DeviceEvent, DeviceSnapshot, RequestError
from .pg_ingestion import store_event, store_snapshot


@dataclass(frozen=True)
class Scope:
    tenant_id: UUID
    site_id: UUID


@dataclass(frozen=True)
class LegacyDevice:
    id: UUID
    agent_id: UUID
    name: str | None
    address: str | None


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("O mapa contém uma chave repetida.")
        result[key] = value
    return result


def read_mapping(path: Path) -> dict[UUID, Scope]:
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(data, dict):
        raise ValueError("O mapa deve ser um objeto JSON indexado pelo UUID do agente.")
    mapping = {}
    for agent, scope in data.items():
        if not isinstance(scope, dict) or set(scope) != {"tenant_id", "site_id"}:
            raise ValueError(f"Informe tenant_id e site_id para o agente {agent}.")
        agent_id = uuid_value(agent)
        if agent_id in mapping:
            raise ValueError("O mapa contém um UUID de agente repetido.")
        mapping[agent_id] = Scope(uuid_value(scope["tenant_id"]), uuid_value(scope["site_id"]))
    return mapping


def uuid_value(value: object) -> UUID:
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    raise ValueError("A origem ou o mapa contém um UUID inválido.")


def read_source(connection: sqlite3.Connection) -> tuple[dict[UUID, bool], list[LegacyDevice]]:
    agents = {}
    for agent, revoked in connection.execute("SELECT id, revoked FROM agents ORDER BY id"):
        agent_id = uuid_value(agent)
        if agent_id in agents or revoked not in (0, 1):
            raise ValueError("A origem contém agente duplicado ou indicação de revogação inválida.")
        agents[agent_id] = bool(revoked)

    columns = {row[1] for row in connection.execute("PRAGMA table_info(agent_devices)")}
    name = "name" if "name" in columns else "NULL"
    address = "ip_address" if "ip_address" in columns else "NULL"
    devices = []
    ids = set()
    rows = connection.execute(f"""
        SELECT device_id, agent_id, {name}, {address} FROM agent_devices ORDER BY device_id
    """)
    for device, agent, display_name, host in rows:
        device_id, agent_id = uuid_value(device), uuid_value(agent)
        if device_id in ids or agent_id not in agents:
            raise ValueError("A origem contém dispositivo duplicado ou agente sem referência.")
        if display_name is not None and (not isinstance(display_name, str) or "\x00" in display_name):
            raise ValueError("A origem contém um nome de dispositivo inválido.")
        if host is not None:
            if not isinstance(host, str):
                raise ValueError("A origem contém um endereço de dispositivo inválido.")
            ip = ip_address(host)
            if getattr(ip, "scope_id", None) is not None:
                raise ValueError("A origem contém um IPv6 com zona de interface.")
            host = str(ip)
        ids.add(device_id)
        devices.append(LegacyDevice(device_id, agent_id, display_name, host))
    return agents, devices


def migrate_snapshot(
    connection: psycopg.Connection,
    source: sqlite3.Connection,
    mapping: dict[UUID, Scope],
    *,
    apply: bool,
    history: bool,
) -> dict:
    agents, devices = read_source(source)
    if set(mapping) != set(agents):
        raise ValueError("O mapa deve cobrir exatamente os agentes do SQLite.")
    devices_by_scope = Counter(mapping[device.agent_id] for device in devices)
    agents_by_scope = Counter(mapping.values())
    added_agents = 0
    added_devices = 0

    with connection.transaction(force_rollback=not apply):
        connection.execute("SET LOCAL lock_timeout = '3s'")
        connection.execute("LOCK TABLE monitor.agents, monitor.devices IN SHARE ROW EXCLUSIVE MODE")
        for scope in agents_by_scope:
            if connection.execute("""
                SELECT 1 FROM monitor.sites WHERE tenant_id = %s AND id = %s
            """, (scope.tenant_id, scope.site_id)).fetchone() is None:
                raise ValueError(f"O site {scope.site_id} não pertence à empresa {scope.tenant_id}.")

        for agent_id, revoked in agents.items():
            scope = mapping[agent_id]
            rows = connection.execute("""
                SELECT tenant_id, site_id, revoked_at IS NOT NULL FROM monitor.agents WHERE id = %s
            """, (agent_id,)).fetchall()
            if rows:
                if len(rows) != 1 or rows[0][:2] != (scope.tenant_id, scope.site_id) or (revoked and not rows[0][2]):
                    raise ValueError(f"Conflito no vínculo ou revogação do agente {agent_id}.")
                continue
            connection.execute("""
                INSERT INTO monitor.agents (tenant_id, site_id, id, token_digest, revoked_at)
                VALUES (%s, %s, %s, %s, CASE WHEN %s THEN statement_timestamp() END)
            """, (scope.tenant_id, scope.site_id, agent_id, secrets.token_hex(32), revoked))
            added_agents += 1

        for device in devices:
            scope = mapping[device.agent_id]
            expected = (scope.tenant_id, scope.site_id, device.agent_id, device.name, device.address)
            rows = connection.execute("""
                SELECT tenant_id, site_id, agent_id, name, host(ip_address)
                FROM monitor.devices WHERE id = %s
            """, (device.id,)).fetchall()
            if rows:
                normalized = [
                    (*row[:4], str(ip_address(row[4])) if row[4] is not None else None)
                    for row in rows
                ]
                if normalized != [expected]:
                    raise ValueError(f"Conflito no vínculo ou metadados do dispositivo {device.id}.")
                continue
            connection.execute("""
                INSERT INTO monitor.devices (tenant_id, site_id, agent_id, name, ip_address, id)
                VALUES (%s, %s, %s, %s, %s::inet, %s)
            """, (*expected, device.id))
            added_devices += 1

        historical = migrate_history(connection, source, mapping, devices) if history else {}
        found_agents = connection.execute(
            "SELECT count(*) FROM monitor.agents WHERE id = ANY(%s::uuid[])", (list(agents),)
        ).fetchone()[0]
        found_devices = connection.execute(
            "SELECT count(*) FROM monitor.devices WHERE id = ANY(%s::uuid[])", ([device.id for device in devices],)
        ).fetchone()[0]
        if (found_agents, found_devices) != (len(agents), len(devices)):
            raise ValueError("A conciliação do destino não corresponde à origem.")

    return {
        "mode": "apply" if apply else "dry_run",
        **historical,
        "agents": found_agents,
        "devices": found_devices,
        "new_agents": added_agents,
        "new_devices": added_devices,
        "scopes": [
            {
                "tenant_id": str(scope.tenant_id), "site_id": str(scope.site_id),
                "agents": count, "devices": devices_by_scope[scope],
            }
            for scope, count in sorted(agents_by_scope.items(), key=lambda item: (item[0].tenant_id, item[0].site_id))
        ],
    }


def migrate_history(connection, source, mapping, devices) -> dict:
    connection.execute("""
        LOCK TABLE monitor.device_events, monitor.device_snapshots, monitor.expired_event_receipts
        IN SHARE ROW EXCLUSIVE MODE
    """)
    scoped_devices = {device.id: device.agent_id for device in devices}
    counts = {"events": 0, "snapshots": 0, "expired_receipts": 0}

    def device_key(agent, device):
        if scoped_devices.get(device) != agent:
            raise ValueError(f"Dispositivo {device} fora do escopo do histórico.")
        scope = mapping[agent]
        return scope.tenant_id, scope.site_id, agent, device

    for agent, event_id, fingerprint in source.execute(
        "SELECT agent_id, event_id, fingerprint FROM expired_event_receipts"
    ):
        agent, event_id = uuid_value(agent), uuid_value(event_id)
        if agent not in mapping or not isinstance(fingerprint, bytes) or len(fingerprint) != 32:
            raise ValueError("Confirmação de expiração inválida na origem.")
        key = (mapping[agent].tenant_id, agent, event_id)
        if connection.execute("""
            SELECT 1 FROM monitor.device_events WHERE tenant_id = %s AND agent_id = %s AND event_id = %s
        """, key).fetchone():
            raise ValueError(f"Evento expirado {event_id} ainda está ativo no destino.")
        connection.execute("""
            INSERT INTO monitor.expired_event_receipts VALUES (%s, %s, %s, %s)
            ON CONFLICT DO NOTHING
        """, (*key, fingerprint))
        if connection.execute("""
            SELECT fingerprint FROM monitor.expired_event_receipts
            WHERE tenant_id = %s AND agent_id = %s AND event_id = %s
        """, key).fetchone() != (fingerprint,):
            raise ValueError(f"Confirmação divergente para o evento {event_id}.")
        counts["expired_receipts"] += 1

    for agent, event_id, device, observed_at, kind, status in source.execute(
        "SELECT agent_id, event_id, device_id, observed_at, type, status FROM events"
    ):
        item = DeviceEvent(
            event_id=event_id, device_id=device, observed_at=observed_at, type=kind, status=status
        )
        if store_event(connection, device_key(uuid_value(agent), item.device_id), item):
            raise ValueError(f"Evento {item.event_id} foi expirado no destino.")
        counts["events"] += 1

    for agent, device, observed_at, status, latency in source.execute(
        "SELECT agent_id, device_id, observed_at, status, latency_ms FROM device_snapshots"
    ):
        item = DeviceSnapshot(
            device_id=device, observed_at=observed_at, status=status, latency_ms=latency
        )
        key = device_key(uuid_value(agent), item.device_id)
        previous = connection.execute("""
            SELECT observed_at, status, latency_ms FROM monitor.device_snapshots
            WHERE tenant_id = %s AND device_id = %s
        """, (key[0], item.device_id)).fetchone()
        fields = (item.observed_at, item.status, item.latency_ms)
        if previous is not None and previous[0] == item.observed_at and previous != fields:
            raise ValueError(f"Snapshot divergente para o dispositivo {item.device_id}.")
        store_snapshot(connection, key, item)
        counts["snapshots"] += 1
    return counts


def migrate(connection, source: Path, mapping: dict[UUID, Scope], *, apply=False, history=False) -> dict:
    with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as snapshot:
        snapshot.execute("BEGIN")
        try:
            return migrate_snapshot(connection, snapshot, mapping, apply=apply, history=history)
        except RequestError as error:
            raise ValueError(str(error)) from error


def main() -> None:
    parser = argparse.ArgumentParser(description="Importar vínculos do SQLite central para PostgreSQL")
    parser.add_argument("--sqlite", type=Path, required=True, help="cópia do banco SQLite central")
    parser.add_argument("--mapping", type=Path, required=True, help="mapa JSON de agente para empresa e site")
    parser.add_argument("--apply", action="store_true", help="confirmar a gravação no destino")
    parser.add_argument("--history", action="store_true", help="incluir eventos, snapshots e confirmações")
    args = parser.parse_args()
    dsn = os.environ.get("MONITOR_PG_ADMIN_DSN")
    if not dsn:
        parser.error("configure MONITOR_PG_ADMIN_DSN no terminal administrativo")
    try:
        mapping = read_mapping(args.mapping)
        with psycopg.connect(dsn, connect_timeout=3) as connection:
            result = migrate(connection, args.sqlite, mapping, apply=args.apply, history=args.history)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except ValueError as error:
        parser.exit(1, f"Migração recusada: {error}\n")
    except (OSError, sqlite3.Error, psycopg.Error):
        parser.exit(1, "Não foi possível concluir a migração. Confira os arquivos e a conexão.\n")


if __name__ == "__main__":
    main()
