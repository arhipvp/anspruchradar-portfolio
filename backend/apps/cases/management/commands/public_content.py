from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.cases.public_bundle import publish, stage


class Command(BaseCommand):
    help = "Stage the reviewed first-release bundle; publication needs a mounted owner approval."

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True)
        parser.add_argument("--publish", action="store_true")

    def handle(self, **options):
        try:
            actor = get_user_model().objects.get(pk=options["actor"])
            digest = (publish if options["publish"] else stage)(actor)
        except (get_user_model().DoesNotExist, ValidationError, ValueError):
            raise CommandError(
                "Content operation refused; inspect approval, actor and draft consistency."
            ) from None
        self.stdout.write(
            ("Published " if options["publish"] else "Staged, still private ") + digest
        )
