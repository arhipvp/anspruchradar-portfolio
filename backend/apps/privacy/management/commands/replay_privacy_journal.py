import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.privacy.journal import replay


class Command(BaseCommand):
    help = "Isolated synthetic replay only; not a production restore procedure."

    def add_arguments(self, parser):
        parser.add_argument("--input", required=True)

    def handle(self, *args, **options):
        if (
            settings.SETTINGS_MODULE != "config.settings.test"
            or os.environ.get("PRIVACY_REPLAY_QA") != "isolated-synthetic-only"
        ):
            raise CommandError("Only the explicitly isolated synthetic test contour may replay.")
        path = Path(options["input"])
        if path.stat().st_size > 64 * 1024 * 1024:
            raise CommandError("Journal too large.")
        count = replay(path.read_text(encoding="utf-8"))
        self.stdout.write(
            f"Applied {count} minimal events. Full backup/restore acceptance remains S09."
        )
