from django.apps import AppConfig


class PrivacyConfig(AppConfig):
    name = "apps.privacy"

    def ready(self):
        from . import session_cleanup  # noqa: F401
