import os

from django.core.management.base import BaseCommand

from apps.privacy.journal import pack


class Command(BaseCommand):
    help = "Write an authenticated encrypted journal, without overwriting an existing file."

    def add_arguments(self, parser):
        parser.add_argument("--output", required=True)

    def handle(self, *args, **options):
        ciphertext = pack()
        with os.fdopen(
            os.open(options["output"], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
            "w",
            encoding="utf-8",
        ) as output:
            output.write(ciphertext)
        self.stdout.write(
            "Encrypted journal exported. Independent synchronization/restore is not confirmed."
        )
