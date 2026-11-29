import argparse
import json
import sqlite3

from .storage import database_path, initialize, provision, revoke


def main() -> None:
    parser = argparse.ArgumentParser(description="Gerenciar agentes do protótipo local")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("provision", help="gerar credencial individual")
    revoke_command = commands.add_parser("revoke", help="revogar credencial")
    revoke_command.add_argument("agent_id")
    args = parser.parse_args()
    path = database_path()
    try:
        initialize(path)
        if args.command == "provision":
            agent_id, token = provision(path)
            print(json.dumps({"agent_id": agent_id, "token": token}))
        elif not revoke(path, args.agent_id):
            parser.exit(1, "Agente desconhecido.\n")
    except (OSError, sqlite3.Error):
        parser.exit(1, "Não foi possível acessar o banco da API.\n")


if __name__ == "__main__":
    main()
