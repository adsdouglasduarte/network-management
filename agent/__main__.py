import argparse
import json
import os
import re
import sqlite3
import subprocess
from ipaddress import ip_address
from pathlib import Path

from .diagnosis import diagnose
from .discovery import discover
from .heartbeat import heartbeat_loop
from .inventory import bind_inventory, list_inventory, record_discovery, rename_inventory
from .network_info import network_info
from .monitor import monitor
from .sync import sync_events
from .transport import RemoteAPI
from .storage import (
    add_device, list_devices, open_database, pending_count, pending_snapshot_count, save_observation,
)


def positive_integer(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 2**63 - 1:
        raise argparse.ArgumentTypeError("informe um inteiro entre 1 e 9223372036854775807")
    return number


def device_name(value: str) -> str:
    name = value.strip()
    if not name:
        raise argparse.ArgumentTypeError("informe um nome não vazio")
    return name


def seconds(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 86400:
        raise argparse.ArgumentTypeError("informe de 1 a 86400 segundos")
    return number


def tcp_port(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("informe uma porta entre 1 e 65535")
    return port


def host_name(value: str) -> str:
    labels = value.removesuffix(".").split(".")
    label_pattern = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    if len(value) > 254 or len(labels) < 2 or not all(
        re.fullmatch(label_pattern, label) for label in labels
    ) or labels[-1].isdigit():
        raise argparse.ArgumentTypeError("informe um nome de domínio ASCII completo")
    return value.removesuffix(".") + "."


def main() -> None:
    parser = argparse.ArgumentParser(description="Agente local de monitoramento")
    parser.add_argument("--db", type=Path, default=Path("agent.sqlite3"), help="caminho do banco")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="cadastrar dispositivo")
    add.add_argument("name", type=device_name)
    add.add_argument("ip", type=ip_address)
    commands.add_parser("list", help="listar dispositivos em JSON")

    simulate = commands.add_parser("simulate", help="registrar uma observação fictícia")
    simulate.add_argument("device_id")
    simulate.add_argument("result", choices=("success", "failure"))
    run = commands.add_parser("run", help="sondar dispositivos cadastrados")
    run.add_argument("device_ids", nargs="*", help="IDs dos dispositivos autorizados")
    run.add_argument("--all-registered", action="store_true", help="reler todos os dispositivos do inventário local a cada ciclo")
    run.add_argument("--tcp-port", type=tcp_port, help="porta TCP. Sem a opção, usa ICMP")
    run.add_argument("--timeout", type=seconds, default=2, help="timeout em segundos")
    run.add_argument("--interval", type=seconds, default=60, help="intervalo em segundos")
    run.add_argument("--once", action="store_true", help="executar somente um ciclo")
    for command in (simulate, run):
        command.add_argument("--failure-threshold", type=positive_integer, default=3)
        command.add_argument("--recovery-threshold", type=positive_integer, default=2)
    run.add_argument("--discovery-subnet", help="sub-rede autorizada para redescoberta periódica")
    run.add_argument("--discovery-interface", help="interface da sub-rede autorizada")
    run.add_argument("--rediscovery-interval", type=seconds, default=900)
    discovery = commands.add_parser("discover", help="descobrir hosts em uma sub-rede autorizada")
    discovery.add_argument("subnet", help="sub-rede IPv4, por exemplo 192.168.18.0/24")
    discovery.add_argument("--interface", required=True, help="interface da rede autorizada")
    diagnosis = commands.add_parser("diagnose", help="comparar sondagens de conectividade")
    diagnosis.add_argument("--gateway", required=True, type=ip_address, help="IP do gateway autorizado")
    diagnosis.add_argument("--external-ip", type=ip_address, help="IP externo autorizado")
    diagnosis.add_argument("--external-port", type=tcp_port, help="porta TCP do destino externo")
    diagnosis.add_argument("--dns-name", type=host_name, help="domínio autorizado para consulta")
    diagnosis.add_argument("--timeout", type=seconds, default=2, help="timeout em segundos")
    heartbeat = commands.add_parser("heartbeat", help="enviar heartbeat à API local")
    heartbeat.add_argument("--port", type=tcp_port, help="porta da API (8000 local ou 443 HTTPS)")
    heartbeat.add_argument("--timeout", type=seconds, default=2, help="timeout de socket em segundos")
    heartbeat.add_argument("--interval", type=seconds, default=60, help="intervalo em segundos")
    heartbeat.add_argument("--once", action="store_true", help="tentar enviar uma única vez")
    sync = commands.add_parser("sync", help="enviar os eventos pendentes à API local")
    sync.add_argument("--port", type=tcp_port, help="porta da API (8000 local ou 443 HTTPS)")
    sync.add_argument("--timeout", type=seconds, default=2)
    sync.add_argument("--interval", type=seconds, default=60, help="espera quando a fila está vazia")
    sync.add_argument("--once", action="store_true", help="esvaziar a fila ou sair no primeiro erro")
    for command in (heartbeat, sync):
        command.add_argument("--api-host", help="host autorizado da API remota; sempre usa HTTPS")
        command.add_argument("--ca-file", type=Path, help="CA privada em PEM, quando necessária")
    commands.add_parser("queue", help="informar quantos eventos aguardam confirmação")
    discovery.add_argument("--details", action="store_true", help="mostrar MAC e a força da evidência")
    discovery.add_argument("--resolve-names", action="store_true", help="consultar nomes no resolvedor do sistema")
    discovery.add_argument("--inventory", action="store_true", help="atualizar inventário local por MAC confirmado")
    bind = commands.add_parser("bind-discovered", help="vincular MAC descoberto a um dispositivo cadastrado")
    bind.add_argument("inventory_id")
    bind.add_argument("device_id")
    commands.add_parser("inventory", help="listar o inventário local de descobertas")
    rename = commands.add_parser("rename-discovered", help="renomear um dispositivo descoberto")
    rename.add_argument("id")
    rename.add_argument("name", type=device_name)
    commands.add_parser("network-info", help="mostrar rotas locais, Wi-Fi em cache e sinais de VPN")
    args = parser.parse_args()

    try:
        if args.command in ("sync", "heartbeat"):
            remote = RemoteAPI.from_settings(args.api_host, args.ca_file)
            port = args.port or (443 if remote else 8000)
        if args.command == "sync":
            if not sync_events(
                args.db, port, os.environ.get("MONITOR_AGENT_TOKEN", ""),
                args.timeout, args.interval, args.once, remote=remote,
            ):
                parser.exit(1)
            return
        if args.command == "heartbeat":
            if not heartbeat_loop(
                port, os.environ.get("MONITOR_AGENT_TOKEN", ""),
                args.timeout, args.interval, args.once, remote=remote,
            ):
                parser.exit(1)
            return
        if args.command == "network-info":
            print(json.dumps(network_info(), ensure_ascii=False, indent=2))
            return
        if args.command == "diagnose":
            if (args.external_ip is None) != (args.external_port is None):
                diagnosis.error("informe --external-ip e --external-port juntos")
            external = None
            if args.external_ip is not None:
                external = (str(args.external_ip), args.external_port)
            report = diagnose(str(args.gateway), args.timeout, external=external, dns_name=args.dns_name)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if any(check["result"] == "error" for check in report["checks"].values()):
                parser.exit(1)
            return
        if args.command == "discover":
            result = discover(
                args.subnet, args.interface, details=args.details or args.inventory,
                resolve_names=args.resolve_names,
            )
            if args.inventory:
                with open_database(args.db) as connection:
                    record_discovery(connection, result)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        if args.command == "run":
            if args.all_registered == bool(args.device_ids):
                run.error("informe os IDs autorizados ou use --all-registered")
            if (args.discovery_subnet is None) != (args.discovery_interface is None):
                run.error("informe --discovery-subnet e --discovery-interface juntas")
            rediscovery = None
            if args.discovery_subnet:
                rediscovery = (args.discovery_subnet, args.discovery_interface, args.rediscovery_interval)
            if not monitor(
                args.db, args.device_ids, args.tcp_port, args.timeout, args.interval,
                args.once, args.failure_threshold, args.recovery_threshold, rediscovery=rediscovery,
                all_registered=args.all_registered,
            ):
                parser.exit(1)
            return
        with open_database(args.db) as connection:
            if args.command == "add":
                output = add_device(connection, args.name, str(args.ip))
            elif args.command == "list":
                output = json.dumps(list_devices(connection), ensure_ascii=False, indent=2)
            elif args.command == "bind-discovered":
                bind_inventory(connection, args.inventory_id, args.device_id)
                return
            elif args.command == "inventory":
                output = json.dumps(list_inventory(connection), ensure_ascii=False, indent=2)
            elif args.command == "rename-discovered":
                rename_inventory(connection, args.id, args.name)
                return
            elif args.command == "queue":
                output = json.dumps({
                    "pending": pending_count(connection),
                    "pending_snapshots": pending_snapshot_count(connection),
                })
            else:
                output = save_observation(
                    connection,
                    args.device_id,
                    args.result == "success",
                    args.failure_threshold,
                    args.recovery_threshold,
                )
    except KeyboardInterrupt:
        parser.exit(130)
    except (OSError, RuntimeError, sqlite3.Error, subprocess.SubprocessError, ValueError) as error:
        parser.exit(1, f"Erro: {error}\n")
    print(output)


if __name__ == "__main__":
    main()
