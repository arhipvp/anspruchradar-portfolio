"""Synthetic fixtures, callable only inside the fixed loopback notification QA."""

import os
from datetime import timedelta

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.accounts.models import Preference
from apps.cases.editorial import draft_payload, fingerprint, publish_case
from apps.cases.models import Case, CaseDraft
from apps.catalogue.models import Company


def fixture(stamp, locale):
    if (
        os.environ.get("NOTIFICATION_QA") != "isolated-synthetic-only"
        or settings.PUBLIC_ORIGIN != "http://localhost:18084"
        or not stamp.replace("-", "").isalnum()
        or locale not in {"de", "en"}
    ):
        raise RuntimeError("Only fixed disposable synthetic notification QA")
    editor = get_user_model().objects.get(email="synthetic@example.test")
    user = get_user_model().objects.create_user(
        f"notice-{stamp}@example.test", "Synthetic-password-123"
    )
    EmailAddress.objects.create(user=user, email=user.email, primary=True, verified=True)
    Preference.objects.create(user=user, locale=locale)
    companies = []
    for suffix in ("a", "b"):
        company = Company(
            name=f"Synthetic Notify {stamp} {suffix}",
            slug_de=f"mitteilung-{stamp}-{suffix}",
            slug_en=f"notice-{stamp}-{suffix}",
        )
        company.save_from_editor(editor)
        companies.append(company)
    case = Case.objects.create(slug_de=f"mitteilung-{stamp}", slug_en=f"notice-{stamp}")
    case.companies.set(companies)
    now = timezone.now()
    text = {
        f"{name}_{lang}": f"Synthetic notification {name} {stamp}"
        for name in ("title", "summary", "conditions", "limitations", "next_step")
        for lang in ("de", "en")
    }
    draft = CaseDraft.objects.create(
        case=case,
        **text,
        confirmation="confirmed",
        review_due_at=now + timedelta(days=5),
        sources=[
            {
                "publisher": "Synthetic notification source",
                "url": "https://example.test/notification-source/",
                "access": "read",
                "read_at": now.isoformat(),
                "evidence_note": "Synthetic evidence only; private editorial note.",
            }
        ],
        actions=[
            {
                "label_de": "Offizielle Testinformationen",
                "label_en": "Official synthetic information",
                "official_url": "https://example.test/notification-action/",
                "availability": "open",
                "deadlines": [
                    {
                        "source_index": 0,
                        "precision": "date",
                        "date": (timezone.localdate() + timedelta(days=40)).isoformat(),
                        "timezone": "Europe/Berlin",
                        "confirmation": "confirmed",
                    }
                ],
            }
        ],
    )
    publish_case(
        case_id=case.pk,
        actor=editor,
        expected_fingerprint=fingerprint(draft_payload(case, draft)),
        reason="Isolated synthetic notification fixture",
    )
    return {
        "case": str(case.pk),
        "email": user.email,
        "companies": [
            {
                "id": str(c.pk),
                "name": c.name,
                "path": "/"
                + locale
                + ("/unternehmen/" if locale == "de" else "/companies/")
                + getattr(c, "slug_" + locale)
                + "/",
            }
            for c in companies
        ],
    }
