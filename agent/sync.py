import json
from pathlib import Path
from random import uniform
from time import sleep

from .storage import acknowledge_events, open_database, pending_batch
from .transport import post_json, require_token

MAX_RECEIPT_BYTES = 4096


def sync_batch(db: Path, port: int, token: str, timeout: int) -> dict:
    with open_database(db) as connection:
        events = pending_batch(connection)
    if not events:
        return {"result": "empty"}

    body = post_json(
        port, "/v1/agents/events", {"events": events}, token, timeout, MAX_RECEIPT_BYTES
    )
    if isinstance(body, dict):
        return body

    expected = {event["event_id"] for event in events}
    try:
        if len(body) > MAX_RECEIPT_BYTES:
            raise ValueError("Recibo excede o limite.")
        ids = json.loads(body.decode("utf-8"))["acknowledged_ids"]
        if not isinstance(ids, list) or len(ids) != len(expected) or set(ids) != expected:
            raise ValueError("Recibo não corresponde ao lote.")
    except (TypeError, KeyError, ValueError, RecursionError):
        return {"result": "error", "code": "invalid_receipt", "retryable": False}

    with open_database(db) as connection:
        acknowledge_events(connection, ids)
    return {"result": "success", "acknowledged": len(ids)}


def sync_events(
    db: Path, port: int, token: str, timeout: int, interval: int, once: bool
) -> bool:
    require_token(token)
    delay = 1
    while True:
        report = sync_batch(db, port, token, timeout)
        print(json.dumps(report), flush=True)
        result = report["result"]
        if result == "error":
            if once or not report["retryable"]:
                return False
            sleep(uniform(delay / 2, delay))
            delay = min(delay * 2, 60)
        else:
            delay = 1
            if result == "empty":
                if once:
                    return True
                sleep(interval)
