import os
import subprocess
import sys
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, OperationalError, transaction
from django.test import Client, override_settings

from apps.accounts.adapter import ClosedAccountAdapter


def test_live_without_database():
    with patch("apps.core.views.connection.cursor", side_effect=OperationalError("private DSN")):
        response = Client().get("/health/live/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_failure_is_safe_and_uncached():
    with patch("apps.core.views.connection.cursor", side_effect=OperationalError("private DSN")):
        response = Client().get("/health/ready/")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert response["Cache-Control"] == "no-store"
    assert len(response["X-Request-ID"]) == 32
    assert "private" not in response.content.decode()


@pytest.mark.django_db
def test_ready_uses_postgresql():
    from django.db import connection

    assert connection.vendor == "postgresql"
    assert Client().get("/health/ready/").status_code == 200


@pytest.mark.django_db
def test_email_only_identity_and_case_insensitive_constraint():
    user = get_user_model().objects.create_user("QA@EXAMPLE.TEST", "synthetic-password")
    assert user.email == "qa@example.test"
    assert user.check_password("synthetic-password")
    assert not hasattr(user, "username")
    with pytest.raises(IntegrityError), transaction.atomic():
        get_user_model().objects.create(email="QA@example.test", password="unusable")


@override_settings(ENABLE_LOCAL_ACCOUNTS=False)
def test_signup_and_private_future_routes_are_closed():
    assert not ClosedAccountAdapter().is_open_for_signup(None)
    for path in ["/_allauth/browser/v1/auth/signup", "/api/v1/radar/"]:
        assert Client().get(path).status_code == 404


def test_host_validation():
    assert Client().get("/health/live/", HTTP_HOST="untrusted.example").status_code == 400


def test_default_wsgi_cannot_silently_use_local_settings():
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"DJANGO_SETTINGS_MODULE", "DJANGO_SECRET_KEY"}
    }
    result = subprocess.run(
        [sys.executable, "-c", "import config.wsgi"],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert "production secret key is required" in result.stderr
