import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest import mock

from django.test import Client, TestCase, override_settings

from . import services
from .models import Device, Merchant, Payment, PaymentNumber, SmsLog, WebhookDelivery
from .parser import parse_sms

BKASH = "You have received Tk 500.00 from 01712345678. Fee Tk 0.00. Balance Tk 1,500.00. TrxID 9K3L2M1ZXQ at 02/12/2026 14:30"
NAGAD = "Money Received.\nAmount: Tk 1,250.50\nSender: 01812345678\nRef: N/A\nTxnID: 72ABCDEF12\nBalance: Tk 3,000.00\n02/12/2026 14:30"
ROCKET = "Tk500.00 received from A/C: 017123456789. Fee Tk0.00. Balance Tk 900.00. TxnId: 3612345678 Date:02/12/2026 14:30"


def post_json(client, url, payload, headers=None):
    return client.post(url, data=json.dumps(payload), content_type="application/json", **(headers or {}))


@override_settings(GATEWAY={
    "PAYMENT_EXPIRY_MINUTES": 30, "MAX_TRX_ATTEMPTS": 5, "IP_SUBMIT_LIMIT": 100, "REQUIRE_SENDER_NUMBER": True,
    "MANUAL_REVIEW_ABOVE": 0, "MAX_AMOUNT": 500000, "DEVICE_TIMESTAMP_TOLERANCE": 600, "DEVICE_OFFLINE_AFTER": 180,
    "WEBHOOK_MAX_ATTEMPTS": 3, "WEBHOOK_BACKOFF_MINUTES": [1, 5], "WEBHOOK_ASYNC": False})
