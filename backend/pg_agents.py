import argparse
import json
import os
import secrets
from uuid import UUID

import psycopg

from .storage import token_digest


def rotate_token(connection, tenant_id: UUID, agent_id: UUID) -> str | None:
    token = f"agent.{tenant_id}.{secrets.token_urlsafe(32)}"
    result = connection.execute("""
        UPDATE monitor.agents SET token_digest = %s
        WHERE tenant_id = %s AND id = %s AND revoked_at IS NULL
    """, (token_digest(token), tenant_id, agent_id))
    return token if result.rowcount else None


def revoke_token(connection, tenant_id: UUID, agent_id: UUID) -> bool:
    return bool(connection.execute("""
        UPDATE monitor.agents SET revoked_at = COALESCE(revoked_at, statement_timestamp())
        WHERE tenant_id = %s AND id = %s
    """, (tenant_id, agent_id)).rowcount)


def main() -> None:
    parser = argparse.ArgumentParser(description="Administrar credenciais de agentes no PostgreSQL")
    parser.add_argument("action", choices=("rotate", "revoke"))
    parser.add_argument("tenant_id", type=UUID)
    parser.add_argument("agent_id", type=UUID)
    args = parser.parse_args()
    dsn = os.environ.get("MONITOR_PG_ADMIN_DSN")
    if not dsn:
        parser.error("configure MONITOR_PG_ADMIN_DSN no terminal administrativo")
    try:
        with psycopg.connect(dsn, connect_timeout=3) as connection:
            if args.action == "rotate":
                token = rotate_token(connection, args.tenant_id, args.agent_id)
                if token is None:
                    parser.exit(1, "Agente inexistente no escopo ou revogado.\n")
            elif not revoke_token(connection, args.tenant_id, args.agent_id):
                parser.exit(1, "Agente inexistente no escopo.\n")
        if args.action == "rotate":
            print(json.dumps({"token": token}))
    except psycopg.Error:
        parser.exit(1, "Não foi possível administrar a credencial.\n")


if __name__ == "__main__":
    main()
