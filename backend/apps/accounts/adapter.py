from types import SimpleNamespace
from urllib.parse import quote

from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.headless.adapter import DefaultHeadlessAdapter
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone

from apps.checks.limits import Unavailable
from apps.notifications.outbox import enqueue_auth, safe_target

from .models import Preference


class ClosedAccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request):
        return settings.ENABLE_LOCAL_ACCOUNTS

    def clean_email(self, email):
        email = super().clean_email(email).strip().lower()
        if settings.PUBLIC_MODE and not safe_target(email):
            raise ValidationError("Registration is not available for this address.")
        if (
            not settings.PUBLIC_MODE
            and settings.ENABLE_LOCAL_ACCOUNTS
            and not email.endswith(".test")
        ):
            raise ValidationError(
                "Only synthetic .test addresses are enabled in this closed environment."
            )
        return email

    def save_user(self, request, user, form, commit=True):
        user = super().save_user(request, user, form, commit)
        if commit:
            declared = (
                request.headers.get("X-AnspruchRadar-Declaration")
                == settings.ACCOUNT_DECLARATION_VERSION
            )
            Preference.objects.get_or_create(
                user=user,
                defaults={
                    "locale": getattr(request, "account_locale", "de"),
                    "adult_declared_at": timezone.now() if declared else None,
                    "terms_version": settings.ACCOUNT_DECLARATION_VERSION if declared else "",
                },
            )
        return user

    def send_mail(self, template_prefix, email, context):
        try:
            message = self.render_mail(
                template_prefix,
                email,
                {
                    "request": self.request,
                    "email": email,
                    **context,
                    "current_site": SimpleNamespace(
                        name="AnspruchRadar",
                        domain=settings.PUBLIC_ORIGIN.split("://", 1)[-1].rstrip("/"),
                    ),
                },
            )
            enqueue_auth(message, template_prefix, context)
        except Unavailable:
            if transaction.get_connection().in_atomic_block:
                transaction.set_rollback(True)
            raise ImmediateHttpResponse(
                JsonResponse({"status": 503, "code": "SERVICE_UNAVAILABLE"}, status=503)
            ) from None


class HeadlessAdapter(DefaultHeadlessAdapter):
    def get_frontend_url(self, urlname, **kwargs):
        locale = getattr(self.request, "account_locale", "de")
        pages = {
            "account_confirm_email": ("bestaetigen", "verify"),
            "account_reset_password": ("passwort-zuruecksetzen", "reset-password"),
            "account_reset_password_from_key": ("passwort-zuruecksetzen", "reset-password"),
            "account_login": ("anmelden", "sign-in"),
            "account_signup": ("registrieren", "sign-up"),
        }
        if urlname not in pages:
            return None
        leaf = pages[urlname][0 if locale == "de" else 1]
        path = f"/{locale}/{'konto' if locale == 'de' else 'account'}/{leaf}/"
        key = kwargs.get("key")
        return (
            settings.PUBLIC_ORIGIN.rstrip("/")
            + path
            + ("#key=" + quote(str(key), safe="") if key else "")
        )
