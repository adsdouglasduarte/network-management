#!/usr/bin/env python3
import argparse
import fcntl
import hashlib
import os
import pwd
import re
import shutil
import tempfile
from pathlib import Path

APP = "monitor-de-rede"
SOURCE = Path(__file__).resolve().parent.parent
MARKER = "# Gerenciado pelo instalador do Monitor de rede."


def base(variable: str, default: Path) -> Path:
    value = os.environ.get(variable)
    path = Path(value) if value else default
    if not path.is_absolute():
        raise ValueError(f"{variable} deve ser absoluto.")
    return path


def owned_unit(path: Path) -> bool:
    if path.is_symlink():
        return False
    if not path.exists():
        return True
    if not path.is_file():
        return False
    with path.open(encoding="utf-8") as file:
        return file.readline().rstrip() == MARKER


def atomic_file(path: Path, contents: bytes, mode: int) -> None:
    fd, staging = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    staged = Path(staging)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(contents)
        staged.chmod(mode)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def unit_argument(path: Path) -> str:
    value = str(path)
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("Caminho incompatível com a unidade systemd.")
    return '"' + value.replace(chr(92), chr(92) * 2).replace('"', chr(92) + '"').replace("%", "%%") + '"'


def install(
    data: Path, config: Path, state: Path, units: Path, templates: list[Path],
    *, system_user: pwd.struct_passwd | None,
) -> str:
    if any(not owned_unit(units / template.name) for template in templates):
        raise ValueError("Há uma unidade com o mesmo nome que não pertence a este instalador.")
    active = data / "current"
    if active.exists() and not active.is_symlink():
        raise ValueError("O caminho current já existe e não é um link da instalação.")

    paths = {
        **{Path("agent") / file.name: file.read_bytes() for file in sorted((SOURCE / "agent").glob("*.py"))},
        Path("launch.py"): (SOURCE / "packaging" / "launch.py").read_bytes(),
    }
    digest = hashlib.sha256()
    for name, content in paths.items():
        digest.update(str(name).encode() + b"\0" + content)
    release_id = digest.hexdigest()[:16]
    releases = data / "releases"
    releases.mkdir(mode=0o700, exist_ok=True)
    release = releases / release_id
    with tempfile.TemporaryDirectory(prefix=".stage-", dir=releases) as directory:
        staging = Path(directory) / "bundle"
        if not release.exists():
            (staging / "agent").mkdir(parents=True)
            for name, content in paths.items():
                (staging / name).write_bytes(content)
            if system_user is not None:
                staging.chmod(0o755)
                (staging / "agent").chmod(0o755)
                for name in paths:
                    (staging / name).chmod(0o644)
            staging.rename(release)
        config.mkdir(mode=0o700, parents=True, exist_ok=True)
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        units.mkdir(parents=True, exist_ok=True)
        try:
            with (config / "agent.json").open("xb") as file:
                file.write((SOURCE / "packaging" / "agent.json").read_bytes())
        except FileExistsError:
            pass
        if system_user is not None:
            data.chmod(0o755)
            releases.chmod(0o755)
            config.chmod(0o755)
            (config / "agent.json").chmod(0o644)
            os.chown(state, system_user.pw_uid, system_user.pw_gid)
        arguments = {
            "@LAUNCH@": unit_argument(active / "launch.py"),
            "@CONFIG@": unit_argument(config),
            "@STATE@": unit_argument(state),
        }
        for template in templates:
            definition = template.read_text(encoding="utf-8")
            definition = re.sub(r"@(LAUNCH|CONFIG|STATE)@", lambda match: arguments[match[0]], definition)
            if system_user is not None:
                definition = definition.replace("[Service]\n", f"[Service]\nUser={system_user.pw_name}\n")
                definition = definition.replace("WantedBy=default.target", "WantedBy=multi-user.target")
            atomic_file(units / template.name, definition.encode(), 0o644)
        link = Path(directory) / "current"
        link.symlink_to(Path("releases") / release_id)
        link.replace(active)
    return release_id


def uninstall(data: Path, units: Path, templates: list[Path]) -> None:
    active = data / "current"
    if active.is_symlink():
        active.unlink()
    for template in templates:
        destination = units / template.name
        if owned_unit(destination):
            destination.unlink(missing_ok=True)
    releases = data / "releases"
    if releases.is_dir() and not releases.is_symlink():
        for entry in releases.iterdir():
            if (entry.is_dir() and not entry.is_symlink() and len(entry.name) == 16
                    and all(character in "0123456789abcdef" for character in entry.name)
                    and (entry / "launch.py").is_file()):
                shutil.rmtree(entry)


def main() -> None:
    parser = argparse.ArgumentParser(description="Instalar o agente Linux para o usuário atual")
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("--root", type=Path, help="instalar em diretório de ensaio, sem usar a sessão systemd")
    parser.add_argument("--system-user", help="gerar unidades de sistema para uma conta Linux existente")
    args = parser.parse_args()
    try:
        os.umask(0o077)
        home = Path.home()
        system_user = None
        if args.system_user:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", args.system_user):
                raise ValueError("Nome de conta Linux inválido.")
            try:
                system_user = pwd.getpwnam(args.system_user)
            except KeyError as error:
                raise ValueError("A conta do serviço precisa existir.") from error
            if system_user.pw_uid == 0:
                raise ValueError("O serviço precisa usar uma conta sem privilégios de root.")
            if args.root is None and os.geteuid() != 0:
                raise ValueError("A instalação de sistema exige um operador autorizado.")
            if args.root is not None and os.geteuid() not in (0, system_user.pw_uid):
                raise ValueError("No ensaio, use sua própria conta como --system-user.")
        elif os.geteuid() == 0 and args.root is None:
            raise ValueError("Para instalar como operador de sistema, informe --system-user.")
        if args.root:
            root = args.root.resolve()
            data, config, state = root / "data", root / "config", root / "state"
            units = root / "systemd/system" if system_user else config / "systemd/user"
        elif system_user:
            data, config, state = Path("/usr/local/lib"), Path("/etc"), Path("/var/lib")
            units = Path("/etc/systemd/system")
        else:
            data = base("XDG_DATA_HOME", home / ".local/share")
            config = base("XDG_CONFIG_HOME", home / ".config")
            state = base("XDG_STATE_HOME", home / ".local/state")
            units = config / "systemd/user"
        data, config, state = data / APP, config / APP, state / APP
        templates = sorted((SOURCE / "packaging" / "systemd").glob("monitor-de-rede*"))
        data.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (data / "install.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.action == "install":
                release = install(data, config, state, units, templates, system_user=system_user)
                print(f"Versão {release} instalada em {data}.")
            else:
                uninstall(data, units, templates)
                print(f"Instalação removida. Dados e configuração preservados em {state} e {config}.")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Instalador: {error}\n")


if __name__ == "__main__":
    main()
