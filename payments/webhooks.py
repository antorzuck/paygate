import json
import threading
import time
from datetime import timedelta

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Payment, WebhookDelivery
from .security import sign


def payment_payload(p: Payment) -> dict:
    return {
        "invoice_id": p.invoice_id,
        "order_ref": p.order_ref,
        "status": p.status,
        "amount": str(p.amount),
        "paid_amount": str(p.paid_amount) if p.paid_amount is not None else None,
        "method": p.method,
        "trx_id": p.trx_id,
        "sender_number": p.sender_number,
        "paid_at": p.paid_at.isoformat() if p.paid_at else None,
        "metadata": p.metadata,
    }


def enqueue(payment_id: int):
    """paid হওয়ার পর কল করুন (transaction.on_commit-এর ভেতরে)।"""
    delivery, created = WebhookDelivery.objects.get_or_create(payment_id=payment_id, event="payment.paid")
    if not created:
        return
    if settings.GATEWAY["WEBHOOK_ASYNC"]:
        threading.Thread(target=deliver, args=(delivery.pk,), daemon=True).start()
    else:
        deliver(delivery.pk)


def deliver(delivery_id: int):
    cfg = settings.GATEWAY
    with transaction.atomic():
        d = (WebhookDelivery.objects.select_for_update()
             .select_related("payment__merchant").filter(pk=delivery_id, status=WebhookDelivery.PENDING).first())
        if not d:
            return
        merchant = d.payment.merchant
        if not merchant.webhook_url:
            d.status, d.last_error = WebhookDelivery.FAILED, "merchant-এর webhook_url নেই"
            d.save()
            return
        body = json.dumps({"event": d.event, "data": payment_payload(d.payment)}, separators=(",", ":"))
        ts = str(int(time.time()))
        headers = {
            "Content-Type": "application/json",
            "X-Gateway-Signature": f"t={ts},v1={sign(merchant.api_secret, f'{ts}.{body}')}",
        }
        d.attempts += 1
        try:
            r = requests.post(merchant.webhook_url, data=body, headers=headers, timeout=10)
            if 200 <= r.status_code < 300:
                d.status, d.last_error = WebhookDelivery.DELIVERED, ""
            else:
                d.last_error = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            d.last_error = str(e)[:300]

        if d.status != WebhookDelivery.DELIVERED:
            if d.attempts >= cfg["WEBHOOK_MAX_ATTEMPTS"]:
                d.status = WebhookDelivery.FAILED
            else:
                backoff = cfg["WEBHOOK_BACKOFF_MINUTES"]
                d.next_attempt_at = timezone.now() + timedelta(minutes=backoff[min(d.attempts - 1, len(backoff) - 1)])
        d.save()


def process_due():
    ids = list(WebhookDelivery.objects.filter(
        status=WebhookDelivery.PENDING, next_attempt_at__lte=timezone.now()).values_list("pk", flat=True))
    for pk in ids:
        deliver(pk)
    return len(ids)
