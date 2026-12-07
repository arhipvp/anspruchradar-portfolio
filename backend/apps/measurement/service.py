"""Consent decisions are local transactions; delivery is optional and bounded."""

import hashlib
import hmac
import json
import re
import uuid
from datetime import timedelta
from math import ceil
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from allauth.account.models import EmailAddress
from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.checks.limits import Unavailable
from apps.checks.saved_service import Conflict

from .models import Consent, Erasure, Grant, Outbox, QueueLock, Withdrawal

COOKIE = "ar_analytics"
NOTICE = "anspruchradar-analytics-2026-10-30-v1"
DENIED_COOKIE = "ar_measurement_denied"
SALT = "measurement-grant-v1"
AGE = 90 * 86400
NAMES = ["scenario_open", "action_start", "result_success", "action_error", "action_cancel"]
SCENARIOS = ["case-check", "case-discovery"]


def digest(purpose, value):
    key = settings.ANALYTICS_SUBJECT_KEY
    if len(key) < 32:
        raise Unavailable
    return hmac.new(key.encode(), f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def browser_grant(request):
    try:
        value = request.get_signed_cookie(COOKIE, salt=SALT, max_age=AGE)
        return (
            Grant.objects.select_related("consent")
            .filter(pk=uuid.UUID(value), kind="browser")
            .first()
        )
    except (KeyError, ValueError, signing.BadSignature):
        return None


def scope(request, *, write=False, allow_unverified=False):
    if request.user.is_authenticated:
        if (
            write
            and not allow_unverified
            and not EmailAddress.objects.filter(
                user=request.user, verified=True, email__iexact=request.user.email
            ).exists()
        ):
            raise PermissionDenied("EMAIL_UNVERIFIED")
        if write:
            from apps.privacy.service import active_owner

            active_owner(request.user.pk)
        return {"owner_id": request.user.pk}, "account:" + str(request.user.pk)
    old = browser_grant(request)
    if old:
        return {"browser_key": old.consent.browser_key}, "browser"
    # This only locates the user's functional choice, including an explicit denial.
    # It is never a receiver subject and creates no row until the user makes a choice.
    get_token(request)
    return {
        "browser_key": salted_hmac(
            "analytics-choice-v1", request.META["CSRF_COOKIE"], algorithm="sha256"
        ).hexdigest()
    }, "browser"


def current(consent):
    if not consent or not consent.allowed:
        return None
    return (
        consent.grant_set.filter(
            revoked_at__isnull=True, notice_version=NOTICE, adult_declared=True
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))
        .order_by("-created_at")
        .first()
    )


def authorized_current(request, consent, context):
    if request.COOKIES.get(DENIED_COOKIE) == "1":
        return None
    grant = current(consent)
    if context == "browser":
        authority = browser_grant(request)
        if not authority or not grant or authority.pk != grant.pk:
            return None
    elif not EmailAddress.objects.filter(
        user=request.user, verified=True, email__iexact=request.user.email
    ).exists():
        return None
    return grant


def dto(request, consent, context, *, freshly_chosen=False):
    grant = current(consent) if freshly_chosen else authorized_current(request, consent, context)
    return {
        "notice_version": NOTICE,
        "enabled": settings.ENABLE_MEASUREMENT,
        "allowed": bool(grant),
        "revision": consent.version if consent else 0,
        "context": context,
        "grant": grant.pk if grant else None,
        "expires_at": grant.expires_at if grant else None,
        "withdrawal_pending": bool(
            not freshly_chosen and request.COOKIES.get(DENIED_COOKIE) == "1" and current(consent)
        ),
        "erasure_pending": bool(
            consent
            and Erasure.objects.filter(
                state="pending", pseudonym__in=consent.grant_set.values("pseudonym")
            ).exists()
        ),
        "csrf_token": get_token(request),
    }


def read_consent(request):
    key, context = scope(request)
    return dto(request, Consent.objects.filter(**key).first(), context)


def revoke_locked(consent):
    now = timezone.now()
    for grant in Grant.objects.select_for_update().filter(consent=consent, revoked_at__isnull=True):
        grant.revoked_at = now
        grant.save(update_fields=["revoked_at"])
        Outbox.objects.filter(grant=grant, state="pending").update(
            state="cancelled", failure_code=""
        )
        Erasure.objects.get_or_create(pseudonym=grant.pseudonym)
        Withdrawal.objects.get_or_create(
            grant_id=grant.pk, defaults={"owner_id": consent.owner_id, "pseudonym": grant.pseudonym}
        )
    if consent.allowed:
        consent.allowed = False
        consent.version += 1
        consent.updated_at = now
        consent.save(update_fields=["allowed", "version", "updated_at"])


