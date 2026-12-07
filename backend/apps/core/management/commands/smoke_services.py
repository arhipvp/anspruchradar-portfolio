import json
from urllib.request import urlopen
from uuid import uuid4

from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError

from apps.core.tasks import smoke_ping


class Command(BaseCommand):
    help = "Verify the actual local queue and Mailpit sink (never production SMTP)."

    def handle(self, *args, **options):
        from django.conf import settings

        if settings.EMAIL_HOST != "mailpit" or settings.EMAIL_PORT != 1025:
            raise CommandError("Smoke mail requires the local Mailpit sink")
        result = smoke_ping.delay()
        if result.get(timeout=20) != result.id:
            raise CommandError("Worker response did not match task ID")
        subject = f"AnspruchRadar synthetic smoke {uuid4().hex}"
        send_mail(
            subject,
            "Synthetic local test, no real account.",
            "noreply@example.test",
            ["qa@example.test"],
        )
        with urlopen("http://mailpit:8025/api/v1/messages", timeout=5) as response:
            messages = json.load(response)["messages"]
        if not any(message["Subject"] == subject for message in messages):
            raise CommandError("Mailpit did not expose the synthetic message")
        self.stdout.write(self.style.SUCCESS("Queue task ID and Mailpit receipt verified"))
