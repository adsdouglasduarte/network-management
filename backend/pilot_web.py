"""Authenticated HTTPS access to the local pilot from its selected LAN."""

import argparse
import asyncio
import os
import re
import secrets
import subprocess
import sys
from getpass import getpass
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from typing import Literal
from uuid import UUID

import httpx
import psycopg
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .pilot_billing import BillingError, PilotBilling
from .pilot_accounts import MIN_PASSWORD_LENGTH, TEMPORARY_PASSWORD, PilotAccounts, validate_password

PORT = 5173
USERNAME = "douglas"
MAX_BODY = 2 * 1024 * 1024
API_PATH = re.compile(
    r"/api/(?:devices(?:/[a-fA-F0-9-]{36}(?:/monitoring)?)?|incidents|profile|"
    r"diagnostics(?:/(?:url|internet|ports|external-ports))?)"
)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)


class AccountAction(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    action: Literal["reset", "revoke", "restore"]


COOKIE = "__Host-monitor-pilot"
SESSION_DURATION = 8 * 3600


async def account_input(request, schema):
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > 4096:
            raise HTTPException(413)
        content.extend(chunk)
    try:
        return schema.model_validate_json(bytes(content))
    except ValidationError:
        raise HTTPException(422, "Confira os dados. A senha precisa ter de 8 a 128 caracteres.")


def create_app(address, subnet, password, dist, *, accounts=None, site=None, admin_token=None, password_file=None, billing=None):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    network = IPv4Network(subnet)
    authority = f"{address}:{PORT}"
    sessions = {}
    failed_logins = {}
    account_lock = asyncio.Lock()

    async def authenticate(username, supplied):
        if username == USERNAME:
            if secrets.compare_digest(supplied.encode(), password.encode()):
                return "administrator", None, False
        elif accounts:
            found = await run_in_threadpool(accounts.authenticate, username, supplied)
            if found:
                token, must_change = found
                return "collaborator", token, must_change
        return None

    def revoke_browser_sessions(username):
        for identifier, session in list(sessions.items()):
            if session["username"] == username:
                del sessions[identifier]

    @app.middleware("http")
    async def require_lan_login(request: Request, call_next):
        try:
            client = IPv4Address(request.client.host) if request.client else None
        except ValueError:
            client = None
        if client not in network or request.headers.get("host") != authority:
            return Response(status_code=403)
        if request.method not in {"GET", "HEAD"} and request.headers.get("origin") != f"https://{authority}":
            return Response(status_code=403)
        path = request.url.path
        session = sessions.get(request.cookies.get(COOKIE))
        if session and monotonic() >= session["expires"]:
            sessions.pop(request.cookies.get(COOKIE), None)
            session = None
        public = path == "/" or path.startswith("/assets/") or path in {
            "/api/pilot-account", "/api/pilot-login", "/api/pilot-logout",
        }
        if not public and not session:
            return Response(status_code=401)
        if not public and session["must_change_password"] and path != "/api/pilot-password":
            return Response(status_code=403)
        request.state.session = session
        request.state.role = session["role"] if session else None
        request.state.token = session["token"] if session else None
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.api_route("/", methods=["GET", "HEAD"])
    async def index():
        return FileResponse(dist / "index.html")

    def require_admin(request):
        if accounts is None:
            raise HTTPException(404)
        if request.state.role != "administrator":
            raise HTTPException(403, "Apenas o administrador pode gerenciar colaboradores.")

    @app.api_route("/api/pilot-billing", methods=["GET", "POST"])
    async def billing_status(request: Request):
        if request.state.role != "administrator":
            raise HTTPException(403, "Apenas o administrador pode acessar o faturamento.")
        if billing is None:
            return {"status": "unconfigured", "plan": None}
        try:
            return await run_in_threadpool(billing.status, create=request.method == "POST")
        except BillingError as exc:
            raise HTTPException(502, str(exc))


    @app.get("/api/pilot-account")
    async def account_role(request: Request):
        session = request.state.session
        if not session:
            return {"role": None}
        return {key: session[key] for key in ("username", "role", "must_change_password")}

    @app.post("/api/pilot-login")
    async def login(request: Request):
        entry = await account_input(request, Credentials)
        if account_lock.locked():
            raise HTTPException(429, "Aguarde e tente novamente.")
        async with account_lock:
            source = request.client.host
            now = monotonic()
            attempts, deadline = failed_logins.get(source, (0, 0))
            if now >= deadline:
                attempts, deadline = 0, now + 60
            if attempts >= 8:
                raise HTTPException(429, "Muitas tentativas. Aguarde um minuto.")
            found = await authenticate(entry.username, entry.password)
            if found is None:
                failed_logins[source] = (attempts + 1, deadline)
                raise HTTPException(401, "Usuário ou senha inválidos.")
            failed_logins.pop(source, None)
            role, token, must_change = found
            for identifier, session in list(sessions.items()):
                if session["expires"] <= monotonic():
                    del sessions[identifier]
            sessions.pop(request.cookies.get(COOKIE), None)
            identifier = secrets.token_urlsafe(32)
            sessions[identifier] = {
                "username": entry.username, "role": role, "token": token,
                "must_change_password": must_change, "expires": monotonic() + SESSION_DURATION,
            }
        response = Response(status_code=204)
        response.set_cookie(COOKIE, identifier, secure=True, httponly=True, samesite="strict", max_age=SESSION_DURATION)
        return response

    @app.post("/api/pilot-logout")
    async def logout(request: Request):
        sessions.pop(request.cookies.get(COOKIE), None)
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
        return response

    @app.put("/api/pilot-password")
    async def change_password(request: Request):
        nonlocal password
        entry = await account_input(request, PasswordChange)
        session = request.state.session
        username = session["username"]
        async with account_lock:
            if sessions.get(request.cookies.get(COOKIE)) is not session:
                raise HTTPException(401)
            if not await authenticate(username, entry.current_password):
                raise HTTPException(401, "Senha atual inválida.")
            try:
                validate_password(entry.new_password)
                if session["role"] == "administrator":
                    if not password_file:
                        raise HTTPException(503)
                    await run_in_threadpool(write_password, password_file, entry.new_password)
                    password = entry.new_password
                else:
                    await run_in_threadpool(accounts.set_collaborator, username, entry.new_password)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
            revoke_browser_sessions(username)
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
        return response

    @app.get("/api/pilot-collaborators")
    async def list_collaborators(request: Request):
        require_admin(request)
        return {"users": await run_in_threadpool(accounts.list_collaborators)}

    @app.post("/api/pilot-collaborators", status_code=204)
    async def create_collaborator(request: Request):
        require_admin(request)
        entry = await account_input(request, Credentials)
        try:
            async with account_lock:
                if sessions.get(request.cookies.get(COOKIE)) is not request.state.session:
                    raise HTTPException(401)
                await run_in_threadpool(accounts.set_collaborator, entry.username, entry.password, create=True)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        return Response(status_code=204)

    @app.put("/api/pilot-collaborators", status_code=204)
    async def update_collaborator(request: Request):
        require_admin(request)
        entry = await account_input(request, AccountAction)
        try:
            async with account_lock:
                if sessions.get(request.cookies.get(COOKIE)) is not request.state.session:
                    raise HTTPException(401)
                if entry.action == "reset":
                    await run_in_threadpool(accounts.set_collaborator, entry.username, TEMPORARY_PASSWORD, temporary=True)
                else:
                    await run_in_threadpool(accounts.set_revoked, entry.username, entry.action == "revoke")
                revoke_browser_sessions(entry.username)
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        return Response(status_code=204)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def proxy(path: str, request: Request):
        target = f"/api/{path}"
        if not API_PATH.fullmatch(target):
            return Response(status_code=404)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                return Response(status_code=413)
            body.extend(chunk)
        headers = {key: value for key, value in request.headers.items() if key in {
            "content-type", "x-monitor-diagnostic", "x-monitor-profile", "x-monitor-inventory",
        }}
        if site:
            token = request.state.token
            if token is None:
                try:
                    token = admin_token.read_text().strip()
                except OSError:
                    return Response(status_code=503)
            headers["authorization"] = f"Bearer {token}"
            upstream_url = f"http://127.0.0.1:8001/v1/sites/{site}/{path}"
        else:
            upstream_url = f"http://127.0.0.1:{PORT}{target}"
        if request.url.query:
            upstream_url += "?" + request.url.query
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=120) as client:
                upstream = await client.request(request.method, upstream_url,
                                                content=bytes(body), headers=headers)
        except httpx.RequestError:
            return Response(status_code=502)
        return Response(upstream.content, status_code=upstream.status_code,
                        media_type=upstream.headers.get("content-type"))

    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")
    return app