@transaction.atomic
def choose(request, values):
    if values["allowed"] and values.get("notice_version") != NOTICE:
        raise Conflict(code="CONSENT_CHANGED")
    if values["allowed"] and values.get("adult") is not True:
        raise ValidationError({"adult": "An adult self-declaration is required."})
    key, context = scope(request, write=True, allow_unverified=not values["allowed"])
    if context != values["context"]:
        raise Conflict(code="ACCOUNT_CHANGED")
    consent, _ = Consent.objects.get_or_create(**key)
    consent = Consent.objects.select_for_update().get(pk=consent.pk)
    if consent.version != values["revision"]:
        raise Conflict(code="CONSENT_CHANGED")
    grant = authorized_current(request, consent, context)
    if not values["allowed"]:
        revoke_locked(consent)
        if consent.version == 0:
            consent.version = 1
            consent.save(update_fields=["version"])
        # A signed guest grant known to this browser can also be withdrawn; it is
        # never linked to the account or included in that account's history.
        old = browser_grant(request)
        if old and old.consent_id != consent.pk:
            guest = Consent.objects.select_for_update().get(pk=old.consent_id)
            revoke_locked(guest)
    elif not grant:
        revoke_locked(consent)
        consent.allowed = True
        consent.version += 1
        consent.updated_at = timezone.now()
        consent.save(update_fields=["allowed", "version", "updated_at"])
        grant_id = uuid.uuid4()
        kind = "account" if consent.owner_id else "browser"
        Grant.objects.create(
            id=grant_id,
            consent=consent,
            kind=kind,
            notice_version=NOTICE,
            adult_declared=True,
            pseudonym=digest("subject-" + kind, str(grant_id)),
            expires_at=timezone.now() + timedelta(days=90) if kind == "browser" else None,
        )
    return dto(request, consent, context, freshly_chosen=values["allowed"])


def cookie(response, value):
    if value["allowed"]:
        response.delete_cookie(DENIED_COOKIE, samesite="Lax")
    else:
        response.set_cookie(
            DENIED_COOKIE, "1", max_age=AGE, secure=settings.SESSION_COOKIE_SECURE, samesite="Lax"
        )
    if value["context"] == "browser" and value["allowed"]:
        response.set_signed_cookie(
            COOKIE,
            str(value["grant"]),
            salt=SALT,
            max_age=min(
                AGE,
                max(
                    0,
                    ceil((value["expires_at"] - timezone.now()).total_seconds()),
                ),
            ),
            httponly=True,
            secure=settings.SESSION_COOKIE_SECURE,
            samesite="Lax",
        )
    elif not value["allowed"]:
        response.delete_cookie(COOKIE, samesite="Lax")


@transaction.atomic
def enqueue(request, values):
    key, context = scope(request, write=True)
    if context != values["context"]:
        raise Conflict(code="ACCOUNT_CHANGED")
    QueueLock.objects.get_or_create(pk=1)
    QueueLock.objects.select_for_update().get(pk=1)
    consent = Consent.objects.select_for_update().filter(**key).first()
    grant = authorized_current(request, consent, context)
    if not grant or grant.pk != values["grant"] or consent.version != values["revision"]:
        raise Conflict(code="CONSENT_CHANGED")
    old = Outbox.objects.filter(grant=grant, client_event_id=values["event_id"]).first()
    content = {field: values[field] for field in ("flow_id", "name", "scenario", "locale")}
    # Namespace client UUIDs so one subject cannot occupy another's receiver ID.
    content["flow_id"] = uuid.uuid5(grant.pk, str(values["flow_id"]))
    if old:
        if any(getattr(old, name) != value for name, value in content.items()):
            raise Conflict
        return False
    if Outbox.objects.filter(state="pending").count() >= settings.ANALYTICS_OUTBOX_LIMIT:
        raise Unavailable
    now = timezone.now()
    Outbox.objects.create(
        grant=grant,
        client_event_id=values["event_id"],
        event_id=uuid.uuid5(grant.pk, str(values["event_id"])),
        **content,
        occurred_at=now,
        expires_at=now + timedelta(hours=23),
        synthetic=settings.ANALYTICS_SYNTHETIC,
    )
    return True


def revoke_owner(owner):
    consent = Consent.objects.select_for_update().filter(owner_id=owner).first()
    if consent:
        revoke_locked(consent)


def revoke_browser(request):
    old = browser_grant(request)
    if old:
        revoke_locked(Consent.objects.select_for_update().get(pk=old.consent_id))


