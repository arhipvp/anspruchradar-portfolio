import json
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.privacy import recovery


class Command(BaseCommand):
    help = "Export encrypted journals and access evidence; a live export cannot prove completeness."

    def add_arguments(self, parser):
        parser.add_argument("--output", required=True)
        parser.add_argument("--fenced", action="store_true")

    def handle(self, **options):
        try:
            fence = (
                json.loads(Path("/run/anspruchradar/source-fence.json").read_text())
                if options["fenced"]
                else None
            )
            ciphertext = recovery.checkpoint(fence)
            with os.fdopen(
                os.open(options["output"], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                "w",
                encoding="utf-8",
            ) as output:
                output.write(ciphertext)
        except recovery.ERRORS:
            raise CommandError("Checkpoint failed; completeness is not established.") from None
        self.stdout.write(
            "Checkpoint written; independent signature and restore checks remain required."
        )
