"""Download and atomically install a monthly DB-IP ASN Lite database."""

import argparse
from datetime import date
import gzip
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.request import Request, urlopen

import maxminddb

from .asn_database import database_path, read_asn

MAX_DATABASE_BYTES = 64 * 1024 * 1024


def copy_bounded(source, destination):
    total = 0
    while chunk := source.read(1024 * 1024):
        total += len(chunk)
        if total > MAX_DATABASE_BYTES:
            raise ValueError("O arquivo excedeu o limite de tamanho.")
        destination.write(chunk)


def update_database(path, month):
    url = f"https://download.db-ip.com/free/dbip-asn-lite-{month}.mmdb.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as folder, NamedTemporaryFile(dir=folder) as archive:
        with urlopen(Request(url, headers={"User-Agent": "Monitor-de-rede/1.0"}), timeout=30) as response:
            copy_bounded(response, archive)
        archive.seek(0)
        candidate = Path(folder) / "candidate.mmdb"
        with gzip.GzipFile(fileobj=archive) as unpacked, candidate.open("wb") as output:
            copy_bounded(unpacked, output)
            output.flush()
            os.fsync(output.fileno())
        with maxminddb.open_database(str(candidate)) as reader:
            if ("asn" not in reader.metadata().database_type.lower()
                    or not all(read_asn(reader, ip) for ip in ("1.1.1.1", "8.8.8.8"))):
                raise ValueError("A base baixada não contém registros ASN válidos.")
        candidate.chmod(0o644)
        candidate.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", default=date.today().strftime("%Y-%m"), help="mês no formato YYYY-MM")
    args = parser.parse_args()
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", args.month):
        parser.error("informe o mês no formato YYYY-MM")
    path = database_path()
    try:
        update_database(path, args.month)
    except (OSError, EOFError, ValueError, maxminddb.errors.InvalidDatabaseError) as exc:
        parser.exit(1, f"Atualização falhou. Base anterior preservada. {exc}\n")
    print(f"Base DB-IP ASN Lite {args.month} atualizada em {path}.")


if __name__ == "__main__":
    main()
