import json
from datetime import timezone
import os
import re
import subprocess
from threading import BoundedSemaphore, Lock
from time import monotonic
from ipaddress import IPv4Address, IPv4Network, IPv6Address
from typing import Annotated, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator

from agent.diagnostic_report import Scope, diagnose_network
from agent.internet_health import internet_health
from agent.pilot_controls import device_controls
from agent.port_report import port_report
from agent.url_check import check_url

from .asn_database import database_path, enrich_asn
from .api import (
    EventBatch, EventReceipt, Heartbeat, HeartbeatReceipt, RequestError,
    SnapshotBatch, SnapshotReceipt, error, invalid_credentials, read_json,
)
from .external_ports import available_wans, configured_wans, verifier_ready, verifier_url, verify_ports
from .internet_targets import TargetList, load_targets
from .pilot_profile import PilotProfile, account_profile
from .pg_ingestion import ingest_batch
from .pg_inventory import IdentityBatch, ingest_identity
from .pg_views import devices, incidents, position
from .queries import Reader
from .storage import token_digest

SESSION_TOKEN = re.compile(r"Bearer ([0-9a-f-]{36})\.([A-Za-z0-9_-]{43})", re.ASCII | re.IGNORECASE)
AGENT_TOKEN = re.compile(r"Bearer (agent\.([0-9a-f-]{36})\.[A-Za-z0-9_-]{43})", re.ASCII | re.IGNORECASE)
WRITERS = {"owner", "technician"}


class DeviceName(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]

    @field_validator("name")
    @classmethod
    def require_database_text(cls, value: str) -> str:
        value.encode("utf-8")
        if "\x00" in value:
            raise ValueError("Nome inválido.")
        return value


class DeviceInput(DeviceName):
    ip_address: IPv4Address | IPv6Address

    @field_validator("ip_address")
    @classmethod
    def require_address_without_zone(cls, value: IPv4Address | IPv6Address):
        if isinstance(value, IPv6Address) and value.scope_id is not None:
            raise ValueError("Informe o IPv6 sem zona de interface.")
        return value



def configured_connections() -> dict[UUID, str]:
    try:
        entries = json.loads(os.environ.get("MONITOR_PG_TENANT_CONNECTIONS", "{}"))
        if not isinstance(entries, dict):
            raise ValueError
        if any(not isinstance(value, str) or not value.strip() for value in entries.values()):
            raise ValueError
        return {UUID(key): value for key, value in entries.items()}
    except (TypeError, ValueError) as error:
        raise ValueError("Configure MONITOR_PG_TENANT_CONNECTIONS como um objeto JSON.") from error


def unauthorized() -> HTTPException:
    return HTTPException(401, "Sessão inválida ou expirada.", headers={"WWW-Authenticate": "Bearer"})


def tenant_candidate(authorization: list[str] | None) -> tuple[UUID, str]:
    match = SESSION_TOKEN.fullmatch(authorization[0]) if authorization and len(authorization) == 1 else None
    if match is None:
        raise unauthorized()
    try:
        tenant = UUID(match[1])
    except ValueError as error:
        raise unauthorized() from error
    return tenant, token_digest(match[1] + "." + match[2])


class DiagnosticTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: UUID | None = None


class UrlDiagnosticTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class MonitoringControl(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["active", "paused", "archived"]


class ExternalPortTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ip_address: IPv4Address
    port: Annotated[int, Field(strict=True, ge=1, le=65535)] | None = None


class PortDiagnosticTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_ids: list[UUID] = Field(min_length=1, max_length=4)
    protocol: Literal["tcp", "udp"] = "tcp"
    port: Annotated[int, Field(strict=True, ge=1, le=65535)] | None = None


def configured_diagnostics() -> tuple[UUID, Scope] | None:
    site = os.environ.get("MONITOR_DIAGNOSTICS_SITE")
    subnet = os.environ.get("MONITOR_DIAGNOSTICS_SUBNET")
    interface = os.environ.get("MONITOR_DIAGNOSTICS_INTERFACE")
    if not any((site, subnet, interface)):
        return None
    if not all((site, subnet, interface)) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,15}", interface):
        raise ValueError("Configure site, sub-rede e interface para o diagnóstico local.")
    network = IPv4Network(subnet)
    if network.prefixlen < 24:
        raise ValueError("O diagnóstico local exige uma sub-rede de até 256 endereços.")
    return UUID(site), Scope(network, interface)


