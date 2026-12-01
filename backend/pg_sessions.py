import argparse
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import psycopg

from .storage import token_digest


def issue_session(connection, tenant_id: UUID, user_id: UUID, expires_at: datetime) -> tuple[UUID, str]:
    session_id = uuid4()
    token = f"{tenant_id}.{secrets.token_urlsafe(32)}"
    connection.execute("""
        INSERT INTO monitor.http_sessions (id, tenant_id, user_id, token_digest, expires_at)
        VALUES (%s, %s, %s, %s, %s)
    """, (session_id, tenant_id, user_id, token_digest(token), expires_at))
    return session_id, token


def revoke_session(connection, session_id: UUID) -> bool:
    return bool(connection.execute("""
        UPDATE monitor.http_sessions SET revoked_at = COALESCE(revoked_at, statement_timestamp())
        WHERE id = %s
    """, (session_id,)).rowcount)


def main() -> None:
    parser = argparse.ArgumentParser(description="Administrar sessões da API PostgreSQL local")
    commands = parser.add_subparsers(dest="command", required=True)
    issue = commands.add_parser("issue")
    issue.add_argument("tenant_id", type=UUID)
    issue.add_argument("user_id", type=UUID)
    issue.add_argument("--minutes", type=int, default=60)
    revoke = commands.add_parser("revoke")
    revoke.add_argument("session_id", type=UUID)
    args = parser.parse_args()
    if args.command == "issue" and not 1 <= args.minutes <= 1440:
        issue.error("informe entre 1 e 1440 minutos")

    dsn = os.environ.get("MONITOR_PG_ADMIN_DSN")
    if not dsn:
        parser.error("configure MONITOR_PG_ADMIN_DSN no terminal administrativo")
    try:
        with psycopg.connect(dsn, connect_timeout=3) as connection:
            if args.command == "issue":
                expires_at = datetime.now(timezone.utc) + timedelta(minutes=args.minutes)
                session_id, token = issue_session(connection, args.tenant_id, args.user_id, expires_at)
            elif not revoke_session(connection, args.session_id):
                parser.exit(1, "Sessão inexistente.\n")
        if args.command == "issue":
            print(json.dumps({"session_id": str(session_id), "token": token, "expires_at": expires_at.isoformat()}))
    except psycopg.errors.ForeignKeyViolation:
        parser.exit(1, "Usuário sem vínculo com a empresa informada.\n")
    except psycopg.Error:
        parser.exit(1, "Não foi possível administrar a sessão.\n")


if __name__ == "__main__":
    main()
