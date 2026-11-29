import json
import re
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import ClientDisconnect

from .storage import check_health, database_path, initialize, is_active, receive_heartbeat, token_digest

MAX_HEARTBEAT_BYTES = 4096
BEARER = re.compile(r"Bearer ([A-Za-z0-9_-]{43})", re.IGNORECASE | re.ASCII)


class Heartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    agent_version: str = Field(min_length=1, max_length=64)


class HeartbeatReceipt(BaseModel):
    received_at: datetime


def error(status: int, code: str, message: str) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers=headers)


def create_app(path: Path | None = None) -> FastAPI:
    database = path if path is not None else database_path()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await run_in_threadpool(initialize, database)
        yield

    app = FastAPI(lifespan=lifespan)

    @app.exception_handler(sqlite3.Error)
    async def database_error(_request: Request, _error: sqlite3.Error):
        return error(503, "unavailable", "Persistência indisponível")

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
        authorization = request.headers.getlist("authorization")
        match = BEARER.fullmatch(authorization[0]) if len(authorization) == 1 else None
        if match is None:
            return error(401, "invalid_credentials", "Credencial inválida")
        digest = token_digest(match[1])
        if not await run_in_threadpool(is_active, database, digest):
            return error(401, "invalid_credentials", "Credencial inválida")

        media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            return error(415, "unsupported_media_type", "Envie application/json")
        body = bytearray()
        try:
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_HEARTBEAT_BYTES:
                    return error(413, "payload_too_large", "Corpo excede 4 KiB")
                body.extend(chunk)
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError, ClientDisconnect):
            return error(400, "invalid_json", "JSON inválido")
        try:
            data = Heartbeat.model_validate(payload)
            data.agent_version.encode("utf-8")
        except (ValidationError, UnicodeEncodeError):
            return error(422, "validation_error", "Dados inválidos")

        received_at = await run_in_threadpool(receive_heartbeat, database, digest, data.agent_version)
        if received_at is None:
            return error(401, "invalid_credentials", "Credencial inválida")
        return HeartbeatReceipt(received_at=received_at)

    return app
