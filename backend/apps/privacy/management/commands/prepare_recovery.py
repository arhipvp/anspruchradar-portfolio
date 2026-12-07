import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.privacy import recovery


class Command(BaseCommand):
    help = "Validate independent proof and prepare an isolated database; never opens it."

    def add_arguments(self, parser):
        for name in ("checkpoint", "manifest", "snapshot"):
            parser.add_argument("--" + name, required=True)

    def handle(self, **options):
        try:
            path = Path(options["checkpoint"])
            if path.stat().st_size > 64 * 1024 * 1024:
                raise ValueError
            result = recovery.prepare(
                path.read_text(),
                json.loads(Path(options["manifest"]).read_text()),
                json.loads(Path(options["snapshot"]).read_text()),
            )
        except recovery.ERRORS:
            raise CommandError("Recovery refused; keep the isolated application closed.") from None
        self.stdout.write(json.dumps(result, sort_keys=True))
