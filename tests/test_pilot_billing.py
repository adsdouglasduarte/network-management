from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import httpx

from backend.pilot_billing import BillingError, PilotBilling


class PilotBillingTest(TestCase):
    def test_retries_same_attempt_and_preserves_complete_checkout_url(self):
        identifier = "ORDTST" + "A" * 26
        checkout = f"https://www.mercadopago.com.br/checkout/v1/redirect?order_id={identifier}&pref_id=preference"
        attempts = []

        def respond(request):
            if request.url.host == "api.mercadolibre.com":
                return httpx.Response(200, json={"tags": ["test_user"]})
            if request.method == "POST":
                attempts.append(request.headers["X-Idempotency-Key"])
                if len(attempts) == 1:
                    return httpx.Response(503)
            return httpx.Response(200, json={"id": identifier, "currency": "BRL", "total_amount": "10.00",
                                             "checkout_url": checkout, "status": "created"})

        with TemporaryDirectory() as folder:
            build = Path(folder)
            config = build / ".env.test"
            config.write_text("MONITOR_BILLING_MODE=sandbox\nMERCADO_PAGO_TEST_ACCESS_TOKEN=fake\n")
            billing = PilotBilling(config, build / "billing.sqlite3")
            original = httpx.Client
            with patch("backend.pilot_billing.httpx.Client",
                       side_effect=lambda **opts: original(transport=httpx.MockTransport(respond), **opts)):
                self.assertEqual(billing.status()["status"], "ready")
                with self.assertRaises(BillingError):
                    billing.status(create=True)
                self.assertEqual(billing.status(create=True)["checkout_url"], checkout)
                self.assertEqual(billing.status(create=True)["order_id"], identifier)
                self.assertEqual(len(attempts), 2)
                self.assertEqual(attempts[0], attempts[1])

    def test_non_test_identity_never_posts_order(self):
        def respond(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.host, "api.mercadolibre.com")
            return httpx.Response(200, json={"tags": []})

        original = httpx.Client
        with patch("backend.pilot_billing.httpx.Client",
                   side_effect=lambda **opts: original(transport=httpx.MockTransport(respond), **opts)):
            with self.assertRaisesRegex(BillingError, "conta vendedora de teste"):
                PilotBilling.request_order("fake", "attempt", None)
