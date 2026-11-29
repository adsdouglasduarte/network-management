import http.client
import json
import re


def require_token(token: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise ValueError("Defina MONITOR_AGENT_TOKEN com o token provisionado pelo backend.")


def post_json(
    port: int, path: str, payload: dict, token: str, timeout: int, max_response_bytes: int
) -> bytes | dict:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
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
    except (OSError, http.client.HTTPException):
        return {"result": "error", "code": "connection_error", "retryable": True}
    finally:
        connection.close()
    return body

