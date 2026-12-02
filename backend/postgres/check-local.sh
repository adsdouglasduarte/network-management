#!/usr/bin/env bash
set -euo pipefail

schema_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
pg_bin=${MONITOR_PG_BIN:-/usr/lib/postgresql/16/bin}
trial_dir=$(mktemp -d /tmp/monitor-pg-test.XXXXXX)

cleanup() {
  if [[ -f "$trial_dir/restore/postmaster.pid" ]]; then
    "$pg_bin/pg_ctl" -D "$trial_dir/restore" -m fast -w stop >/dev/null
  fi
  if [[ -f "$trial_dir/data/postmaster.pid" ]]; then
    "$pg_bin/pg_ctl" -D "$trial_dir/data" -m fast -w stop >/dev/null
  fi
  rm -rf -- "$trial_dir"
}
trap cleanup EXIT

if [[ "${1:-}" == --telegram && ! -x "$pg_bin/initdb" ]]; then
  (
    cd -- "$trial_dir"
    apt-get download postgresql-16 postgresql-client-16
    for package in ./*.deb; do dpkg-deb -x "$package" extracted; done
  )
  pg_bin="$trial_dir/extracted/usr/lib/postgresql/16/bin"
fi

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

if [[ "${1:-}" == --http || "${1:-}" == --operations || "${1:-}" == --pilot || "${1:-}" == --telegram ]]; then
  "${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/agent_heartbeat.sql"
  "${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/agent_ingestion.sql"
  "${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/event_receipts.sql"
  "${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/http_sessions.sql"
  "${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/operations.sql"
  "${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/telegram_rebind.sql"
  "${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/device_identity.sql"
  test_pattern='test_http*.py'
  if [[ "${1:-}" == --pilot ]]; then
    test_pattern='test_pilot.py'
  fi
  (
    cd -- "$schema_dir/../.."
    export MONITOR_PG_TEST_SOCKET="$trial_dir/socket"
    if [[ "${1:-}" == --telegram ]]; then
      "${MONITOR_PG_PYTHON:-.venv/bin/python}" -m backend.pg_telegram_check "${@:2}"
    else
      "${MONITOR_PG_PYTHON:-.venv/bin/python}" -m unittest discover -s backend/postgres -p "$test_pattern" -v
    fi
  )
fi

if [[ "${1:-}" == --migration ]]; then
  "${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/agent_ingestion.sql"
  "${client[@]}" -U monitor_test_admin -d postgres -q -f "$schema_dir/event_receipts.sql"
  (
    cd -- "$schema_dir/../.."
    MONITOR_PG_TEST_SOCKET="$trial_dir/socket" \
      "${MONITOR_PG_PYTHON:-.venv/bin/python}" -m unittest discover -s backend/postgres -p test_migration.py -v
  )
fi

if [[ "${1:-}" == --operations ]]; then
  mkdir "$trial_dir/restore-socket"
  "$pg_bin/initdb" -D "$trial_dir/restore" --no-locale --encoding=UTF8 \
    --auth-local=trust --auth-host=reject --username=monitor_test_admin >/dev/null
  sed -i '1i local all monitor_test_a,monitor_test_b scram-sha-256' "$trial_dir/restore/pg_hba.conf"
  "$pg_bin/pg_ctl" -D "$trial_dir/restore" -l "$trial_dir/restore.log" -w \
    -o "-c listen_addresses= -k $trial_dir/restore-socket" start >/dev/null
  restore_client=("$pg_bin/psql" -X -v ON_ERROR_STOP=1 -h "$trial_dir/restore-socket" -p 5432)
  "$pg_bin/pg_dumpall" -w -h "$trial_dir/socket" -U monitor_test_admin \
    --roles-only --no-role-passwords --file="$trial_dir/roles.sql"
  sed '/^CREATE ROLE monitor_test_admin;$/d' "$trial_dir/roles.sql" |
    "${restore_client[@]}" -U monitor_test_admin -d postgres -q
  "${restore_client[@]}" -U monitor_test_admin -d postgres -q <<'SQL'
\getenv password_a MONITOR_PG_TEST_PASSWORD_A
\getenv password_b MONITOR_PG_TEST_PASSWORD_B
ALTER ROLE monitor_test_a PASSWORD :'password_a';
ALTER ROLE monitor_test_b PASSWORD :'password_b';
SQL
  "$pg_bin/pg_dump" -w -h "$trial_dir/socket" -U monitor_test_admin -d postgres \
    --format=custom --file="$trial_dir/monitor.dump"
  "${restore_client[@]}" -U monitor_test_admin -d postgres -q -c 'CREATE DATABASE monitor_restored'
  "$pg_bin/pg_restore" -w -h "$trial_dir/restore-socket" -U monitor_test_admin -d monitor_restored \
    --exit-on-error "$trial_dir/monitor.dump"
  read_query="
    SELECT 'device_events', count(*), md5(COALESCE(string_agg(row_to_json(t)::text, '' ORDER BY tenant_id, agent_id, event_id), '')) FROM monitor.device_events t
    UNION ALL SELECT 'device_snapshots', count(*), md5(COALESCE(string_agg(row_to_json(t)::text, '' ORDER BY tenant_id, device_id), '')) FROM monitor.device_snapshots t
    UNION ALL SELECT 'audit_log', count(*), md5(COALESCE(string_agg(row_to_json(t)::text, '' ORDER BY id), '')) FROM monitor.audit_log t
    UNION ALL SELECT 'alerts', count(*), md5(COALESCE(string_agg(row_to_json(t)::text, '' ORDER BY tenant_id, agent_id, event_id), '')) FROM monitor.alerts t
    UNION ALL SELECT 'expired_receipts', count(*), md5(COALESCE(string_agg(row_to_json(t)::text, '' ORDER BY tenant_id, agent_id, event_id), '')) FROM monitor.expired_event_receipts t
    UNION ALL SELECT 'http_sessions', count(*), md5(COALESCE(string_agg(row_to_json(t)::text, '' ORDER BY id), '')) FROM monitor.http_sessions t
    UNION ALL SELECT 'telegram_delivery', count(*), md5(COALESCE(string_agg(row_to_json(t)::text, '' ORDER BY tenant_id, agent_id, event_id), '')) FROM monitor.telegram_delivery t;"
  source=$("${client[@]}" -U monitor_test_admin -d postgres -Atc "$read_query")
  restored=$("${restore_client[@]}" -U monitor_test_admin -d monitor_restored -Atc "$read_query")
  [[ "$source" == "$restored" ]]
  restored_a=$(PGPASSWORD="$MONITOR_PG_TEST_PASSWORD_A" "${restore_client[@]}" -U monitor_test_a -d monitor_restored -Atc 'SELECT name FROM monitor.tenants')
  restored_b=$(PGPASSWORD="$MONITOR_PG_TEST_PASSWORD_B" "${restore_client[@]}" -U monitor_test_b -d monitor_restored -Atc 'SELECT name FROM monitor.tenants')
  [[ "$restored_a" == 'Empresa A' && "$restored_b" == 'Empresa B' ]]
  printf 'Backup restaurado e conciliado; isolamento preservado.\n'
fi
