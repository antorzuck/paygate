from django.core.management.base import BaseCommand

from payments.models import Device, Merchant, PaymentNumber


class Command(BaseCommand):
    help = "ডেমো মার্চেন্ট, ডিভাইস আর পেমেন্ট নাম্বার তৈরি করে"

    def add_arguments(self, parser):
        parser.add_argument("--webhook", default="http://127.0.0.1:9000/webhook")
        parser.add_argument("--bkash", default="01700000001")
        parser.add_argument("--nagad", default="01700000002")
        parser.add_argument("--rocket", default="017000000030")

    def handle(self, *args, **o):
        m, _ = Merchant.objects.get_or_create(name="Demo Client", defaults={"webhook_url": o["webhook"]})
        d, _ = Device.objects.get_or_create(name="Phone-1")
        for method, key in (("bkash", "bkash"), ("nagad", "nagad"), ("rocket", "rocket")):
            PaymentNumber.objects.get_or_create(method=method, defaults={"number": o[key]})
        self.stdout.write(self.style.SUCCESS("Merchant"))
        self.stdout.write(f"  API_KEY    = {m.api_key}\n  API_SECRET = {m.api_secret}")
        self.stdout.write(self.style.SUCCESS("Device (Flutter অ্যাপে বসাবেন)"))
        self.stdout.write(f"  TOKEN  = {d.token}\n  SECRET = {d.secret}")
