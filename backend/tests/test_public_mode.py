import base64
import json
import os
import subprocess
import sys
from unittest.mock import patch

import pytest
from django.core.mail import EmailMessage
from django.test import override_settings

from apps.notifications.outbox import new_message_id, safe_target, transmit


@pytest.mark.django_db
@override_settings(
    PUBLIC_MODE=True,
    PUBLIC_MAIL_DELIVERY=False,
    REAL_MAIL_RECIPIENTS=frozenset({"arhipvp@gmail.com"}),
)
def test_public_signup_requires_current_adult_and_terms_declaration_and_records_no_birth_date():
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.test import Client

    from apps.accounts.models import Preference

    c = Client(enforce_csrf_checks=True)
    c.get("/_allauth/browser/v1/config")
    headers = {"HTTP_X_CSRFTOKEN": c.cookies["csrftoken"].value}
    with patch("apps.accounts.middleware.rate_limit"):
        for declaration in ("", "outdated-version"):
            response = c.post(
                "/_allauth/browser/v1/auth/signup",
                data=json.dumps(
                    {"email": "arhipvp@gmail.com", "password": "Synthetic-password-123"}
                ),
                content_type="application/json",
                HTTP_X_ANSPRUCHRADAR_DECLARATION=declaration,
                **headers,
            )
            assert (
                response.status_code == 400
                and response.json()["code"] == "ACCOUNT_DECLARATION_REQUIRED"
            )
        assert not get_user_model().objects.exists()
        response = c.post(
            "/_allauth/browser/v1/auth/signup",
            data=json.dumps({"email": "arhipvp@gmail.com", "password": "Synthetic-password-123"}),
            content_type="application/json",
            HTTP_X_ANSPRUCHRADAR_DECLARATION=settings.ACCOUNT_DECLARATION_VERSION,
            **headers,
        )
    assert response.status_code == 401, response.content
    row = Preference.objects.get()
    assert row.adult_declared_at and row.terms_version == settings.ACCOUNT_DECLARATION_VERSION


def production(**values):
    environment = {
        **os.environ,
        "DJANGO_SECRET_KEY": "synthetic-unit-production-key-only-" + "0" * 30,
        "DATABASE_URL": "postgresql://local:local@db:5432/anspruchradar",
        "PUBLIC_ORIGIN": "https://example.test",
        "DJANGO_ALLOWED_HOSTS": "example.test",
        "PUBLIC_MODE": "0",
        "ACCOUNTS_ENABLED": "0",
        "STAFF_ENABLED": "0",
        "DELIVERY_ENABLED": "0",
        "SIGNALS_ENABLED": "0",
        "ANALYTICS_ENABLED": "0",
        "PUBLIC_INDEXING_ENABLED": "0",
        "PUBLIC_MAIL_DELIVERY": "0",
        **values,
    }
    return subprocess.run(
        [sys.executable, "-c", "import config.settings.production as s; print(s.EMAIL_TIMEOUT)"],
        env=environment,
        capture_output=True,
    )


def test_production_defaults_are_closed_and_public_features_need_explicit_mode():
    assert production().returncode == 0
    assert production(ACCOUNTS_ENABLED="1").returncode != 0
    assert production(PUBLIC_MODE="yes").returncode != 0
    assert production(PUBLIC_MODE="1", ACCOUNTS_ENABLED="1").returncode != 0


def test_public_mode_requires_separate_keys_and_authenticated_mail_before_accounts_open():
    values = {"PUBLIC_MODE": "1", "ACCOUNTS_ENABLED": "1", "DELIVERY_ENABLED": "1"}
    assert production(**values).returncode != 0
    values.update(
        {
            name: json.dumps({"synthetic": base64.urlsafe_b64encode(os.urandom(32)).decode()})
            for name in ("SAVED_CHECK_KEYS", "DELIVERY_KEYS", "JOURNAL_KEYS")
        }
    )
    assert production(**values).returncode != 0
    values.update(
        SMTP_HOST="mail.example.test",
        SMTP_USER="noreply@example.test",
        SMTP_PASSWORD="synthetic-test-only",
        DEFAULT_FROM_EMAIL="Test <noreply@example.test>",
        REAL_MAIL_RECIPIENTS="qa@example.test",
    )
    result = production(**values)
    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout.decode().strip() == "10"
    assert production(**{**values, "SMTP_HOST": "mailpit"}).returncode != 0


@override_settings(
    PUBLIC_MODE=True,
    PUBLIC_MAIL_DELIVERY=False,
    REAL_MAIL_RECIPIENTS=frozenset({"arhipvp@gmail.com"}),
    ENABLE_LOCAL_DELIVERY=True,
)
def test_closed_real_mail_acceptance_is_limited_to_explicit_recipients():
    assert safe_target("arhipvp@gmail.com")
    assert not safe_target("other@gmail.com")
    assert not safe_target("qa@local.test")
    with override_settings(PUBLIC_MAIL_DELIVERY=True):
        assert safe_target("person@real-domain.de")
        for email in ("qa@local.test", "qa@example.com", "qa@localhost", "qa@test.invalid"):
            assert not safe_target(email)


@override_settings(
    PUBLIC_MODE=False,
    ENABLE_LOCAL_DELIVERY=True,
    EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
    EMAIL_HOST="mail.external.test",
)
def test_local_mode_cannot_send_to_an_external_smtp_server():
    with patch("apps.notifications.outbox.get_connection") as connection:
        assert (
            transmit(EmailMessage("Test", "Synthetic", "noreply@local.test", ["qa@local.test"]))
            == "failed"
        )
        connection.assert_not_called()


@override_settings(
    PUBLIC_MODE=True,
    PUBLIC_MAIL_DELIVERY=False,
    REAL_MAIL_RECIPIENTS=frozenset({"arhipvp@gmail.com"}),
    ENABLE_LOCAL_DELIVERY=True,
    EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
    EMAIL_HOST="mail.example.test",
    PUBLIC_ORIGIN="https://anspruchradar.example.org",
)
def test_public_transport_preserves_safe_failure_and_uses_the_actual_message_domain():
    with patch("apps.notifications.outbox.get_connection") as connection:
        message = EmailMessage(
            "Test", "Synthetic", "noreply@anspruchradar.example.org", ["arhipvp@gmail.com"]
        )
        assert transmit(message) == "accepted"
        connection.return_value.connection.sendmail.assert_called_once()
        message.to = ["other@gmail.com"]
        assert transmit(message) == "failed"
    assert "@anspruchradar.example.org>" in new_message_id()


@pytest.mark.parametrize(
    "backend",
    [
        "django.core.mail.backends.dummy.EmailBackend",
        "django.core.mail.backends.locmem.EmailBackend",
    ],
)
@override_settings(PUBLIC_MODE=True)
def test_public_transport_never_calls_dummy_delivery_success(backend):
    with (
        override_settings(EMAIL_BACKEND=backend),
        patch("apps.notifications.outbox.get_connection") as connection,
    ):
        assert (
            transmit(EmailMessage("Test", "Synthetic", "noreply@local.test", ["qa@local.test"]))
            == "failed"
        )
        connection.assert_not_called()
