from django.core.management.base import BaseCommand
from django.db import transaction

from apps.checks.crypto import decrypt, encrypt
from apps.checks.models import SavedCheck, SaveReceipt


class Command(BaseCommand):
    help = "Re-encrypt private checks and idempotency receipts with the first configured key."

    def handle(self, **options):
        count = 0
        for model in (SavedCheck, SaveReceipt):
            for pk in model.objects.values_list("pk", flat=True).iterator():
                with transaction.atomic():
                    row = model.objects.select_for_update().get(pk=pk)
                    row.key_id, row.ciphertext = encrypt(decrypt(row.ciphertext))
                    row.save(update_fields=["key_id", "ciphertext"])
                count += 1
        self.stdout.write(f"Rotated {count} encrypted records; record versions preserved.")
