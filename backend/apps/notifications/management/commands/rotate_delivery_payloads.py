from django.core.management.base import BaseCommand
from django.db import transaction

from apps.notifications.crypto import decrypt, encrypt, ring
from apps.notifications.models import Delivery


class Command(BaseCommand):
    help = "Re-encrypt pending mail payloads with the first DELIVERY_KEYS key; output counts only."

    def handle(self, *args, **options):
        key, _ = ring()
        count = 0
        for pk in (
            Delivery.objects.exclude(ciphertext="")
            .exclude(key_id=key)
            .values_list("pk", flat=True)
            .iterator()
        ):
            with transaction.atomic():
                row = Delivery.objects.select_for_update().get(pk=pk)
                if row.ciphertext and row.key_id != key:
                    row.key_id, row.ciphertext = encrypt(decrypt(row.ciphertext))
                    row.save(update_fields=["key_id", "ciphertext"])
                    count += 1
        self.stdout.write(f"Rotated mail payloads: {count}")
