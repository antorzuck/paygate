from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import webhooks
from .models import METHODS, Payment, SmsLog
from .parser import normalize_number


class PaymentError(Exception):
    pass


def create_payment(merchant, data: dict) -> Payment:
    order_ref = str(data.get("order_ref", "")).strip()
    if not order_ref:
        raise PaymentError("order_ref আবশ্যক")
    try:
        amount = Decimal(str(data.get("amount"))).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError):
        raise PaymentError("amount সঠিক নয়")
    if amount <= 0 or amount > settings.GATEWAY["MAX_AMOUNT"]:
        raise PaymentError("amount সীমার বাইরে")
    redirect_url = str(data.get("redirect_url", "")).strip()
    if redirect_url and not redirect_url.startswith(("http://", "https://")):
        raise PaymentError("redirect_url সঠিক নয়")
    metadata = data.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise PaymentError("metadata অবজেক্ট হতে হবে")

    # একই order_ref আর amount-এ pending থাকলে সেটাই ফেরত (idempotent)
    existing = Payment.objects.filter(merchant=merchant, order_ref=order_ref, amount=amount,
                                      status=Payment.PENDING, expires_at__gt=timezone.now()).first()
    if existing:
        return existing
    return Payment.objects.create(
        merchant=merchant, order_ref=order_ref, amount=amount, redirect_url=redirect_url,
        customer_name=str(data.get("customer_name", ""))[:100], metadata=metadata)


def payment_url(p: Payment) -> str:
    return f"{settings.SITE_URL}/pay/{p.invoice_id}/"


def return_url(p: Payment):
    if not p.redirect_url:
        return None
    sep = "&" if "?" in p.redirect_url else "?"
    return p.redirect_url + sep + urlencode({"invoice_id": p.invoice_id, "order_ref": p.order_ref, "status": p.status})


def refresh_expiry(p: Payment) -> Payment:
    if p.is_expired:
        p.status = Payment.EXPIRED
        p.save(update_fields=["status"])
    return p


def _finalize(p: Payment, sms: SmsLog | None, manual=False):
    p.paid_at = timezone.now()
    if sms:
        p.paid_amount, p.sender_number = sms.amount, sms.sender_number or p.sender_number
    review_limit = settings.GATEWAY["MANUAL_REVIEW_ABOVE"]
    if not manual and review_limit and p.amount >= review_limit:
        p.status, p.note = Payment.REVIEW, "বড় অ্যামাউন্ট: অ্যাডমিন যাচাই দরকার"
        p.save()
        return p
    p.status, p.note = Payment.PAID, ("ম্যানুয়ালি অনুমোদিত" if manual else "")
    p.save()
    pk = p.pk
    transaction.on_commit(lambda: webhooks.enqueue(pk))
    return p


@transaction.atomic
def try_match(payment_id: int) -> Payment:
    p = Payment.objects.select_for_update().get(pk=payment_id)
    if p.status != Payment.PENDING or not p.trx_id:
        return p
    if p.is_expired:
        p.status = Payment.EXPIRED
        p.save(update_fields=["status"])
        return p
    sms = SmsLog.objects.select_for_update().filter(
        trx_id=p.trx_id, method=p.method, used=False, parsed=True).first()
    if not sms:
        return p
    if settings.GATEWAY["REQUIRE_SENDER_NUMBER"] and sms.sender_number and p.sender_number \
            and normalize_number(sms.sender_number) != normalize_number(p.sender_number):
        p.note = "সেন্ডার নাম্বার মেলেনি"
        p.save(update_fields=["note"])
        return p
    if sms.amount < p.amount:
        p.note = f"কম পাঠানো হয়েছে: {sms.amount} (প্রয়োজন {p.amount})"
        p.save(update_fields=["note"])
        return p
    sms.used, sms.payment = True, p
    sms.save(update_fields=["used", "payment"])
    return _finalize(p, sms)


def claim_trx(payment: Payment, method: str, trx_id: str, sender_number: str) -> Payment:
    """কাস্টমারের দেওয়া TrxID রেকর্ড করে ম্যাচ চেষ্টা করে।"""
    cfg = settings.GATEWAY
    if method not in dict(METHODS):
        raise PaymentError("পেমেন্ট মেথড সঠিক নয়")
    trx_id = (trx_id or "").strip().upper()
    if not (6 <= len(trx_id) <= 30) or not trx_id.isalnum():
        raise PaymentError("TrxID সঠিক নয়")
    sender_number = normalize_number(sender_number)
    if cfg["REQUIRE_SENDER_NUMBER"] and len(sender_number) != 11:
        raise PaymentError("যে নাম্বার থেকে টাকা পাঠিয়েছেন সেটি ১১ ডিজিটে দিন")
    if Payment.objects.filter(trx_id=trx_id, status__in=[Payment.PAID, Payment.REVIEW]).exclude(pk=payment.pk).exists():
        raise PaymentError("এই TrxID আগেই ব্যবহার হয়েছে")

    with transaction.atomic():
        p = Payment.objects.select_for_update().get(pk=payment.pk)
        if p.status != Payment.PENDING:
            return p
        if p.attempts >= cfg["MAX_TRX_ATTEMPTS"]:
            raise PaymentError("অনেকবার চেষ্টা করা হয়েছে। সাপোর্টে যোগাযোগ করুন")
        if p.is_expired:
            p.status = Payment.EXPIRED
            p.save(update_fields=["status"])
            return p
        p.attempts += 1
        p.method, p.trx_id, p.sender_number, p.note = method, trx_id, sender_number, ""
        p.save()
    return try_match(p.pk)


def match_incoming_sms(sms: SmsLog):
    """নতুন SMS এলে, একই TrxID দিয়ে অপেক্ষমাণ পেমেন্ট থাকলে ম্যাচ করে।"""
    if not sms.parsed or not sms.trx_id:
        return None
    p = Payment.objects.filter(trx_id=sms.trx_id, method=sms.method, status=Payment.PENDING).first()
    return try_match(p.pk) if p else None


def approve_manually(payment: Payment) -> Payment:
    with transaction.atomic():
        p = Payment.objects.select_for_update().get(pk=payment.pk)
        if p.status == Payment.PAID:
            return p
        if not p.paid_at:
            p.paid_at = timezone.now()
        return _finalize(p, None, manual=True)
