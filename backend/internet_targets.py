from ipaddress import IPv4Address

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agent.url_check import parse_target


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    destination: str = Field(min_length=1, max_length=512)

    @field_validator("destination")
    @classmethod
    def public_destination(cls, value):
        _, host, _, _, _ = parse_target(value)
        try:
            address = IPv4Address(host)
        except ValueError:
            return value
        if not address.is_global or address.is_multicast:
            raise ValueError("Use um IPv4 público.")
        return value


class TargetList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    targets: list[Target] = Field(max_length=2)


def load_targets(connection, tenant, site):
    row = connection.execute("""
        SELECT targets FROM monitor.internet_targets WHERE tenant_id=%s AND site_id=%s
    """, (tenant, site)).fetchone()
    return row["targets"] if isinstance(row, dict) else row[0] if row else []
