"""Individual collaborator logins for the local pilot gateway."""

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from threading import BoundedSemaphore
from uuid import uuid4

import psycopg

from .pg_sessions import issue_session

MIN_PASSWORD_LENGTH = 8
TEMPORARY_PASSWORD = "12345678"


def validate_password(password):
    if not MIN_PASSWORD_LENGTH <= len(password) <= 128:
        raise ValueError("Use de 8 a 128 caracteres.")
    if password == TEMPORARY_PASSWORD:
        raise ValueError("Escolha uma senha diferente da senha temporária.")


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=64 * 1024**2)


class PilotAccounts:
    def __init__(self, dsn, tenant):
        self.dsn = dsn
        self.tenant = tenant
        self.password_checks = BoundedSemaphore(2)

    def authenticate(self, username, password):
        if not self.password_checks.acquire(timeout=3):
            raise RuntimeError("Muitas tentativas simultâneas.")
        try:
            return self._authenticate(username, password)
        finally:
            self.password_checks.release()

    def _authenticate(self, username, password):
        with psycopg.connect(self.dsn, connect_timeout=3) as connection:
            account = connection.execute("""
                SELECT p.user_id, p.salt, p.password_hash, p.must_change_password
                FROM monitor.pilot_collaborators p
                JOIN monitor.memberships m USING (tenant_id, user_id)
                WHERE p.tenant_id=%s AND p.username=%s AND m.role='technician' AND NOT p.revoked
                FOR UPDATE OF p
            """, (self.tenant, username)).fetchone()
            actual = password_hash(password, account[1] if account else b"\x00" * 16)
            if account is None or not secrets.compare_digest(actual, account[2]):
                return None
            user_id, _, _, must_change = account
            if must_change:
                return None, True
            now = datetime.now(timezone.utc)
            expires = now + timedelta(hours=8)
            _, token = issue_session(connection, self.tenant, user_id, expires)
        return token, False

    def list_collaborators(self):
        with psycopg.connect(self.dsn, connect_timeout=3) as connection:
            return [{"username": row[0], "revoked": row[1], "must_change_password": row[2]} for row in connection.execute("""
                SELECT username, revoked, must_change_password FROM monitor.pilot_collaborators WHERE tenant_id=%s ORDER BY username
            """, (self.tenant,))]

    def set_collaborator(self, username, password, *, create=False, temporary=False):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,31}", username) or username == "douglas":
            raise ValueError("Use de 3 a 32 caracteres minúsculos, números, ponto, hífen ou sublinhado.")
        if not temporary:
            validate_password(password)
        salt = secrets.token_bytes(16)
        digest = password_hash(password, salt)
        try:
            with psycopg.connect(self.dsn, connect_timeout=3) as connection:
                if create:
                    user_id = uuid4()
                    connection.execute("INSERT INTO monitor.users (id, email) VALUES (%s,%s)",
                                       (user_id, f"{user_id}@colaborador.piloto.invalid"))
                    connection.execute("INSERT INTO monitor.memberships VALUES (%s,%s,'technician')",
                                       (self.tenant, user_id))
                    connection.execute("""
                        INSERT INTO monitor.pilot_collaborators (tenant_id, user_id, username, salt, password_hash)
                        VALUES (%s,%s,%s,%s,%s)
                    """, (self.tenant, user_id, username, salt, digest))
                else:
                    row = connection.execute("""
                        UPDATE monitor.pilot_collaborators SET salt=%s, password_hash=%s, must_change_password=%s
                        WHERE tenant_id=%s AND username=%s RETURNING user_id
                    """, (salt, digest, temporary, self.tenant, username)).fetchone()
                    if row is None:
                        raise LookupError("Colaborador inexistente.")
                    self.revoke_sessions(connection, row[0])
        except psycopg.errors.UniqueViolation as exc:
            raise ValueError("Já existe um colaborador com esse usuário.") from exc


    def set_revoked(self, username, revoked):
        with psycopg.connect(self.dsn, connect_timeout=3) as connection:
            row = connection.execute("""
                UPDATE monitor.pilot_collaborators SET revoked=%s
                WHERE tenant_id=%s AND username=%s RETURNING user_id
            """, (revoked, self.tenant, username)).fetchone()
            if row is None:
                raise LookupError("Colaborador inexistente.")
            if revoked:
                self.revoke_sessions(connection, row[0])

    def revoke_sessions(self, connection, user_id):
        connection.execute("""
            UPDATE monitor.http_sessions SET revoked_at=statement_timestamp()
            WHERE tenant_id=%s AND user_id=%s AND revoked_at IS NULL
        """, (self.tenant, user_id))
