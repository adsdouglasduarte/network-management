import os
from datetime import datetime, timezone
from time import sleep
from uuid import UUID, uuid4

import psycopg
from psycopg.conninfo import make_conninfo

from .api import EventBatch
from .pg_agents import rotate_token
from .pg_ingestion import ingest_batch
from .pg_telegram import activate, deliver
from .storage import token_digest
from .telegram import TelegramDestination
from .telegram_check import main

TENANT = UUID(int=1)
SITE = UUID("20000000-0000-0000-0000-000000000001")


def run_trial(destination: TelegramDestination) -> tuple[int | None, int | None]:
    socket = os.environ.get("MONITOR_PG_TEST_SOCKET")
    password = os.environ.get("MONITOR_PG_TEST_PASSWORD_A")
    if not socket or not password:
        raise ValueError("Execute pelo ensaio descartável: bash backend/postgres/check-local.sh --telegram.")
    common = {"host": socket, "port": 5432, "dbname": "postgres"}
    admin = make_conninfo(user="monitor_test_admin", **common)
    service = make_conninfo(user="monitor_test_a", password=password, **common)
    agent, device = uuid4(), uuid4()
    try:
        with psycopg.connect(admin, connect_timeout=3) as connection:
            connection.execute("""
                INSERT INTO monitor.agents (tenant_id, site_id, id, token_digest)
                VALUES (%s, %s, %s, %s)
            """, (TENANT, SITE, agent, uuid4().hex * 2))
            connection.execute("""
                INSERT INTO monitor.devices (tenant_id, site_id, agent_id, id, name)
                VALUES (%s, %s, %s, %s, '[TESTE PostgreSQL] Equipamento fictício')
            """, (TENANT, SITE, agent, device))
            token = rotate_token(connection, TENANT, agent)
        digest = token_digest(token)
        with psycopg.connect(service, connect_timeout=3) as connection:
            activate(connection, TENANT, agent, destination)
            connection.execute("SELECT monitor.receive_agent_heartbeat(%s, %s, %s)", (TENANT, digest, "0.1.0"))

        message_ids = []
        for status in ("unavailable", "online"):
            batch = EventBatch.model_validate({"events": [{
                "device_id": str(device), "event_id": str(uuid4()), "type": "status_changed",
                "status": status, "observed_at": datetime.now(timezone.utc).isoformat(),
            }]})
            ingest_batch(service, TENANT, digest, batch)
            result = deliver(service, TENANT, agent, destination)
            if result is None or result.status != "sent":
                state = result.status if result else "no_delivery"
                raise ValueError(f"Entrega PostgreSQL: {state}. Confira o chat antes de repetir.")
            message_ids.append(result.message_id)
            if status == "unavailable":
                sleep(1)
        return message_ids[0], message_ids[1]
    except psycopg.Error as error:
        raise ValueError("Não foi possível concluir o ensaio PostgreSQL local.") from error


if __name__ == "__main__":
    main(run_trial)
