import argparse
import json
import sqlite3
from uuid import UUID

from .storage import database_path, initialize, provision, register_device, revoke


def uuid_argument(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError as error:
        raise argparse.ArgumentTypeError("informe um UUID válido") from error


def main() -> None:
    parser = argparse.ArgumentParser(description="Gerenciar agentes do protótipo local")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("provision", help="gerar credencial individual")
    revoke_command = commands.add_parser("revoke", help="revogar credencial")
    revoke_command.add_argument("agent_id", type=uuid_argument)
    register = commands.add_parser("register-device", help="vincular um dispositivo ao agente")
    register.add_argument("agent_id", type=uuid_argument)
    register.add_argument("device_id", type=uuid_argument)
    args = parser.parse_args()
    path = database_path()
    try:
        initialize(path)
        if args.command == "provision":
            agent_id, token = provision(path)
            print(json.dumps({"agent_id": agent_id, "token": token}))
        elif args.command == "register-device":
            register_device(path, args.agent_id, args.device_id)
        elif not revoke(path, args.agent_id):
            parser.exit(1, "Agente desconhecido.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except (OSError, sqlite3.Error):
        parser.exit(1, "Não foi possível acessar o banco da API.\n")


if __name__ == "__main__":
    main()
