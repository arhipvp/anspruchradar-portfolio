"""Purpose-limited links cannot authenticate or change unrelated preferences."""

from allauth.account.models import EmailAddress
from django.core import signing
from django.db import transaction
from django.utils.crypto import constant_time_compare, salted_hmac
from rest_framework.exceptions import NotFound

from apps.accounts.models import User, Watch


def email_stamp(email):
    return salted_hmac("notification-primary-email", email.lower()).hexdigest()


def make_token(notification, allowed, email):
    return signing.dumps(
        {
            "u": str(notification.owner_id),
            "e": email_stamp(email),
            "w": [
                {
                    "id": str(w.pk),
                    "v": w.consent_version,
                    "events": bool(w.events and notification.event_id),
                    "reminders": bool(w.reminders and notification.reminderpoint_set.exists()),
                }
                for w in allowed
            ],
        },
        salt="mail-optout-v1",
        compress=True,
    )


@transaction.atomic
def use_token(token, confirm, locale):
    try:
        payload = signing.loads(token, salt="mail-optout-v1", max_age=30 * 86400)
        if not User.objects.select_for_update().filter(pk=payload["u"], is_active=True).exists():
            raise ValueError
        address = EmailAddress.objects.filter(
            user_id=payload["u"], primary=True, verified=True
        ).first()
        if not address or not constant_time_compare(payload["e"], email_stamp(address.email)):
            raise ValueError
        rows = []
        for target in payload["w"]:
            watch = (
                Watch.objects.select_for_update()
                .select_related("company")
                .filter(pk=target["id"], user_id=payload["u"])
                .first()
            )
            if not watch or watch.consent_version != target["v"]:
                raise ValueError
            rows.append((watch, target))
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise NotFound from None
    result = [
        {"company": w.company.name, "events": t["events"], "reminders": t["reminders"]}
        for w, t in rows
    ]
    if confirm:
        for watch, target in rows:
            if target["events"]:
                watch.events = False
            if target["reminders"]:
                watch.reminders = False
            watch.consent_version += 1
            watch.save()
            from apps.privacy.service import record

            record(
                watch.user_id,
                "consent",
                watch.pk,
                version=watch.consent_version,
                choices={"events": watch.events, "reminders": watch.reminders},
            )
        from .service import cancel_ineligible

        cancel_ineligible(payload["u"])
    return {"confirmed": confirm, "targets": result}
