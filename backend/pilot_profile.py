"""Private account preferences for the local pilot."""

import base64
import binascii
import json
import sqlite3
from contextlib import closing
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

Image = Annotated[str, StringConstraints(max_length=520_000)]


class PilotProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["default", "dark"] = "default"
    palette: Annotated[str, StringConstraints(
        pattern=r"^(#[0-9a-fA-F]{6}|blue|green|violet|teal|rose|orange|slate)$",
    )] = "blue"
    avatar: Image | None = None
    cover: Image | None = None

    @field_validator("avatar", "cover")
    @classmethod
    def validate_image(cls, value):
        if value is None:
            return value
        prefix = "data:image/jpeg;base64,"
        if not value.startswith(prefix):
            raise ValueError("Formato de imagem inválido.")
        try:
            image = base64.b64decode(value[len(prefix):], validate=True)
        except binascii.Error as exc:
            raise ValueError("Imagem inválida.") from exc
        if not image.startswith(b"\xff\xd8\xff") or not image.endswith(b"\xff\xd9"):
            raise ValueError("Imagem JPEG inválida.")
        return value


def account_profile(path, tenant, user, profile=None):
    key = (str(tenant), str(user))
    with closing(sqlite3.connect(path)) as database, database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS profiles (
                tenant TEXT NOT NULL, account TEXT NOT NULL, preferences TEXT NOT NULL,
                PRIMARY KEY (tenant, account)
            )
        """)
        if profile is not None:
            database.execute("""
                INSERT INTO profiles VALUES (?, ?, ?) ON CONFLICT (tenant, account)
                DO UPDATE SET preferences=excluded.preferences
            """, (*key, profile.model_dump_json()))
            return profile
        row = database.execute("SELECT preferences FROM profiles WHERE tenant=? AND account=?", key).fetchone()
        return PilotProfile.model_validate(json.loads(row[0])) if row else PilotProfile()
