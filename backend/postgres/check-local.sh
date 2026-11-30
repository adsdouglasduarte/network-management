#!/usr/bin/env bash
set -euo pipefail

schema_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
pg_bin=${MONITOR_PG_BIN:-/usr/lib/postgresql/16/bin}
trial_dir=$(mktemp -d /tmp/monitor-pg-test.XXXXXX)

cleanup() {
  if [[ -f "$trial_dir/data/postmaster.pid" ]]; then
    "$pg_bin/pg_ctl" -D "$trial_dir/data" -m fast -w stop >/dev/null
  fi
  rm -rf -- "$trial_dir"
}
trap cleanup EXIT

mkdir "$trial_dir/socket"
"$pg_bin/initdb" -D "$trial_dir/data" --no-locale --encoding=UTF8 \
  --auth-local=trust --auth-host=reject --username=monitor_test_admin >/dev/null
sed -i '1i local all monitor_test_a,monitor_test_b scram-sha-256' "$trial_dir/data/pg_hba.conf"
"$pg_bin/pg_ctl" -D "$trial_dir/data" -l "$trial_dir/postgres.log" -w \
  -o "-c listen_addresses= -k $trial_dir/socket" start >/dev/null
client=("$pg_bin/psql" -X -v ON_ERROR_STOP=1 -h "$trial_dir/socket" -p 5432)
"${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/schema.sql"
MONITOR_PG_TEST_PASSWORD_A=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
MONITOR_PG_TEST_PASSWORD_B=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
export MONITOR_PG_TEST_PASSWORD_A MONITOR_PG_TEST_PASSWORD_B
"${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/test_isolation.sql"

tenant_a=$(PGPASSWORD="$MONITOR_PG_TEST_PASSWORD_A" "${client[@]}" -U monitor_test_a -d postgres -Atc 'SELECT name FROM monitor.tenants')
tenant_b=$(PGPASSWORD="$MONITOR_PG_TEST_PASSWORD_B" "${client[@]}" -U monitor_test_b -d postgres -Atc 'SELECT name FROM monitor.tenants')
[[ $tenant_a == 'Empresa A' && $tenant_b == 'Empresa B' ]]
if PGPASSWORD="$MONITOR_PG_TEST_PASSWORD_A" "${client[@]}" -U monitor_test_b -d postgres -Atc 'SELECT 1' >/dev/null 2>&1; then
  printf 'A credencial da empresa A autenticou como empresa B.\n' >&2
  exit 1
fi
printf 'Logins SCRAM separados e rejeição de senha cruzada confirmados.\n'
