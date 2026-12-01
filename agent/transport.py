import http.client
import json
import re
import ssl
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path


@dataclass(frozen=True)
class RemoteAPI:
    host: str
    context: ssl.SSLContext

    @classmethod
    def from_settings(cls, host: str | None, ca_file: Path | None):
        if host is None:
            if ca_file is not None:
                raise ValueError("--ca-file exige --api-host.")
            return None
        try:
            address = ip_address(host)
        except ValueError:
            labels = host.removesuffix(".").split(".")
            pattern = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
            if len(host) > 253 or not all(re.fullmatch(pattern, label) for label in labels):
                raise ValueError("Informe somente o host da API, sem esquema, porta ou caminho.") from None
        else:
            if getattr(address, "scope_id", None) is not None:
                raise ValueError("Informe o IPv6 sem zona de interface.")
        context = ssl.create_default_context(cafile=str(ca_file) if ca_file else None)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        return cls(host, context)


def require_token(token: str) -> None:
    if not re.fullmatch(r"(?:agent\.[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.)?[A-Za-z0-9_-]{43}", token):
        raise ValueError("Defina MONITOR_AGENT_TOKEN com o token provisionado pelo backend.")


def post_json(
    port: int, path: str, payload: dict, token: str, timeout: int, max_response_bytes: int,
    *, remote: RemoteAPI | None = None,
) -> bytes | dict:
    connection = (
        http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        if remote is None else
        http.client.HTTPSConnection(remote.host, port, timeout=timeout, context=remote.context)
    )
    try:
        connection.request(
            "POST",
            path,
            body=json.dumps(payload),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            return {
                "result": "error",
                "code": "http_error",
                "status": response.status,
                "retryable": response.status in (408, 429) or 500 <= response.status < 600,
            }
        body = response.read(max_response_bytes + 1)
    except ssl.SSLCertVerificationError:
        return {"result": "error", "code": "tls_certificate_error", "retryable": False}
    except ssl.SSLError:
        return {"result": "error", "code": "tls_error", "retryable": False}
    except (OSError, http.client.HTTPException):
        return {"result": "error", "code": "connection_error", "retryable": True}
    finally:
        connection.close()
    return body

