import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from payments import webhooks
from payments.models import Payment


class Command(BaseCommand):
    help = "Webhook retry আর পেমেন্ট এক্সপায়ারি চালায়। প্রোডাকশনে: python manage.py run_worker --loop"

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--interval", type=int, default=30)

    def tick(self):
        expired = Payment.objects.filter(status=Payment.PENDING, expires_at__lt=timezone.now()).update(status=Payment.EXPIRED)
        sent = webhooks.process_due()
        self.stdout.write(f"expired={expired} webhooks_processed={sent}")

    def handle(self, *args, **opts):
        while True:
            self.tick()
            if not opts["loop"]:
                break
            time.sleep(opts["interval"])
