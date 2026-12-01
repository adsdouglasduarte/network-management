import json
from datetime import datetime, timedelta
from time import monotonic, sleep

from .transport import RemoteAPI, post_json, require_token

AGENT_VERSION = "0.1.0"
HEARTBEAT_PATH = "/v1/agents/heartbeat"
MAX_RESPONSE_BYTES = 4096


def send_heartbeat(port: int, token: str, timeout: int, *, remote: RemoteAPI | None = None) -> dict:
    body = post_json(
        port, HEARTBEAT_PATH, {"agent_version": AGENT_VERSION}, token, timeout, MAX_RESPONSE_BYTES, remote=remote
    )
    if isinstance(body, dict):
        return body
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


def heartbeat_loop(port: int, token: str, timeout: int, interval: int, once: bool,
                   *, remote: RemoteAPI | None = None) -> bool:
    require_token(token)

    while True:
        started_at = monotonic()
        report = send_heartbeat(port, token, timeout, remote=remote)
        print(json.dumps(report), flush=True)
        success = report["result"] == "success"
        if once or (not success and not report["retryable"]):
            return success
        sleep(max(0, interval - (monotonic() - started_at)))
