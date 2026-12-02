from django.conf import settings
from django.core.cache import cache
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_POST

from . import services
from .models import METHODS, Payment, PaymentNumber, SmsLog
from .parser import SENDER_MAP, parse_sms
from .security import device_auth, json_error, merchant_auth, read_json
from .webhooks import payment_payload


# ---------- মার্চেন্ট API (ক্লায়েন্টের সাইট থেকে কল হবে) ----------

@merchant_auth
def api_create(request):
    try:
        p = services.create_payment(request.merchant, request.data)
    except services.PaymentError as e:
        return json_error(str(e))
    return JsonResponse({"ok": True, "invoice_id": p.invoice_id, "payment_url": services.payment_url(p),
                         "expires_at": p.expires_at.isoformat()}, status=201)


@merchant_auth
def api_verify(request):
    p = Payment.objects.filter(merchant=request.merchant, invoice_id=str(request.data.get("invoice_id", ""))).first()
    if not p:
        return json_error("not found", 404)
    services.refresh_expiry(p)
    return JsonResponse({"ok": True, "payment": payment_payload(p)})


# ---------- কাস্টমার চেকআউট ----------

def _get_payment(invoice_id):
    p = get_object_or_404(Payment.objects.select_related("merchant"), invoice_id=invoice_id)
    return services.refresh_expiry(p)


def _state(p):
    return {
        "status": p.status,
        "note": p.note,
        "return_url": services.return_url(p) if p.status == Payment.PAID else None,
        "expires_at": p.expires_at.isoformat(),
    }


@require_GET
def checkout(request, invoice_id):
    p = _get_payment(invoice_id)
    numbers = {}
    for n in PaymentNumber.objects.filter(is_active=True).order_by("id"):
        numbers.setdefault(n.method, {"number": n.number, "type": n.get_account_type_display()})
    return render(request, "payments/checkout.html", {
        "p": p, "numbers": numbers, "methods": METHODS, "state": _state(p),
        "require_sender": settings.GATEWAY["REQUIRE_SENDER_NUMBER"],
    })


@require_GET
def checkout_status(request, invoice_id):
    p = _get_payment(invoice_id)
    services.try_match(p.pk)  # SMS দেরিতে এলেও ধরে ফেলবে
    p.refresh_from_db()
    return JsonResponse({"ok": True, **_state(p)})


@require_POST
def checkout_submit(request, invoice_id):
    ip = request.META.get("REMOTE_ADDR", "?")
    key = f"submit:{ip}"
    count = cache.get(key, 0)
    if count >= settings.GATEWAY["IP_SUBMIT_LIMIT"]:
        return json_error("অনেকবার চেষ্টা করা হয়েছে, কিছুক্ষণ পরে আবার দিন", 429)
    cache.set(key, count + 1, 600)

    p = _get_payment(invoice_id)
    data = read_json(request) or {}
    try:
        p = services.claim_trx(p, str(data.get("method", "")), str(data.get("trx_id", "")),
                               str(data.get("sender_number", "")))
    except services.PaymentError as e:
        return json_error(str(e))
    return JsonResponse({"ok": True, **_state(p)})


# ---------- ডিভাইস API (Flutter অ্যাপ) ----------

@device_auth
def device_sms(request):
    sender = str(request.data.get("sender", ""))[:30]
    body = str(request.data.get("body", ""))[:2000]
    if sender.strip().lower() not in SENDER_MAP:
        return JsonResponse({"ok": True, "ignored": True})  # অন্য কারও SMS সার্ভারে রাখি না

    parsed = parse_sms(sender, body)
    if not parsed:
        SmsLog.objects.create(device=request.device, sender=sender, raw=body, parsed=False)
        return JsonResponse({"ok": True, "parsed": False})

    method, amount, number, trx = parsed
    sms, created = SmsLog.objects.get_or_create(trx_id=trx, defaults=dict(
        device=request.device, sender=sender, raw=body, parsed=True,
        method=method, amount=amount, sender_number=number))
    matched = False
    if created:
        p = services.match_incoming_sms(sms)
        matched = bool(p and p.status in (Payment.PAID, Payment.REVIEW))
    return JsonResponse({"ok": True, "parsed": True, "duplicate": not created, "matched": matched})


@device_auth
def device_heartbeat(request):
    return JsonResponse({"ok": True, "server_time": __import__("time").time()})


@require_GET
def health(request):
    return JsonResponse({"ok": True})
