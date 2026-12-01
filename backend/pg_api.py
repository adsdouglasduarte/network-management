import json
from datetime import timezone
import os
import re
from ipaddress import IPv4Address, IPv6Address
from typing import Annotated
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError, field_validator

from .api import (
    EventBatch, EventReceipt, Heartbeat, HeartbeatReceipt, RequestError,
    SnapshotBatch, SnapshotReceipt, error, invalid_credentials, read_json,
)
from .pg_ingestion import ingest_batch
from .pg_views import devices, incidents, position
from .queries import Reader
from .storage import token_digest

SESSION_TOKEN = re.compile(r"Bearer ([0-9a-f-]{36})\.([A-Za-z0-9_-]{43})", re.ASCII | re.IGNORECASE)
AGENT_TOKEN = re.compile(r"Bearer (agent\.([0-9a-f-]{36})\.[A-Za-z0-9_-]{43})", re.ASCII | re.IGNORECASE)
WRITERS = {"owner", "technician"}


class DeviceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    ip_address: IPv4Address | IPv6Address

    @field_validator("ip_address")
    @classmethod
    def require_address_without_zone(cls, value: IPv4Address | IPv6Address):
        if isinstance(value, IPv6Address) and value.scope_id is not None:
            raise ValueError("Informe o IPv6 sem zona de interface.")
        return value

    @field_validator("name")
    @classmethod
    def require_database_text(cls, value: str) -> str:
        value.encode("utf-8")
        if "\x00" in value:
            raise ValueError("Nome inválido.")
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


def create_app(connections: dict[UUID, str] | None = None) -> FastAPI:
    routes = configured_connections() if connections is None else dict(connections)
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
