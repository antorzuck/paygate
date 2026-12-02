from django.contrib import admin, messages
from django.utils.html import format_html

from . import services, webhooks
from .models import Device, Merchant, Payment, PaymentNumber, SmsLog, WebhookDelivery


@admin.register(Merchant)
class MerchantAdmin(admin.ModelAdmin):
    list_display = ("name", "api_key", "webhook_url", "is_active")
    readonly_fields = ("api_key", "api_secret")


@admin.register(PaymentNumber)
class PaymentNumberAdmin(admin.ModelAdmin):
    list_display = ("method", "number", "account_type", "is_active")
    list_editable = ("is_active",)


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("name", "online", "last_seen", "is_active")
    readonly_fields = ("token", "secret", "last_seen")

    @admin.display(boolean=True)
    def online(self, obj):
        return obj.is_online


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("invoice_id", "merchant", "order_ref", "amount", "method", "trx_id", "status", "created_at")
    list_filter = ("status", "method", "merchant")
    search_fields = ("invoice_id", "order_ref", "trx_id", "sender_number")
    readonly_fields = ("invoice_id", "created_at", "paid_at", "attempts")
    actions = ["approve"]

    @admin.action(description="ম্যানুয়ালি Paid করুন (webhook যাবে)")
    def approve(self, request, queryset):
        for p in queryset:
            services.approve_manually(p)
        self.message_user(request, f"{queryset.count()}টি পেমেন্ট অনুমোদিত", messages.SUCCESS)


@admin.register(SmsLog)
class SmsLogAdmin(admin.ModelAdmin):
    list_display = ("received_at", "sender", "method", "trx_id", "amount", "sender_number", "parsed", "used")
    list_filter = ("parsed", "used", "method", "device")
    search_fields = ("trx_id", "sender_number", "raw")
    date_hierarchy = "received_at"


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(admin.ModelAdmin):
    list_display = ("payment", "event", "status", "attempts", "next_attempt_at", "last_error")
    list_filter = ("status",)
    actions = ["retry_now"]

    @admin.action(description="এখনই আবার পাঠান")
    def retry_now(self, request, queryset):
        from django.utils import timezone
        queryset.update(status=WebhookDelivery.PENDING, next_attempt_at=timezone.now(), attempts=0)
        for d in queryset:
            webhooks.deliver(d.pk)