def tls_files(root, address):
    cert, key = root / f"lan-{address}.crt", root / f"lan-{address}.key"
    if not key.exists() or not cert.exists() or subprocess.run(
        ["openssl", "x509", "-checkend", "604800", "-noout", "-in", str(cert)],
        capture_output=True,
    ).returncode:
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "90",
            "-subj", "/CN=Monitor de rede piloto", "-addext", f"subjectAltName=IP:{address}",
            "-addext", "basicConstraints=critical,CA:FALSE",
            "-keyout", str(key), "-out", str(cert),
        ], check=True, capture_output=True)
    return cert, key


def set_password(path):
    if not sys.stdin.isatty():
        raise ValueError("Execute este comando em um terminal interativo.")
    password = getpass("Nova senha do usuário douglas: ")
    validate_password(password)
    if password != getpass("Confirme a nova senha: "):
        raise ValueError("As senhas digitadas são diferentes.")
    write_password(path, password)


def write_password(path, password):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(password + "\n")
            file.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("address", type=IPv4Address, nargs="?")
    parser.add_argument("subnet", type=IPv4Network, nargs="?")
    parser.add_argument("--set-password", action="store_true", help="definir a senha do painel LAN")
    args = parser.parse_args()
    os.umask(0o077)
    root = Path(".env.pilot").resolve()
    password_file = root / "lan-password"
    if args.set_password:
        if args.address is not None or args.subnet is not None:
            parser.error("Use --set-password sem endereço e sub-rede.")
        try:
            set_password(password_file)
        except (EOFError, KeyboardInterrupt):
            parser.exit(1, "\nAlteração cancelada.\n")
        except (ValueError, OSError) as error:
            parser.exit(1, f"{error}\n")
        print("Senha salva. Reinicie o serviço do piloto para aplicá-la.")
        return
    if args.address is None or args.subnet is None or args.address not in args.subnet:
        parser.error("Informe um IPv4 do painel que pertença à sub-rede selecionada.")
    try:
        with password_file.open("x") as file:
            file.write(secrets.token_urlsafe(32) + "\n")
    except FileExistsError:
        pass
    password = password_file.read_text(encoding="utf-8").removesuffix("\n")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError("A credencial de acesso pela LAN está incompleta.")
    cert, key = tls_files(root, args.address)
    dsn = os.environ.get("MONITOR_PILOT_WEB_DSN")
    accounts = PilotAccounts(dsn, UUID(os.environ["MONITOR_PILOT_WEB_TENANT"])) if dsn else None
    site = UUID(os.environ["MONITOR_PILOT_WEB_SITE"]) if accounts else None
    app = create_app(args.address, args.subnet, password, Path("frontend/dist").resolve(),
                     accounts=accounts, site=site, admin_token=root / "dashboard.token", password_file=password_file,
                     billing=PilotBilling(root.parent / ".env.mercadopago.test", root / "billing-sandbox.sqlite3"))
    uvicorn.run(app, host=str(args.address), port=PORT, proxy_headers=False,
                ssl_certfile=cert, ssl_keyfile=key, access_log=False)


if __name__ == "__main__":
    main()
