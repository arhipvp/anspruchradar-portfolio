"""Synthetic identities only in the disposable S05 browser project."""


def seed_accounts():
    import os

    from allauth.account.models import EmailAddress
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.contrib.auth.hashers import PBKDF2PasswordHasher, make_password

    if (
        settings.SETTINGS_MODULE != "config.settings.test"
        or os.environ.get("DISCOVERY_QA_PROJECT") != "anspruchradar-accounts-qa"
    ):
        raise RuntimeError("Accounts seed requires its isolated test project")
    for email in ("radar-a@example.test", "radar-b@example.test", "radar-unverified@example.test"):
        user = get_user_model().objects.create_user(email)
        user.password = make_password("Synthetic-password-123", hasher=PBKDF2PasswordHasher())
        user.save(update_fields=["password"])
        EmailAddress.objects.create(
            user=user, email=email, primary=True, verified="unverified" not in email
        )
    editor = get_user_model().objects.get(email="synthetic@example.test")
    editor.password = make_password("Synthetic-password-123", hasher=PBKDF2PasswordHasher())
    editor.save()
    EmailAddress.objects.update_or_create(
        user=editor, email=editor.email, defaults={"primary": True, "verified": True}
    )
