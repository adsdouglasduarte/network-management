import argparse
import json
import os
import stat
import sys
from pathlib import Path
from uuid import UUID

from agent.transport import require_token

APP = "monitor-de-rede"


def app_path(variable: str, default: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / default) / APP


def read_token(path: Path) -> str:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, encoding="ascii") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) not in (0o600, 0o400):
            raise ValueError("O arquivo token precisa pertencer ao usuário e ter modo 0600 ou 0400.")
        token = file.read(256).strip()
        require_token(token)
        return token


def cli_arguments(mode: str, config: object, database: Path, config_dir: Path) -> list[str]:
    allowed = {"device_ids", "protocol", "tcp_port", "api_port", "api_host", "api_ca_file", "interval_seconds", "failure_threshold", "recovery_threshold"}
    if not isinstance(config, dict) or set(config) - allowed:
        raise ValueError("Configuração inválida em agent.json.")
    interval = config.get("interval_seconds", 60)
    if type(interval) is not int or not 1 <= interval <= 86400:
        raise ValueError("interval_seconds deve estar entre 1 e 86400.")
    args = ["--db", str(database), mode, "--interval", str(interval)]
    if mode != "run":
        host = config.get("api_host")
        ca_file = config.get("api_ca_file")
        if host is not None and (not isinstance(host, str) or not host):
            raise ValueError("api_host deve ser um nome ou endereço.")
        if ca_file is not None and (not isinstance(ca_file, str) or not ca_file or host is None):
            raise ValueError("api_ca_file exige api_host e um caminho válido.")
        port = checked_port(config.get("api_port", 443 if host else 8000), "api_port")
        args.extend(["--port", str(port)])
        if host:
            args.extend(["--api-host", host])
        if ca_file:
            args.extend(["--ca-file", str(config_dir / ca_file)])
        return args

    ids = config.get("device_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(value, str) for value in ids):
        raise ValueError("Configure pelo menos um ID de dispositivo autorizado em device_ids.")
    args.extend(dict.fromkeys(str(UUID(value)) for value in ids))
    for field, default in (("failure_threshold", 3), ("recovery_threshold", 2)):
        value = config.get(field, default)
        if type(value) is not int or not 1 <= value <= 2**63 - 1:
            raise ValueError(f"{field} deve ser um inteiro positivo.")
        args.extend(["--" + field.replace("_", "-"), str(value)])
    protocol = config.get("protocol", "icmp")
    if protocol == "tcp":
        args.extend(["--tcp-port", str(checked_port(config.get("tcp_port"), "tcp_port"))])
    elif protocol != "icmp" or config.get("tcp_port") is not None:
        raise ValueError("Use protocol icmp ou tcp. tcp_port só se aplica a TCP.")
    return args


def checked_port(value: object, name: str) -> int:
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError(f"{name} deve estar entre 1 e 65535.")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Executar o agente instalado")
    parser.add_argument("mode", choices=("run", "heartbeat", "sync"))
    parser.add_argument("--once", action="store_true", help="testar um ciclo no terminal")
    parser.add_argument("--config-dir", type=Path, default=app_path("XDG_CONFIG_HOME", ".config"))
    parser.add_argument("--state-dir", type=Path, default=app_path("XDG_STATE_HOME", ".local/state"))
    options = parser.parse_args()
    config_dir = options.config_dir
    state_dir = options.state_dir
    try:
        config = json.loads((config_dir / "agent.json").read_text(encoding="utf-8"))
        args = cli_arguments(options.mode, config, state_dir / "agent.sqlite3", config_dir)
        environment = dict(os.environ)
        environment.pop("MONITOR_AGENT_TOKEN", None)
        if options.mode != "run":
            environment["MONITOR_AGENT_TOKEN"] = read_token(config_dir / "token")
        if options.once:
            args.append("--once")
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.umask(0o077)
        os.chdir(Path(__file__).resolve().parent)
        os.execve(sys.executable, [sys.executable, "-E", "-m", "agent", *args], environment)
    except (ValueError, OSError) as error:
        parser.exit(78, f"Configuração do serviço: {error}\n")


if __name__ == "__main__":
    main()
