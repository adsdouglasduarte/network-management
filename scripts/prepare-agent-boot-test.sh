#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  printf 'Execute com sudo no terminal local.\n' >&2
  exit 1
fi

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
account=monitor-rede
service=monitor-de-rede-probe.service
config=/etc/monitor-de-rede/agent.json
database=/var/lib/monitor-de-rede/agent.sqlite3

if [[ -e "$config" || -e "$database" ]] || systemctl is-active --quiet monitor-de-rede.target; then
  printf 'Já existe uma instalação ou configuração. O ensaio foi interrompido para preservá-la.\n' >&2
  exit 1
fi
if ! getent passwd "$account" >/dev/null; then
  useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$account"
fi
python3 "$repo/scripts/install-agent.py" install --system-user "$account"

device=$(cd /usr/local/lib/monitor-de-rede/current &&
  runuser -u "$account" -- python3 -E -m agent --db "$database" add Loopback 127.0.0.1)
python3 - "$config" "$device" <<'PY'
import json
import sys
from pathlib import Path

Path(sys.argv[1]).write_text(json.dumps({
    "device_ids": [sys.argv[2]], "protocol": "icmp", "interval_seconds": 5,
}, indent=2) + "\n")
PY

systemctl daemon-reload
systemctl start "$service"
for _ in {1..20}; do
  if runuser -u "$account" -- python3 - "$database" <<'PY'
import sqlite3
import sys

with sqlite3.connect(sys.argv[1]) as database:
    status, = database.execute("SELECT status FROM devices").fetchone()
sys.exit(status != "online")
PY
  then
    systemctl add-wants multi-user.target "$service"
    printf 'Sondagem local confirmada e habilitada para o próximo boot. Nenhum reinício foi agendado.\n'
    exit 0
  fi
  sleep 1
done

systemctl stop "$service"
printf 'A sondagem local não chegou a online. Veja: sudo journalctl -u %s -n 40\n' "$service" >&2
exit 1
