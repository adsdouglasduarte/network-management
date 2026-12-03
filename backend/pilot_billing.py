"""One isolated Checkout Pro Orders trial for the local pilot."""

from contextlib import closing
from pathlib import Path
import re
import sqlite3
from threading import Lock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx

AMOUNT = "10.00"
ORDERS = "https://api.mercadopago.com/v1/orders"
IDENTITY = "https://api.mercadolibre.com/users/me"


class BillingError(RuntimeError):
    pass


class PilotBilling:
    def __init__(self, configuration: Path, database: Path):
        self.configuration = configuration
        self.database = database
        self.lock = Lock()

    def token(self):
        try:
            lines = self.configuration.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return None
        fields = dict(line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#"))
        if fields.get("MONITOR_BILLING_MODE", "").strip() != "sandbox":
            return None
        return fields.get("MERCADO_PAGO_TEST_ACCESS_TOKEN", "").strip().strip('"').strip("'") or None

    def status(self, *, create=False):
        token = self.token()
        if not token:
            return {"status": "unconfigured", "plan": None}
        if not self.lock.acquire(blocking=False):
            raise BillingError("Já existe uma consulta de faturamento em andamento.")
        try:
            with closing(sqlite3.connect(self.database)) as db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS trial (
                        id INTEGER PRIMARY KEY CHECK (id = 1), attempt TEXT NOT NULL, order_id TEXT
                    )
                """)
                row = db.execute("SELECT attempt, order_id FROM trial WHERE id=1").fetchone()
                if not row and not create:
                    return {"status": "ready", "plan": None, "amount": AMOUNT}
                if not row:
                    db.execute("INSERT OR IGNORE INTO trial VALUES (1, ?, NULL)", (str(uuid4()),))
                    db.commit()
                    row = db.execute("SELECT attempt, order_id FROM trial WHERE id=1").fetchone()
                attempt, order_id = row
                if not order_id and not create:
                    return {"status": "ready", "plan": None, "amount": AMOUNT}
                result = self.request_order(token, attempt, order_id)
                if not order_id:
                    db.execute("UPDATE trial SET order_id=? WHERE id=1", (result["order_id"],))
                    db.commit()
                return result
        finally:
            self.lock.release()

    @staticmethod
    def request_order(token, attempt, order_id):
        try:
            with httpx.Client(trust_env=False, follow_redirects=False, timeout=12,
                              headers={"Authorization": f"Bearer {token}"}) as client:
                if order_id:
                    response = client.get(f"{ORDERS}/{order_id}")
                else:
                    seller = client.get(IDENTITY)
                    if seller.status_code != 200 or "test_user" not in (seller.json().get("tags") or []):
                        raise BillingError("O Mercado Pago não confirmou uma conta vendedora de teste.")
                    response = client.post(ORDERS, headers={"X-Idempotency-Key": attempt}, json={
                        "type": "online", "processing_mode": "manual", "total_amount": AMOUNT,
                        "external_reference": f"monitor-piloto-{attempt}",
                        "items": [{"title": "Monitor de redes - teste sandbox", "unit_price": AMOUNT, "quantity": 1}],
                    })
                if response.status_code not in (200, 201):
                    raise BillingError(f"O Mercado Pago respondeu HTTP {response.status_code}.")
                data = response.json()
        except (httpx.RequestError, ValueError) as exc:
            raise BillingError("A comunicação com o Mercado Pago falhou. Você pode tentar novamente.") from exc

        identifier = data.get("id", "")
        if not re.fullmatch(r"ORDTST[A-Z0-9]{26}", identifier) or (order_id and identifier != order_id):
            raise BillingError("A resposta não confirmou uma Order de sandbox.")
        if data.get("currency") != "BRL" or data.get("total_amount") != AMOUNT:
            raise BillingError("A Order de teste não corresponde ao valor esperado.")
        checkout = data.get("checkout_url") or ""
        url = urlsplit(checkout)
        if (url.scheme != "https" or url.netloc != "www.mercadopago.com.br"
                or url.path != "/checkout/v1/redirect" or parse_qs(url.query).get("order_id") != [identifier]):
            checkout = None
        return {"status": data.get("status", "unknown"), "detail": data.get("status_detail"),
                "order_id": identifier, "checkout_url": checkout, "amount": AMOUNT,
                "paid": data.get("total_paid_amount"), "plan": None}
