import json
from pathlib import Path
from random import uniform
from time import sleep

from .inventory import identity_batch
from .storage import (
    acknowledge_events, acknowledge_snapshots, open_database, pending_batch, pending_snapshots,
)
from .transport import RemoteAPI, post_json, require_token

MAX_RECEIPT_BYTES = 4096


def read_receipt(body: bytes) -> dict:
    if len(body) > MAX_RECEIPT_BYTES:
        raise ValueError("Recibo excede o limite.")
    receipt = json.loads(body.decode("utf-8"))
    if not isinstance(receipt, dict):
        raise ValueError("Recibo inválido.")
    return receipt


def receipt_ids(receipt: dict, field: str) -> set[str]:
    ids = receipt[field]
    if not isinstance(ids, list) or not all(isinstance(value, str) for value in ids):
        raise ValueError("Identificadores inválidos.")
    if len(set(ids)) != len(ids):
        raise ValueError("Identificadores repetidos.")
    return set(ids)


def invalid_receipt() -> dict:
    return {"result": "error", "code": "invalid_receipt", "retryable": False}


def sync_batch(db: Path, port: int, token: str, timeout: int, *, remote: RemoteAPI | None = None) -> dict:
    with open_database(db) as connection:
        events = pending_batch(connection)
    if not events:
        return {"result": "empty"}

    body = post_json(
        port, "/v1/agents/events", {"events": events}, token, timeout, MAX_RECEIPT_BYTES, remote=remote
    )
    if isinstance(body, dict):
        return body

    expected = {event["event_id"] for event in events}
    try:
        receipt = read_receipt(body)
        acknowledged = receipt_ids(receipt, "acknowledged_ids")
        expired = receipt_ids(receipt, "expired_ids") if "expired_ids" in receipt else set()
        if acknowledged != expected or not expired <= acknowledged:
            raise ValueError("Recibo não corresponde ao lote.")
    except (ValueError, KeyError, RecursionError):
        return invalid_receipt()

    with open_database(db) as connection:
        acknowledge_events(connection, sorted(expected))
    result = {"result": "success", "acknowledged": len(expected)}
    if expired:
        result["expired"] = len(expired)
    return result


def sync_snapshot_batch(db: Path, port: int, token: str, timeout: int, *, remote: RemoteAPI | None = None) -> dict:
    with open_database(db) as connection:
        snapshots = pending_snapshots(connection)
    if not snapshots:
        return {"result": "empty"}

    revisions = [(snapshot["device_id"], snapshot.pop("revision")) for snapshot in snapshots]
    body = post_json(
        port, "/v1/agents/snapshots", {"snapshots": snapshots}, token, timeout, MAX_RECEIPT_BYTES, remote=remote
    )
    if isinstance(body, dict):
        return body
    try:
        acknowledged = receipt_ids(read_receipt(body), "acknowledged_device_ids")
        if acknowledged != {device for device, _ in revisions}:
            raise ValueError("Recibo não corresponde ao lote.")
    except (ValueError, KeyError, RecursionError):
        return invalid_receipt()

    with open_database(db) as connection:
        acknowledge_snapshots(connection, revisions)
    return {"result": "success", "kind": "snapshots", "acknowledged": len(revisions)}


def sync_identity_batch(db: Path, port: int, token: str, timeout: int, *, remote: RemoteAPI | None = None) -> dict:
    with open_database(db) as connection:
        identities = identity_batch(connection)
    if not identities:
        return {"result": "empty"}
    revisions = [(item["device_id"], item.pop("revision")) for item in identities]
    body = post_json(
        port, "/v1/agents/inventory", {"identities": identities}, token, timeout, MAX_RECEIPT_BYTES, remote=remote
    )
    if isinstance(body, dict):
        return body
    try:
        if receipt_ids(read_receipt(body), "acknowledged_device_ids") != {device for device, _ in revisions}:
            return invalid_receipt()
    except (ValueError, KeyError, RecursionError):
        return invalid_receipt()
    with open_database(db) as connection:
        connection.executemany("""
            UPDATE monitored_identity SET pending = 0 WHERE device_id = ? AND revision = ?
        """, revisions)
    return {"result": "success", "kind": "inventory", "acknowledged": len(revisions)}


def sync_events(
    db: Path, port: int, token: str, timeout: int, interval: int, once: bool,
    *, remote: RemoteAPI | None = None,
) -> bool:
    require_token(token)
    delay = 1
    while True:
        report = sync_identity_batch(db, port, token, timeout, remote=remote)
        if report["result"] == "empty":
            report = sync_batch(db, port, token, timeout, remote=remote)
        if report["result"] == "empty":
            report = sync_snapshot_batch(db, port, token, timeout, remote=remote)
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