class GatewayTests(TestCase):
    def setUp(self):
        self.c = Client()
        self.m = Merchant.objects.create(name="Shop", webhook_url="http://shop.test/hook")
        self.d = Device.objects.create(name="Phone")
        PaymentNumber.objects.create(method="bkash", number="01700000001")

    # --- helpers
    def create(self, amount="500", order="ORD1"):
        body = json.dumps({"order_ref": order, "amount": amount, "redirect_url": "https://shop.test/thanks"})
        sig = hmac.new(self.m.api_secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        r = self.c.post("/api/v1/payments/create", data=body, content_type="application/json",
                        HTTP_X_API_KEY=self.m.api_key, HTTP_X_SIGNATURE=sig)
        return r

    def sms(self, sender, text, secret=None, ts=None):
        body = json.dumps({"sender": sender, "body": text})
        ts = ts or str(int(time.time()))
        sig = hmac.new((secret or self.d.secret).encode(), f"{ts}.{body}".encode(), hashlib.sha256).hexdigest()
        return self.c.post("/api/device/sms", data=body, content_type="application/json",
                           HTTP_X_DEVICE_TOKEN=self.d.token, HTTP_X_TIMESTAMP=ts, HTTP_X_SIGNATURE=sig)

    def submit(self, inv, trx="9K3L2M1ZXQ", num="01712345678", method="bkash"):
        return post_json(self.c, f"/pay/{inv}/submit/", {"method": method, "trx_id": trx, "sender_number": num})

    # --- parser
    def test_parser_samples(self):
        self.assertEqual(parse_sms("bKash", BKASH), ("bkash", Decimal("500.00"), "01712345678", "9K3L2M1ZXQ"))
        self.assertEqual(parse_sms("NAGAD", NAGAD), ("nagad", Decimal("1250.50"), "01812345678", "72ABCDEF12"))
        r = parse_sms("16216", ROCKET)
        self.assertEqual((r[0], r[1], r[3]), ("rocket", Decimal("500.00"), "3612345678"))
        self.assertIsNone(parse_sms("SomeoneElse", BKASH))
        self.assertIsNone(parse_sms("bKash", "You have sent Tk 500 to 0171. TrxID ABC12345"))

    # --- API auth
    def test_create_requires_valid_signature(self):
        r = self.c.post("/api/v1/payments/create", data="{}", content_type="application/json",
                        HTTP_X_API_KEY=self.m.api_key, HTTP_X_SIGNATURE="bad")
        self.assertEqual(r.status_code, 401)

    def test_create_is_idempotent(self):
        a, b = self.create().json(), self.create().json()
        self.assertEqual(a["invoice_id"], b["invoice_id"])

    # --- flows
    def test_trx_first_then_sms(self):
        inv = self.create().json()["invoice_id"]
        r = self.submit(inv).json()
        self.assertEqual(r["status"], "pending")
        self.assertTrue(self.sms("bKash", BKASH).json()["matched"])
        p = Payment.objects.get(invoice_id=inv)
        self.assertEqual(p.status, "paid")
        self.assertEqual(self.c.get(f"/pay/{inv}/status/").json()["status"], "paid")

    def test_sms_first_then_trx(self):
        inv = self.create().json()["invoice_id"]
        self.assertFalse(self.sms("bKash", BKASH).json()["matched"])
        self.assertEqual(self.submit(inv).json()["status"], "paid")

    def test_underpaid_stays_pending(self):
        inv = self.create("800").json()["invoice_id"]
        self.sms("bKash", BKASH)
        r = self.submit(inv).json()
        self.assertEqual(r["status"], "pending")
        self.assertIn("কম", r["note"])

    def test_wrong_sender_number_rejected(self):
        inv = self.create().json()["invoice_id"]
        self.sms("bKash", BKASH)
        r = self.submit(inv, num="01999999999").json()
        self.assertEqual(r["status"], "pending")

    def test_trx_cannot_be_reused(self):
        i1 = self.create(order="A").json()["invoice_id"]
        i2 = self.create(order="B").json()["invoice_id"]
        self.sms("bKash", BKASH)
        self.assertEqual(self.submit(i1).json()["status"], "paid")
        r = self.submit(i2)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Payment.objects.get(invoice_id=i2).status, "pending")

    def test_method_mismatch(self):
        inv = self.create().json()["invoice_id"]
        self.sms("bKash", BKASH)
        self.assertEqual(self.submit(inv, method="nagad").json()["status"], "pending")

    def test_duplicate_sms_ignored(self):
        self.sms("bKash", BKASH)
        r = self.sms("bKash", BKASH).json()
        self.assertTrue(r["duplicate"])
        self.assertEqual(SmsLog.objects.count(), 1)

    def test_unknown_sender_not_stored(self):
        self.assertTrue(self.sms("Friend", "hello").json()["ignored"])
        self.assertEqual(SmsLog.objects.count(), 0)

    def test_device_signature_and_timestamp(self):
        self.assertEqual(self.sms("bKash", BKASH, secret="wrong").status_code, 401)
        self.assertEqual(self.sms("bKash", BKASH, ts=str(int(time.time()) - 5000)).status_code, 401)

    def test_attempt_limit(self):
        inv = self.create().json()["invoice_id"]
        for i in range(5):
            self.submit(inv, trx=f"TRXAAAA{i}")
        self.assertEqual(self.submit(inv, trx="TRXAAAA9").status_code, 400)

    def test_expired(self):
        inv = self.create().json()["invoice_id"]
        Payment.objects.filter(invoice_id=inv).update(expires_at="2000-01-01T00:00:00Z")
        self.sms("bKash", BKASH)
        self.assertEqual(self.submit(inv).json()["status"], "expired")

    @override_settings(GATEWAY={**__import__("django.conf", fromlist=["settings"]).settings.GATEWAY, "MANUAL_REVIEW_ABOVE": 400})
    def test_manual_review(self):
        inv = self.create().json()["invoice_id"]
        self.sms("bKash", BKASH)
        self.assertEqual(self.submit(inv).json()["status"], "review")
        self.assertEqual(WebhookDelivery.objects.count(), 0)
        services.approve_manually(Payment.objects.get(invoice_id=inv))
        self.assertEqual(Payment.objects.get(invoice_id=inv).status, "paid")

    # --- webhook
    def test_webhook_signed_and_sent_once(self):
        inv = self.create().json()["invoice_id"]
        self.sms("bKash", BKASH)
        with mock.patch("payments.webhooks.requests.post") as post, self.captureOnCommitCallbacks(execute=True):
            post.return_value.status_code = 200
            self.submit(inv)
        self.assertEqual(post.call_count, 1)
        kw = post.call_args.kwargs
        header = kw["headers"]["X-Gateway-Signature"]
        parts = dict(x.split("=", 1) for x in header.split(","))
        expected = hmac.new(self.m.api_secret.encode(), f"{parts['t']}.{kw['data']}".encode(), hashlib.sha256).hexdigest()
        self.assertEqual(parts["v1"], expected)
        self.assertEqual(json.loads(kw["data"])["data"]["status"], "paid")
        self.assertEqual(WebhookDelivery.objects.get().status, "delivered")

    def test_webhook_retries_then_fails(self):
        from .webhooks import deliver
        inv = self.create().json()["invoice_id"]
        self.sms("bKash", BKASH)
        with mock.patch("payments.webhooks.requests.post") as post:
            post.return_value.status_code = 500
            with self.captureOnCommitCallbacks(execute=True):
                self.submit(inv)
            d = WebhookDelivery.objects.get()
            self.assertEqual((d.status, d.attempts), ("pending", 1))
            deliver(d.pk)
            deliver(d.pk)
        d.refresh_from_db()
        self.assertEqual((d.status, d.attempts), ("failed", 3))

    def test_checkout_page_renders(self):
        inv = self.create().json()["invoice_id"]
        r = self.c.get(f"/pay/{inv}/")
        self.assertContains(r, "01700000001")
        self.assertContains(r, "৳500")
