import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

METHODS = [("bkash", "bKash"), ("nagad", "Nagad"), ("rocket", "Rocket")]


def _gen_invoice():
    return "INV" + uuid.uuid4().hex[:18].upper()


class Merchant(models.Model):
    name = models.CharField(max_length=100)
    api_key = models.CharField(max_length=64, unique=True, blank=True)
    api_secret = models.CharField(max_length=128, blank=True)
    webhook_url = models.URLField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.api_key:
            self.api_key = "mk_" + secrets.token_hex(16)
        if not self.api_secret:
            self.api_secret = secrets.token_hex(32)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class PaymentNumber(models.Model):
    """চেকআউট পেজে কাস্টমারকে যে নাম্বার দেখানো হবে।"""
    method = models.CharField(max_length=10, choices=METHODS)
    number = models.CharField(max_length=20)
    account_type = models.CharField(max_length=10, default="personal",
                                    choices=[("personal", "Personal"), ("agent", "Agent"), ("merchant", "Merchant")])
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.method} {self.number}"


class Device(models.Model):
    name = models.CharField(max_length=50)
    token = models.CharField(max_length=64, unique=True, blank=True)
    secret = models.CharField(max_length=128, blank=True)
    is_active = models.BooleanField(default=True)
    last_seen = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = "dv_" + secrets.token_hex(16)
        if not self.secret:
            self.secret = secrets.token_hex(32)
        super().save(*args, **kwargs)

    @property
    def is_online(self):
        if not self.last_seen:
            return False
        return (timezone.now() - self.last_seen).total_seconds() < settings.GATEWAY["DEVICE_OFFLINE_AFTER"]

    def __str__(self):
        return self.name


class Payment(models.Model):
    PENDING, REVIEW, PAID, EXPIRED = "pending", "review", "paid", "expired"
    STATUS = [(PENDING, "Pending"), (REVIEW, "Under review"), (PAID, "Paid"), (EXPIRED, "Expired")]

    merchant = models.ForeignKey(Merchant, on_delete=models.CASCADE, related_name="payments")
    invoice_id = models.CharField(max_length=30, unique=True, default=_gen_invoice)
    order_ref = models.CharField(max_length=100)
    customer_name = models.CharField(max_length=100, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    redirect_url = models.URLField(blank=True, max_length=500)
    metadata = models.JSONField(default=dict, blank=True)

    method = models.CharField(max_length=10, choices=METHODS, blank=True)
    trx_id = models.CharField(max_length=30, blank=True, db_index=True)
    sender_number = models.CharField(max_length=20, blank=True)
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)
    attempts = models.PositiveIntegerField(default=0)

    status = models.CharField(max_length=10, choices=STATUS, default=PENDING, db_index=True)
    expires_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timedelta(minutes=settings.GATEWAY["PAYMENT_EXPIRY_MINUTES"])
        super().save(*args, **kwargs)

    @property
    def is_expired(self):
        return self.status == self.PENDING and timezone.now() > self.expires_at

    def __str__(self):
        return f"{self.invoice_id} ({self.amount})"


class SmsLog(models.Model):
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="sms")
    sender = models.CharField(max_length=30)
    raw = models.TextField()
    parsed = models.BooleanField(default=False)
    method = models.CharField(max_length=10, blank=True)
    trx_id = models.CharField(max_length=30, unique=True, null=True, blank=True)  # একই TrxID দুইবার না
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    sender_number = models.CharField(max_length=20, blank=True)
    used = models.BooleanField(default=False)
    payment = models.ForeignKey(Payment, null=True, blank=True, on_delete=models.SET_NULL, related_name="sms")
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"{self.method or self.sender} {self.trx_id or '-'}"


class WebhookDelivery(models.Model):
    PENDING, DELIVERED, FAILED = "pending", "delivered", "failed"
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="webhooks")
    event = models.CharField(max_length=30, default="payment.paid")
    status = models.CharField(max_length=10, default=PENDING, db_index=True,
                              choices=[(PENDING, "Pending"), (DELIVERED, "Delivered"), (FAILED, "Failed")])
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    last_error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("payment", "event")]
        ordering = ["-created_at"]
