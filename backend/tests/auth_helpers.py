"""Verified password-session precondition; browser tests use the real login flow."""

from allauth.account.models import EmailAddress


def staff_login(client, user):
    EmailAddress.objects.update_or_create(
        user=user, email=user.email, defaults={"verified": True, "primary": True}
    )
    client.force_login(user)