def account_permission(owner):
    row = Consent.objects.filter(owner_id=owner).first()
    return {
        "allowed": bool(current(row)),
        "version": row.version if row else 0,
        "updated_at": row.updated_at if row else None,
        "history": list(
            row.grant_set.order_by("created_at").values(
                "notice_version", "adult_declared", "created_at", "expires_at", "revoked_at"
            )
        )
        if row
        else [],
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def transmit(endpoint, payload):
    base = settings.ANALYTICS_URL
    parsed = urlsplit(base)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or not settings.ANALYTICS_INGEST_TOKEN
    ):
        raise Unavailable
    project = settings.ANALYTICS_PROJECT
    if not project or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in project):
        raise Unavailable
    host = settings.ANALYTICS_HTTP_HOST
    if host and not re.fullmatch(r"[A-Za-z0-9.-]+(?::[0-9]{1,5})?", host):
        raise Unavailable
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + settings.ANALYTICS_INGEST_TOKEN,
    }
    if host:
        headers["Host"] = host
    request = Request(
        base.rstrip("/") + f"/internal/v1/{project}/{endpoint}/",
        data=json.dumps(payload).encode(),
        method="POST",
        headers=headers,
    )
    with build_opener(ProxyHandler({}), NoRedirect).open(request, timeout=5) as response:
        if endpoint == "erase" and response.status == 204:
            return True
        data = response.read(65537)
        if endpoint != "events" or response.status != 202 or len(data) > 65536:
            raise Unavailable
        value = json.loads(data)
        if (
            not isinstance(value, dict)
            or set(value) != {"accepted"}
            or type(value["accepted"]) is not bool
        ):
            raise Unavailable
        return value["accepted"]


def retry(row):
    row.attempts += 1
    row.failure_code = "RECEIVER_UNAVAILABLE"
    row.next_attempt_at = timezone.now() + timedelta(
        seconds=min(900, 30 * 2 ** min(row.attempts, 5))
    )
    row.save(update_fields=["attempts", "failure_code", "next_attempt_at"])


@transaction.atomic
def deliver(pk):
    initial = Outbox.objects.filter(pk=pk).first()
    if not initial:
        return
    # Same grant lock as revoke: an already-started request can finish, then erase
    # removes it; the receiver's tombstone rejects any delayed retry after erase.
    grant = (
        Grant.objects.select_for_update(of=("self",))
        .select_related("consent")
        .get(pk=initial.grant_id)
    )
    row = Outbox.objects.select_for_update().get(pk=pk)
    if row.state != "pending" or row.next_attempt_at > timezone.now():
        return
    if (
        grant.revoked_at
        or grant.notice_version != NOTICE
        or not grant.adult_declared
        or not grant.consent.allowed
        or (grant.expires_at and grant.expires_at <= timezone.now())
    ):
        row.state = "cancelled"
    elif row.expires_at <= timezone.now():
        row.state = "expired"
    else:
        try:
            accepted = transmit(
                "events",
                {
                    "event_id": str(row.event_id),
                    "subject_id": grant.pseudonym,
                    "subject_kind": grant.kind,
                    "name": row.name,
                    "occurred_at": row.occurred_at.isoformat(),
                    "scenario": row.scenario,
                    "flow_id": str(row.flow_id),
                    "page": row.scenario.replace("-", "_"),
                    "locale": row.locale,
                    "synthetic": row.synthetic,
                },
            )
        except (Unavailable, URLError, HTTPError, OSError, ValueError):
            retry(row)
            return
        row.attempts += 1
        row.state = "delivered" if accepted else "acknowledged"
    row.failure_code = ""
    row.save(update_fields=["state", "failure_code", "attempts"])


@transaction.atomic
def erase(pk):
    row = Erasure.objects.select_for_update().filter(pk=pk).first()
    if not row or row.state == "complete" or row.next_attempt_at > timezone.now():
        return
    try:
        transmit("erase", {"subject_id": row.pseudonym})
    except (Unavailable, URLError, HTTPError, OSError, ValueError):
        retry(row)
        return
    row.state, row.completed_at, row.failure_code = "complete", timezone.now(), ""
    row.attempts += 1
    row.save()


@transaction.atomic
def expire():
    now = timezone.now()
    ids = list(
        Grant.objects.filter(revoked_at__isnull=True, expires_at__lte=now).values_list(
            "consent_id", flat=True
        )[:100]
    )
    for consent in Consent.objects.select_for_update().filter(pk__in=ids).order_by("pk"):
        revoke_locked(consent)
    Outbox.objects.filter(state="pending", expires_at__lte=now).update(state="expired")
    Outbox.objects.exclude(state="pending").filter(occurred_at__lt=now - timedelta(days=7)).delete()
    Withdrawal.objects.filter(created_at__lt=now - timedelta(days=35)).delete()
    Erasure.objects.filter(state="complete", completed_at__lt=now - timedelta(days=35)).delete()
    Grant.objects.filter(revoked_at__lt=now - timedelta(days=35)).exclude(
        pseudonym__in=Erasure.objects.filter(state="pending").values("pseudonym")
    ).delete()
    Consent.objects.filter(
        allowed=False, updated_at__lt=now - timedelta(days=90), grant__isnull=True
    ).delete()
    from django.contrib.auth import get_user_model

    Consent.objects.filter(
        allowed=False,
        owner_id__isnull=False,
        updated_at__lt=now - timedelta(days=35),
        grant__isnull=True,
    ).exclude(owner_id__in=get_user_model().objects.values("pk")).delete()