def create_app(
    connections: dict[UUID, str] | None = None,
    *, diagnostics: tuple[UUID, Scope] | None = None,
) -> FastAPI:
    routes = configured_connections() if connections is None else dict(connections)
    diagnostics = diagnostics if diagnostics is not None else configured_diagnostics()
    profile_path = os.environ.get("MONITOR_PILOT_PROFILE_DB")
    controls_path = os.environ.get("MONITOR_PILOT_CONTROLS_DB")
    external_wans = configured_wans(os.getenv("MONITOR_EXTERNAL_PORT_WANS", "{}"))
    external_url = verifier_url(os.getenv("MONITOR_EXTERNAL_PORT_URL"))
    external_token = os.getenv("MONITOR_EXTERNAL_PORT_TOKEN")
    external_slot = BoundedSemaphore(1)
    diagnostic_slot = BoundedSemaphore(1)
    internet_lock = Lock()
    internet_cache = None
    internet_expires = 0.0
    wan_names = tuple(dict.fromkeys(name.strip() for name in
                                   os.environ.get("MONITOR_INTERNET_WANS", "").split(",") if name.strip()))
    echo_url = os.environ.get("MONITOR_INTERNET_IPV4_URL") or None
    if echo_url and not echo_url.startswith("https://"):
        raise ValueError("MONITOR_INTERNET_IPV4_URL requer HTTPS.")
    app = FastAPI(title="Monitor de rede — API PostgreSQL experimental")

    @app.exception_handler(psycopg.Error)
    async def persistence_error(_request, _error):
        return JSONResponse({"detail": "Persistência indisponível."}, status_code=503)

    @app.exception_handler(RequestError)
    async def request_error(_request, exc: RequestError):
        return error(exc.status, exc.code, str(exc))

    def receive_heartbeat(dsn, tenant, digest, version):
        with psycopg.connect(dsn, connect_timeout=3) as connection:
            received_at, = connection.execute(
                "SELECT monitor.receive_agent_heartbeat(%s, %s, %s)", (tenant, digest, version)
            ).fetchone()
        return received_at

    def agent_connection(request: Request):
        headers = request.headers.getlist("authorization")
        match = AGENT_TOKEN.fullmatch(headers[0]) if len(headers) == 1 else None
        if match is None:
            raise invalid_credentials()
        try:
            tenant = UUID(match[2])
        except ValueError as exc:
            raise invalid_credentials() from exc
        dsn = routes.get(tenant)
        if dsn is None:
            raise invalid_credentials()
        return dsn, tenant, token_digest(match[1])

    def enforce_agent_limit(dsn, tenant, digest):
        with psycopg.connect(dsn, connect_timeout=3) as connection:
            delay, = connection.execute(
                "SELECT monitor.consume_agent_request(%s, %s)", (tenant, digest)
            ).fetchone()
        if delay is None:
            raise invalid_credentials()
        if delay:
            raise HTTPException(429, "Limite de requisições do agente.", headers={"Retry-After": str(delay)})

    @app.post("/v1/agents/heartbeat", response_model=HeartbeatReceipt)
    async def heartbeat(request: Request):
        dsn, tenant, digest = agent_connection(request)
        await run_in_threadpool(enforce_agent_limit, dsn, tenant, digest)
        payload = await read_json(request, 4096)
        try:
            data = Heartbeat.model_validate(payload)
            data.agent_version.encode("utf-8")
            if "\x00" in data.agent_version:
                raise ValueError("Versão inválida.")
        except (ValidationError, ValueError) as exc:
            raise RequestError(422, "validation_error", "Dados inválidos") from exc
        received_at = await run_in_threadpool(
            receive_heartbeat, dsn, tenant, digest, data.agent_version
        )
        if received_at is None:
            raise invalid_credentials()
        return HeartbeatReceipt(received_at=received_at.astimezone(timezone.utc))

    async def ingest(request: Request, model: type[EventBatch] | type[SnapshotBatch]):
        routing = agent_connection(request)
        await run_in_threadpool(enforce_agent_limit, *routing)
        payload = await read_json(request, 64 * 1024)
        try:
            batch = model.model_validate(payload)
        except ValidationError as exc:
            raise RequestError(422, "validation_error", "Dados inválidos") from exc
        return await run_in_threadpool(ingest_batch, *routing, batch)

    @app.post("/v1/agents/events", response_model=EventReceipt)
    async def events(request: Request):
        acknowledged, expired = await ingest(request, EventBatch)
        return EventReceipt(acknowledged_ids=acknowledged, expired_ids=expired)

    @app.post("/v1/agents/snapshots", response_model=SnapshotReceipt)
    async def snapshots(request: Request):
        acknowledged, _ = await ingest(request, SnapshotBatch)
        return SnapshotReceipt(acknowledged_device_ids=acknowledged)

    @app.post("/v1/agents/inventory", response_model=SnapshotReceipt)
    async def inventory(request: Request):
        routing = agent_connection(request)
        await run_in_threadpool(enforce_agent_limit, *routing)
        try:
            payload = IdentityBatch.model_validate(await read_json(request, 64 * 1024))
        except ValidationError as exc:
            raise RequestError(422, "validation_error", "Dados inválidos") from exc
        ids = await run_in_threadpool(ingest_identity, *routing, payload)
        return SnapshotReceipt(acknowledged_device_ids=ids)

    def connect(authorization: list[str] | None):
        candidate, digest = tenant_candidate(authorization)
        dsn = routes.get(candidate)
        if dsn is None:
            raise unauthorized()
        connection = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=3)
        return connection, candidate, digest

    def authenticate(connection, candidate, digest):
        member = connection.execute(
            "SELECT * FROM monitor.authenticate_http_session(%s)", (digest,)
        ).fetchone()
        if member is None or member["tenant_id"] != candidate:
            raise unauthorized()
        return member

    def require_site(connection, tenant, site):
        row = connection.execute(
            "SELECT id FROM monitor.sites WHERE tenant_id = %s AND id = %s", (tenant, site)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Site inexistente ou fora do seu escopo.")

    def account_identity(site_id, authorization):
        if not profile_path:
            raise HTTPException(404, "Perfil indisponível neste ambiente.")
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            require_site(connection, member["tenant_id"], site_id)
            return member["tenant_id"], member["user_id"]

    @app.get("/v1/sites/{site_id}/profile")
    def read_profile(site_id: UUID, authorization: Annotated[list[str] | None, Header()] = None):
        tenant, user = account_identity(site_id, authorization)
        return JSONResponse(account_profile(profile_path, tenant, user).model_dump(), headers={"Cache-Control": "no-store"})

    @app.put("/v1/sites/{site_id}/profile")
    async def save_profile(
        site_id: UUID, request: Request,
        authorization: Annotated[list[str] | None, Header()] = None,
        x_monitor_profile: Annotated[str | None, Header()] = None,
    ):
        if x_monitor_profile != "1":
            raise HTTPException(403, "Ação de perfil inválida.")
        tenant, user = await run_in_threadpool(account_identity, site_id, authorization)
        try:
            profile = PilotProfile.model_validate(await read_json(request, 1050 * 1024))
        except ValidationError as exc:
            raise HTTPException(422, "As preferências ou imagens são inválidas.") from exc
        return await run_in_threadpool(account_profile, profile_path, tenant, user, profile)

    @app.post("/v1/sites/{site_id}/diagnostics")
    def run_diagnostic(
        site_id: UUID, request: DiagnosticTarget,
        authorization: Annotated[list[str] | None, Header()] = None,
        x_monitor_diagnostic: Annotated[str | None, Header()] = None,
    ):
        if x_monitor_diagnostic != "1":
            raise HTTPException(403, "Ação de diagnóstico inválida.")
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            if not diagnostics or site_id != diagnostics[0]:
                raise HTTPException(404, "Diagnóstico local indisponível neste site.")
            rows = connection.execute("""
                SELECT id AS device_id, COALESCE(name, host(ip_address), id::text) AS name,
                    host(ip_address) AS ip_address, to_jsonb(d)->>'inventory_mac' AS mac
                FROM monitor.devices d
                WHERE tenant_id=%s AND site_id=%s AND (%s::uuid IS NULL OR id=%s)
                  AND (to_jsonb(d)->>'inventory_state' IS NULL OR to_jsonb(d)->>'inventory_state'='confirmed')
                ORDER BY id LIMIT 200
            """, (tenant, site_id, request.device_id, request.device_id)).fetchall()
        if request.device_id is not None and not rows:
            raise HTTPException(404, "O dispositivo não está no site ou a identidade precisa de confirmação.")
        if not diagnostic_slot.acquire(blocking=False):
            raise HTTPException(409, "Já há um diagnóstico local em execução.")
        try:
            selected = rows[0] if request.device_id is not None else None
            return diagnose_network(diagnostics[1], rows, selected=selected)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise HTTPException(503, "A interface ou sub-rede do diagnóstico não está disponível.")
        finally:
            diagnostic_slot.release()

    internet_extra = ()

    def observed_internet(*, force=False, extra=()):
        nonlocal internet_cache, internet_expires, internet_extra
        with internet_lock:
            if force or internet_cache is None or extra != internet_extra or monotonic() >= internet_expires:
                internet_cache = enrich_asn(internet_health(wan_names, echo_url, extra), database_path())
                internet_extra = extra
                internet_expires = monotonic() + 60
            return internet_cache

    def external_port_access(site_id, authorization):
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            require_site(connection, member["tenant_id"], site_id)
            if not diagnostics or site_id != diagnostics[0]:
                raise HTTPException(404, "Verificação externa indisponível neste site.")

    @app.get("/v1/sites/{site_id}/diagnostics/external-ports")
    def external_port_options(site_id: UUID, authorization: Annotated[list[str] | None, Header()] = None):
        external_port_access(site_id, authorization)
        return {"wans": available_wans(external_wans, observed_internet()),
                "verifier_ready": verifier_ready(external_url, external_token)}

    @app.post("/v1/sites/{site_id}/diagnostics/external-ports")
    def external_port_check(
        site_id: UUID, payload: ExternalPortTarget,
        authorization: Annotated[list[str] | None, Header()] = None,
        x_monitor_diagnostic: Annotated[str | None, Header()] = None,
    ):
        if x_monitor_diagnostic != "1":
            raise HTTPException(403, "Ação de diagnóstico inválida.")
        external_port_access(site_id, authorization)
        address = str(payload.ip_address)
        if not verifier_ready(external_url, external_token):
            raise HTTPException(503, "Verificador externo ainda não configurado.")
        if not external_slot.acquire(blocking=False):
            raise HTTPException(409, "Já há uma verificação externa em andamento.")
        try:
            current = available_wans(external_wans, observed_internet(force=True))
            if not any(wan["ip_address"] == address for wan in current):
                raise HTTPException(409, "O IPv4 de saída mudou ou está indisponível. Confira a nova seleção e tente novamente.")
            return verify_ports(external_url, external_token, address, payload.port)
        except (OSError, ValueError) as exc:
            raise HTTPException(502, "O verificador externo não retornou um resultado válido.") from exc
        finally:
            external_slot.release()

    @app.get("/v1/sites/{site_id}/diagnostics/ports")
    def port_targets(
        site_id: UUID,
        authorization: Annotated[list[str] | None, Header()] = None,
    ):
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            if not diagnostics or site_id != diagnostics[0]:
                raise HTTPException(404, "Teste de portas indisponível neste site.")
            scope = diagnostics[1]
            rows = connection.execute("""
                SELECT id AS device_id, COALESCE(name, host(ip_address), id::text) AS name,
                    host(ip_address) AS ip_address
                FROM monitor.devices d
                WHERE tenant_id=%s AND site_id=%s AND ip_address <<= %s::inet
                  AND (to_jsonb(d)->>'inventory_state' IS NULL OR to_jsonb(d)->>'inventory_state'='confirmed')
                ORDER BY ip_address, id
            """, (tenant, site_id, str(scope.subnet))).fetchall()
        return [row for row in rows if scope.includes(row["ip_address"])]

    @app.post("/v1/sites/{site_id}/diagnostics/ports")
    def run_ports(
        site_id: UUID, request: PortDiagnosticTarget,
        authorization: Annotated[list[str] | None, Header()] = None,
        x_monitor_diagnostic: Annotated[str | None, Header()] = None,
    ):
        if x_monitor_diagnostic != "1":
            raise HTTPException(403, "Ação de diagnóstico inválida.")
        selected = set(request.device_ids)
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            if not diagnostics or site_id != diagnostics[0]:
                raise HTTPException(404, "Teste de portas indisponível neste site.")
            devices = connection.execute("""
                SELECT id AS device_id, COALESCE(name, host(ip_address), id::text) AS name,
                    host(ip_address) AS ip_address
                FROM monitor.devices d
                WHERE tenant_id=%s AND site_id=%s AND id=ANY(%s)
                  AND (to_jsonb(d)->>'inventory_state' IS NULL OR to_jsonb(d)->>'inventory_state'='confirmed')
                ORDER BY name, id
            """, (tenant, site_id, list(selected))).fetchall()
        if len(devices) != len(selected):
            raise HTTPException(404, "Um dos equipamentos não está disponível no inventário deste site.")
        if not diagnostic_slot.acquire(blocking=False):
            raise HTTPException(409, "Já há um diagnóstico local em execução.")
        try:
            return port_report(diagnostics[1], devices, port=request.port, protocol=request.protocol)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(503, "A rota local está indisponível para o teste de portas.") from exc
        finally:
            diagnostic_slot.release()

    @app.put("/v1/sites/{site_id}/diagnostics/internet")
    async def save_internet_targets(
        site_id: UUID, request: Request,
        authorization: Annotated[list[str] | None, Header()] = None,
        x_monitor_diagnostic: Annotated[str | None, Header()] = None,
    ):
        if x_monitor_diagnostic != "1":
            raise HTTPException(403, "Ação de diagnóstico inválida.")
        try:
            payload = TargetList.model_validate(await read_json(request, 8192))
        except ValidationError:
            raise HTTPException(422, "Informe até dois nomes com uma URL HTTP/HTTPS ou IPv4 público válido.")
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            if not diagnostics or site_id != diagnostics[0]:
                raise HTTPException(404, "Medição de internet indisponível neste site.")
            if member["member_role"] not in WRITERS:
                raise HTTPException(403, "Seu papel não permite alterar os serviços monitorados.")
            connection.execute("""
                INSERT INTO monitor.internet_targets (tenant_id, site_id, targets) VALUES (%s,%s,%s)
                ON CONFLICT (tenant_id, site_id) DO UPDATE SET targets=excluded.targets
            """, (tenant, site_id, Jsonb(payload.model_dump()["targets"])))
        return payload

    @app.get("/v1/sites/{site_id}/diagnostics/internet")
    def internet_overview(
        site_id: UUID,
        authorization: Annotated[list[str] | None, Header()] = None,
        x_monitor_diagnostic: Annotated[str | None, Header()] = None,
    ):
        if x_monitor_diagnostic != "1":
            raise HTTPException(403, "Ação de diagnóstico inválida.")
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            require_site(connection, member["tenant_id"], site_id)
            if not diagnostics or site_id != diagnostics[0]:
                raise HTTPException(404, "Medição de internet indisponível neste site.")
            extras = load_targets(connection, member["tenant_id"], site_id)
        extra = tuple((item["name"], item["destination"]) for item in extras)
        return {**observed_internet(extra=extra), "extra_targets": extras,
                "can_edit_targets": member["member_role"] in WRITERS}

    @app.post("/v1/sites/{site_id}/diagnostics/url")
    def run_url_diagnostic(
        site_id: UUID, request: UrlDiagnosticTarget,
        authorization: Annotated[list[str] | None, Header()] = None,
        x_monitor_diagnostic: Annotated[str | None, Header()] = None,
    ):
        if x_monitor_diagnostic != "1":
            raise HTTPException(403, "Ação de diagnóstico inválida.")
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            require_site(connection, member["tenant_id"], site_id)
            if not diagnostics or site_id != diagnostics[0]:
                raise HTTPException(404, "Validador de URL indisponível neste site.")
        if not diagnostic_slot.acquire(blocking=False):
            raise HTTPException(409, "Já há um diagnóstico local em execução.")
        try:
            return check_url(request.url, include_network=True)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        finally:
            diagnostic_slot.release()

    @app.patch("/v1/sites/{site_id}/devices/{device_id}/monitoring")
    def change_monitoring(
        site_id: UUID, device_id: UUID, payload: MonitoringControl,
        authorization: Annotated[list[str] | None, Header()] = None,
        x_monitor_diagnostic: Annotated[str | None, Header()] = None,
    ):
        if x_monitor_diagnostic != "1":
            raise HTTPException(403, "Ação de monitoramento inválida.")
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            if member["member_role"] not in WRITERS:
                raise HTTPException(403, "A sessão atual permite apenas consulta.")
            if not controls_path or not diagnostics or site_id != diagnostics[0]:
                raise HTTPException(404, "Controle de monitoramento indisponível neste site.")
            rows = devices(connection, tenant, site_id, None, 1, device_id=device_id)
            if not rows:
                raise HTTPException(404, "Equipamento inexistente neste site.")
            if payload.action == "archived" and rows[0]["status"] != "unavailable":
                raise HTTPException(409, "Escolha um equipamento que esteja sem resposta para arquivar.")
        device_controls(controls_path, device_id, payload.action)
        return {"monitoring_control": payload.action}

    @app.get("/v1/sites/{site_id}/devices")
    def list_devices(
        site_id: UUID,
        authorization: Annotated[list[str] | None, Header()] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        after: UUID | None = None,
        cursor: Annotated[str | None, Query(max_length=512)] = None,
    ):
        connection, candidate, digest = connect(authorization)
        scope = Reader(str(candidate), digest)
        purpose = f"devices:{site_id}"
        with connection:
            member = authenticate(connection, candidate, digest)
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            if cursor is not None:
                after, = position(scope, purpose, cursor, 1)
            rows = devices(connection, tenant, site_id, after, limit + 1)
        if controls_path and diagnostics and site_id == diagnostics[0]:
            controls = device_controls(controls_path)
            for row in rows:
                row["monitoring_control"] = controls.get(str(row["device_id"]), "active")
        next_id = rows[limit - 1]["device_id"] if len(rows) > limit else None
        return {"items": rows[:limit], "next_after": next_id,
                "next_cursor": scope.encode(purpose, [str(next_id)]) if next_id else None}

    @app.get("/v1/sites/{site_id}/incidents")
    def list_incidents(
        site_id: UUID,
        authorization: Annotated[list[str] | None, Header()] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        device_id: UUID | None = None,
        cursor: Annotated[str | None, Query(max_length=512)] = None,
    ):
        connection, candidate, digest = connect(authorization)
        scope = Reader(str(candidate), digest)
        purpose = f"incidents:{site_id}:{device_id}"
        with connection:
            member = authenticate(connection, candidate, digest)
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            before_at, before_id = position(scope, purpose, cursor, 2)
            rows = incidents(connection, tenant, site_id, device_id, before_at, before_id, limit + 1)
        last = rows[limit - 1] if len(rows) > limit else None
        next_cursor = scope.encode(purpose, [last["opened_at"].isoformat(), str(last["incident_id"])]) if last else None
        return {"items": rows[:limit], "next_cursor": next_cursor}

    @app.get("/v1/sites/{site_id}/alerts")
    def list_alerts(
        site_id: UUID,
        authorization: Annotated[list[str] | None, Header()] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ):
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            rows = connection.execute("""
                SELECT device_id, event_id, kind, observed_at, created_at, outage_event_id
                FROM monitor.alerts WHERE tenant_id = %s AND site_id = %s
                ORDER BY created_at DESC, event_id DESC LIMIT %s
            """, (tenant, site_id, limit)).fetchall()
        return {"items": rows}

    @app.patch("/v1/sites/{site_id}/devices/{device_id}")
    def rename_device(
        site_id: UUID, device_id: UUID, device: DeviceName,
        authorization: Annotated[list[str] | None, Header()] = None,
    ):
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            if member["member_role"] not in WRITERS:
                raise HTTPException(403, "Seu papel não permite renomear dispositivos.")
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            row = connection.execute("""
                UPDATE monitor.devices SET name=%s
                WHERE tenant_id=%s AND site_id=%s AND id=%s
                RETURNING id AS device_id, name
            """, (device.name, tenant, site_id, device_id)).fetchone()
            if row is None:
                raise HTTPException(404, "Dispositivo inexistente ou fora do seu escopo.")
        return row

    @app.post("/v1/sites/{site_id}/agents/{agent_id}/devices", status_code=201)
    def add_device(
        site_id: UUID,
        agent_id: UUID,
        device: DeviceInput,
        authorization: Annotated[list[str] | None, Header()] = None,
    ):
        connection, candidate, digest = connect(authorization)
        with connection:
            member = authenticate(connection, candidate, digest)
            if member["member_role"] not in WRITERS:
                raise HTTPException(403, "Seu papel não permite cadastrar dispositivos.")
            tenant = member["tenant_id"]
            require_site(connection, tenant, site_id)
            connection.execute(
                "SELECT set_config('monitor.actor_user_id', %s, true)", (str(member["user_id"]),)
            )
            device_id = uuid4()
            row = connection.execute("""
                INSERT INTO monitor.devices (tenant_id, site_id, agent_id, id, name, ip_address)
                SELECT tenant_id, site_id, id, %s, %s, %s::inet FROM monitor.agents
                WHERE tenant_id = %s AND site_id = %s AND id = %s AND revoked_at IS NULL
                RETURNING id AS device_id, site_id, name, host(ip_address) AS ip_address
            """, (device_id, device.name, str(device.ip_address), tenant, site_id, agent_id)).fetchone()
            if row is None:
                raise HTTPException(404, "Agente indisponível neste site.")
        return row

    return app
