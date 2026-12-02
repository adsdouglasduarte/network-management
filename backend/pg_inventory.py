from datetime import datetime
from ipaddress import IPv4Address
from typing import Literal
from uuid import UUID

import psycopg
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .api import DeviceObservation, RequestError, invalid_credentials


class IdentityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: UUID
    mac: str = Field(pattern=r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")
    ip_address: IPv4Address
    state: Literal["confirmed", "unconfirmed", "conflict"]
    hostname: str | None = Field(max_length=253)
    updated_at: str

    @field_validator("updated_at")
    @classmethod
    def validate_utc(cls, value: str) -> str:
        DeviceObservation.validate_timestamp(value)
        datetime.fromisoformat(value)
        return value

    @field_validator("hostname")
    @classmethod
    def validate_hostname(cls, value: str | None) -> str | None:
        if value is not None:
            value.encode("utf-8")
            if any(ord(character) < 32 for character in value):
                raise ValueError("Nome de rede inválido.")
        return value


class IdentityBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identities: list[IdentityUpdate] = Field(min_length=1, max_length=50)


def ingest_identity(dsn, tenant, digest, batch: IdentityBatch):
    with psycopg.connect(dsn, connect_timeout=3) as connection:
        agent = connection.execute("SELECT * FROM monitor.lock_ingesting_agent(%s, %s)", (tenant, digest)).fetchone()
        if agent is None:
            raise invalid_credentials()
        site, agent_id = agent
        for item in batch.identities:
            key = (tenant, site, agent_id, item.device_id)
            current = connection.execute("""
                SELECT inventory_mac FROM monitor.devices
                WHERE tenant_id=%s AND site_id=%s AND agent_id=%s AND id=%s
            """, key).fetchone()
            if current is None:
                raise RequestError(404, "not_found", "Dispositivo fora do escopo ou inexistente")
            if current[0] is not None and current[0] != item.mac:
                raise RequestError(409, "identity_conflict", "O dispositivo já está vinculado a outro MAC.")
            connection.execute("""
                UPDATE monitor.devices
                SET inventory_mac=%s, inventory_state=%s, inventory_hostname=%s,
                    inventory_updated_at=%s::timestamptz,
                    ip_address=CASE WHEN %s='confirmed' THEN %s::inet ELSE ip_address END
                WHERE tenant_id=%s AND site_id=%s AND agent_id=%s AND id=%s
                    AND (inventory_updated_at IS NULL OR inventory_updated_at < %s::timestamptz)
            """, (item.mac, item.state, item.hostname, item.updated_at, item.state,
                  str(item.ip_address), *key, item.updated_at))
    return list(dict.fromkeys(item.device_id for item in batch.identities))
