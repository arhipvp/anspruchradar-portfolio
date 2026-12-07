"""Only fixed disposable trust QA; never a production or ordinary local seed."""

import json
import os
import uuid

from allauth.account.internal.stagekit import LOGIN_SESSION_KEY
from allauth.account.models import Login
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.test import Client

from apps.accounts.models import Watch
from apps.cases.models import Case
from apps.notifications.models import Notification
from apps.notifications.service import content


def fixture(stamp, locale):
    if (
        os.environ.get("TRUST_QA") != "isolated-synthetic-only"
        or settings.PUBLIC_ORIGIN != "http://localhost:18084"
    ):
        raise RuntimeError("Only isolated trust QA may create synthetic data")
    from notifications_seed import fixture as notification_fixture

    value = notification_fixture(stamp, locale)
    user = get_user_model().objects.get(email=value["email"])
    pending = SessionStore()
    pending[LOGIN_SESSION_KEY] = Login(user=user, email=user.email).serialize()
    pending.save()
    Watch.objects.create(user=user, company_id=value["companies"][0]["id"])
    case = Case.objects.get(pk=value["case"])
    deadline = case.current_revision.actions.first().deadlines.first()
    Notification.objects.create(
        owner=user,
        case=case,
        kind="reminder",
        content=content(case.current_revision, deadline=deadline),
    )
    check = Case.objects.get(slug_en="check-fee")
    client = Client(HTTP_HOST="localhost:18084")
    client.force_login(user)
    reply = client.post(
        "/api/v1/saved-checks/",
        json.dumps(
            {
                "flow": "case",
                "case_id": str(check.pk),
                "definition_version": str(check.current_revision_id),
                "mode": "check",
                "answers": {"contract": True},
            }
        ),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
    )
    if reply.status_code != 201:
        raise RuntimeError("Synthetic saved data precondition failed")
    return {**value, "owner": str(user.pk), "saved": reply.json()["id"]}
