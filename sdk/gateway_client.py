"""ক্লায়েন্টের Python/Django সাইটে এই ফাইলটা কপি করলেই চলবে।

    from gateway_client import GatewayClient
    gw = GatewayClient("https://pay.yourdomain.com", API_KEY, API_SECRET)
    inv = gw.create_payment(order_ref="ORD-1001", amount=500, redirect_url="https://shop.com/thanks")
    return redirect(inv["payment_url"])

Webhook রিসিভ করতে (Django view):
    ok = gw.verify_webhook(request.body, request.headers.get("X-Gateway-Signature", ""))
    if not ok: return HttpResponse(status=400)
    event = json.loads(request.body); data = event["data"]   # data["status"] == "paid"
    # ... অর্ডার paid করুন (idempotent রাখুন) ...
    return HttpResponse("ok")
"""
import hashlib
import hmac
import json
import time

import requests


class GatewayClient:
    def __init__(self, base_url, api_key, api_secret, timeout=15):
        self.base, self.key, self.secret, self.timeout = base_url.rstrip("/"), api_key, api_secret, timeout

    def _post(self, path, payload):
        body = json.dumps(payload, separators=(",", ":"))
        sig = hmac.new(self.secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        r = requests.post(self.base + path, data=body, timeout=self.timeout,
                          headers={"Content-Type": "application/json", "X-API-Key": self.key, "X-Signature": sig})
        r.raise_for_status()
        return r.json()

    def create_payment(self, order_ref, amount, redirect_url="", customer_name="", metadata=None):
        return self._post("/api/v1/payments/create", {
            "order_ref": order_ref, "amount": str(amount), "redirect_url": redirect_url,
            "customer_name": customer_name, "metadata": metadata or {}})

    def verify_payment(self, invoice_id):
        """সবসময় redirect-এর পর এটা দিয়ে যাচাই করুন, URL-এর status ভরসা করবেন না।"""
        return self._post("/api/v1/payments/verify", {"invoice_id": invoice_id})["payment"]

    def verify_webhook(self, raw_body: bytes, header: str, tolerance=300) -> bool:
        try:
            parts = dict(p.split("=", 1) for p in header.split(","))
            ts, v1 = parts["t"], parts["v1"]
        except (ValueError, KeyError):
            return False
        if abs(time.time() - int(ts)) > tolerance:
            return False
        msg = f"{ts}.{raw_body.decode()}".encode()
        expected = hmac.new(self.secret.encode(), msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, v1)
