import asyncio
import json
import re
import sqlite3
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.requests import ClientDisconnect

from .queries import Reader, devices_page, incidents_page
from .retention import prune_events, retention_days, run_retention
from .storage import (
    IngestionError, check_health, database_path, initialize, is_active,
    receive_events, receive_heartbeat, receive_snapshots, token_digest,
)

BEARER = re.compile(r"Bearer ([A-Za-z0-9_-]{43})", re.IGNORECASE | re.ASCII)
RFC3339_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")


class Heartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    agent_version: str = Field(min_length=1, max_length=64)


class HeartbeatReceipt(BaseModel):
    received_at: datetime


class DeviceObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: UUID
    observed_at: AwareDatetime
    status: Literal["unknown", "online", "unavailable", "degraded"]

    @field_validator("observed_at", mode="before")
    @classmethod
    def validate_timestamp(cls, value: object) -> object:
        if not isinstance(value, str) or not RFC3339_UTC.fullmatch(value):
            raise ValueError("Informe um horário RFC 3339 em UTC com até seis casas decimais.")
        return value


class DeviceEvent(DeviceObservation):
    event_id: UUID
    type: Literal["status_changed"]


class DeviceSnapshot(DeviceObservation):
    latency_ms: float | None = Field(ge=0, allow_inf_nan=False, strict=True)
    icmp_replies: int | None = Field(None, ge=1, le=5, strict=True)


class SnapshotBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshots: list[DeviceSnapshot] = Field(min_length=1, max_length=50)

    @field_validator("snapshots")
    @classmethod
    def require_unique_devices(cls, values: list[DeviceSnapshot]) -> list[DeviceSnapshot]:
        if len({item.device_id for item in values}) != len(values):
            raise ValueError("Informe um snapshot por dispositivo.")
        return values


class SnapshotReceipt(BaseModel):
    acknowledged_device_ids: list[UUID]


class EventBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[DeviceEvent] = Field(min_length=1, max_length=50)


class EventReceipt(BaseModel):
    acknowledged_ids: list[UUID]
    expired_ids: list[UUID] = Field(default_factory=list)


class RequestError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def error(status: int, code: str, message: str) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers=headers)


def invalid_credentials() -> RequestError:
    return RequestError(401, "invalid_credentials", "Credencial inválida")


async def authenticated_json(request: Request, database: Path, limit: int) -> tuple[str, object]:
    authorization = request.headers.getlist("authorization")
    match = BEARER.fullmatch(authorization[0]) if len(authorization) == 1 else None
    if match is None:
        raise invalid_credentials()
    digest = token_digest(match[1])
    if not await run_in_threadpool(is_active, database, digest):
        raise invalid_credentials()

    return digest, await read_json(request, limit)


async def read_json(request: Request, limit: int) -> object:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise RequestError(415, "unsupported_media_type", "Envie application/json")
    body = bytearray()
    try:
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                raise RequestError(413, "payload_too_large", f"Corpo excede {limit // 1024} KiB")
            body.extend(chunk)
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError, ClientDisconnect) as exc:
        raise RequestError(400, "invalid_json", "JSON inválido") from exc


class ReadQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=25, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=512)


class IncidentQuery(ReadQuery):
    device_id: UUID | None = None


def cursor_position(reader: Reader, scope: str, cursor: str | None, fields: int) -> list[str]:
    if cursor is None:
        return [""] * fields
    try:
        return reader.decode(scope, cursor, fields)
    except ValueError as exc:
        raise RequestError(422, "validation_error", str(exc)) from exc


