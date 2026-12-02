import hashlib
import hmac
import json
import time
from functools import wraps

from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Device, Merchant


def sign(secret: str, message: bytes | str) -> str:
    if isinstance(message, str):
        message = message.encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify(secret: str, message: bytes | str, signature: str) -> bool:
    return hmac.compare_digest(sign(secret, message), signature or "")


def json_error(message, status=400, **extra):
    return JsonResponse({"ok": False, "error": message, **extra}, status=status)


def read_json(request):
    try:
        data = json.loads(request.body or b"{}")
        return data if isinstance(data, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def merchant_auth(view):
    """Headers: X-API-Key, X-Signature = HMAC_SHA256(api_secret, raw_body)"""
    @csrf_exempt
    @require_POST
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        merchant = Merchant.objects.filter(
            api_key=request.headers.get("X-API-Key", ""), is_active=True).first()
        if not merchant or not verify(merchant.api_secret, request.body, request.headers.get("X-Signature", "")):
            return json_error("unauthorized", 401)
        data = read_json(request)
        if data is None:
            return json_error("invalid json")
        request.merchant, request.data = merchant, data
        return view(request, *args, **kwargs)
    return wrapper


def device_auth(view):
    """Headers: X-Device-Token, X-Timestamp, X-Signature = HMAC_SHA256(secret, f"{timestamp}.{raw_body}")"""
    @csrf_exempt
    @require_POST
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        device = Device.objects.filter(token=request.headers.get("X-Device-Token", ""), is_active=True).first()
        ts = request.headers.get("X-Timestamp", "")
        if not device or not ts.isdigit():
            return json_error("unauthorized", 401)
        if abs(time.time() - int(ts)) > settings.GATEWAY["DEVICE_TIMESTAMP_TOLERANCE"]:
            return json_error("timestamp out of range", 401)
        msg = ts.encode() + b"." + request.body
        if not verify(device.secret, msg, request.headers.get("X-Signature", "")):
            return json_error("unauthorized", 401)
        data = read_json(request)
        if data is None:
            return json_error("invalid json")
        device.last_seen = timezone.now()
        device.save(update_fields=["last_seen"])
        request.device, request.data = device, data
        return view(request, *args, **kwargs)
    return wrapper
