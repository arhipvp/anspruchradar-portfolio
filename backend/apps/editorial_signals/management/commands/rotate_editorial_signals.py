from django.core.management.base import BaseCommand
from django.db import transaction

from apps.editorial_signals.crypto import decrypt, encrypt, ring
from apps.editorial_signals.models import Signal


class Command(BaseCommand):
    help = "Rotate encrypted signals with the first SIGNAL_KEYS key; output counts only."

    def handle(self, *args, **options):
        key, _ = ring()
        count = 0
        for pk in Signal.objects.exclude(key_id=key).values_list("pk", flat=True).iterator():
            with transaction.atomic():
                row = Signal.objects.select_for_update().get(pk=pk)
                if row.key_id != key:
                    row.key_id, row.ciphertext = encrypt(decrypt(row.ciphertext))
                    row.save(update_fields=["key_id", "ciphertext"])
                    count += 1
        self.stdout.write(f"Rotated signals: {count}")