def create_app(path: Path | None = None, *, reader: Reader | None = None) -> FastAPI:
    database = path if path is not None else database_path()
    reader = reader if reader is not None else Reader.from_environment()
    days = retention_days()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await run_in_threadpool(initialize, database)
        await run_in_threadpool(prune_events, database, days)
        cleanup = asyncio.create_task(run_retention(database, days))
        try:
            yield
        finally:
            cleanup.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup

    app = FastAPI(lifespan=lifespan)

    @app.exception_handler(sqlite3.Error)
    async def database_error(_request: Request, _error: sqlite3.Error):
        return error(503, "unavailable", "Persistência indisponível")

    @app.exception_handler(RequestError)
    async def request_error(_request: Request, exc: RequestError):
        return error(exc.status, exc.code, str(exc))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        return error(422, "validation_error", "Parâmetros de consulta inválidos")

    def authenticate_reader(request: Request) -> Reader:
        authorization = request.headers.getlist("authorization")
        match = BEARER.fullmatch(authorization[0]) if len(authorization) == 1 else None
        if match is None or reader is None or not reader.accepts(match[1]):
            raise invalid_credentials()
        return reader

    @app.get("/v1/devices")
    def list_devices(request: Request, query: Annotated[ReadQuery, Query()]):
        scope = authenticate_reader(request)
        after_id, = cursor_position(scope, "devices", query.cursor, 1)
        rows = devices_page(database, scope.agent_id, after_id, query.limit + 1)
        items = rows[:query.limit]
        cursor = scope.encode("devices", [items[-1]["device_id"]]) if len(rows) > query.limit else None
        return {"items": items, "next_cursor": cursor}

    @app.get("/v1/incidents")
    def list_incidents(request: Request, query: Annotated[IncidentQuery, Query()]):
        scope = authenticate_reader(request)
        device_id = str(query.device_id) if query.device_id is not None else None
        cursor_scope = f"incidents:{device_id or ''}"
        before = cursor_position(scope, cursor_scope, query.cursor, 2)
        rows = incidents_page(database, scope.agent_id, device_id, before, query.limit + 1)
        items = rows[:query.limit]
        cursor = None
        if len(rows) > query.limit:
            last = items[-1]
            cursor = scope.encode(cursor_scope, [last["opened_at"], last["incident_id"]])
        return {"items": items, "next_cursor": cursor}

    @app.get("/health")
    def health():
        check_health(database)
        return {"status": "ok"}

    @app.post(
        "/v1/agents/heartbeat",
        response_model=HeartbeatReceipt,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": Heartbeat.model_json_schema()}},
            }
        },
    )
    async def heartbeat(request: Request):
        digest, payload = await authenticated_json(request, database, 4096)
        try:
            data = Heartbeat.model_validate(payload)
            data.agent_version.encode("utf-8")
        except (ValidationError, UnicodeEncodeError) as exc:
            raise RequestError(422, "validation_error", "Dados inválidos") from exc

        received_at = await run_in_threadpool(receive_heartbeat, database, digest, data.agent_version)
        if received_at is None:
            raise invalid_credentials()
        return HeartbeatReceipt(received_at=received_at)

    @app.post(
        "/v1/agents/events",
        response_model=EventReceipt,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": {
                    "type": "object",
                    "required": ["events"],
                    "additionalProperties": False,
                    "properties": {"events": {
                        "type": "array", "minItems": 1, "maxItems": 50,
                        "items": DeviceEvent.model_json_schema(),
                    }},
                }}},
            }
        },
    )
    async def ingest_events(request: Request):
        digest, payload = await authenticated_json(request, database, 64 * 1024)
        try:
            batch = EventBatch.model_validate(payload)
        except ValidationError as exc:
            raise RequestError(422, "validation_error", "Dados inválidos") from exc
        events = [
            {
                "event_id": str(item.event_id),
                "device_id": str(item.device_id),
                "observed_at": item.observed_at.astimezone(timezone.utc).isoformat(),
                "type": item.type,
                "status": item.status,
            }
            for item in batch.events
        ]
        try:
            acknowledged, expired = await run_in_threadpool(receive_events, database, digest, events)
        except IngestionError as exc:
            if str(exc) == "invalid_credentials":
                raise invalid_credentials() from exc
            if str(exc) == "not_found":
                raise RequestError(404, "not_found", "Dispositivo fora do escopo ou inexistente") from exc
            raise RequestError(409, "event_conflict", "Identificador reutilizado com conteúdo diferente") from exc
        return {"acknowledged_ids": acknowledged, "expired_ids": expired}

    @app.post("/v1/agents/snapshots", response_model=SnapshotReceipt)
    async def ingest_snapshots(request: Request):
        digest, payload = await authenticated_json(request, database, 64 * 1024)
        try:
            batch = SnapshotBatch.model_validate(payload)
        except ValidationError as exc:
            raise RequestError(422, "validation_error", "Dados inválidos") from exc
        snapshots = [
            {
                "device_id": str(item.device_id),
                "observed_at": item.observed_at.astimezone(timezone.utc).isoformat(),
                "status": item.status,
                "latency_ms": item.latency_ms,
            }
            for item in batch.snapshots
        ]
        try:
            acknowledged = await run_in_threadpool(receive_snapshots, database, digest, snapshots)
        except IngestionError as exc:
            if str(exc) == "invalid_credentials":
                raise invalid_credentials() from exc
            raise RequestError(404, "not_found", "Dispositivo fora do escopo ou inexistente") from exc
        return {"acknowledged_device_ids": acknowledged}

    return app
