import http.client
import json
import re
from datetime import datetime, timedelta
from time import monotonic, sleep

AGENT_VERSION = "0.1.0"
HEARTBEAT_PATH = "/v1/agents/heartbeat"
MAX_RESPONSE_BYTES = 4096


def send_heartbeat(port: int, token: str, timeout: int) -> dict:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request(
            "POST",
            HEARTBEAT_PATH,
            body=json.dumps({"agent_version": AGENT_VERSION}),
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
        body = response.read(MAX_RESPONSE_BYTES + 1)
    except (OSError, http.client.HTTPException):
        return {"result": "error", "code": "connection_error", "retryable": True}
    finally:
        connection.close()

    try:
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError("Resposta acima do limite.")
        receipt = json.loads(body.decode("utf-8"))
        timestamp = receipt["received_at"]
        if datetime.fromisoformat(timestamp).utcoffset() != timedelta(0):
            raise ValueError("Horário fora de UTC.")
    except (TypeError, KeyError, ValueError, RecursionError):
        return {"result": "error", "code": "invalid_receipt", "retryable": False}
    return {"result": "success", "received_at": timestamp}


def heartbeat_loop(port: int, token: str, timeout: int, interval: int, once: bool) -> bool:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise ValueError("Defina MONITOR_AGENT_TOKEN com o token provisionado pelo backend.")

    while True:
        started_at = monotonic()
        report = send_heartbeat(port, token, timeout)
        print(json.dumps(report), flush=True)
        success = report["result"] == "success"
        if once or (not success and not report["retryable"]):
            return success
        sleep(max(0, interval - (monotonic() - started_at)))
