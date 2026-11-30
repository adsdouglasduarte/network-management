import argparse
import json
import sqlite3
import sys
from contextlib import closing
from ipaddress import ip_address
from uuid import UUID

from .alerts import list_simulated_alerts, set_silence
from .reports import write_report
from .telegram import TelegramDestination, delivery_status, run_telegram
from .storage import connect_existing, database_path, initialize, provision, register_device, revoke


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
    register.add_argument("--name", help="nome para exibição")
    register.add_argument("--ip", type=ip_address, help="endereço para exibição")
    alerts = commands.add_parser("alerts", help="listar alertas simulados")
    alerts.add_argument("--limit", type=int, choices=range(1, 101), default=25, metavar="1–100")
    silence = commands.add_parser("silence", help="pausar alertas de um dispositivo")
    silence.add_argument("agent_id", type=uuid_argument)
    silence.add_argument("device_id", type=uuid_argument)
    silence.add_argument("--minutes", type=int, required=True, help="0 encerra a pausa; máximo 10080")
    report = commands.add_parser("report", help="exportar relatório técnico do agente")
    report.add_argument("agent_id", type=uuid_argument)
    report.add_argument("--format", choices=("html", "csv"), required=True)
    telegram = commands.add_parser("telegram", help="enviar alertas novos ao chat configurado")
    telegram.add_argument("agent_id", type=uuid_argument)
    telegram.add_argument("--once", action="store_true", help="tentar enviar no máximo um alerta")
    telegram_status = commands.add_parser("telegram-status", help="listar tentativas ao Telegram")
    telegram_status.add_argument("agent_id", type=uuid_argument)
    args = parser.parse_args()
    path = database_path()
    try:
        initialize(path)
        if args.command == "provision":
            agent_id, token = provision(path)
            print(json.dumps({"agent_id": agent_id, "token": token}))
        elif args.command == "alerts":
            with closing(connect_existing(path)) as connection:
                items = list_simulated_alerts(connection, args.limit)
            print(json.dumps({"simulated": True, "items": items}, ensure_ascii=False, indent=2))
        elif args.command == "silence":
            with closing(connect_existing(path)) as connection, connection:
                until = set_silence(connection, args.agent_id, args.device_id, args.minutes)
            print(json.dumps({"device_id": args.device_id, "silenced_until": until}))
        elif args.command == "report":
            write_report(path, args.agent_id, args.format, sys.stdout)
        elif args.command == "telegram":
            if not run_telegram(path, args.agent_id, TelegramDestination.from_environment(), args.once):
                parser.exit(1)
        elif args.command == "telegram-status":
            print(json.dumps({"items": delivery_status(path, args.agent_id)}, indent=2))
        elif args.command == "register-device":
            name = args.name.strip() if args.name is not None else None
            if name is not None and not 1 <= len(name) <= 128:
                register.error("informe um nome de 1 a 128 caracteres")
            register_device(path, args.agent_id, args.device_id, name, str(args.ip) if args.ip else None)
        elif not revoke(path, args.agent_id):
            parser.exit(1, "Agente desconhecido.\n")
    except KeyboardInterrupt:
        parser.exit(130)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except (OSError, sqlite3.Error):
        parser.exit(1, "Não foi possível acessar o banco da API.\n")


if __name__ == "__main__":
    main()
