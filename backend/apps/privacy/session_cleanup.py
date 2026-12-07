"""Recognize both completed sessions and allauth's unfinished authentication data."""

from uuid import UUID

from allauth.account.internal.stagekit import LOGIN_SESSION_KEY
from allauth.account.signals import authentication_step_completed
from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

OWNER_KEY = "_privacy_auth_owner"


def owner_ids(data):
    if not isinstance(data, dict):
        return set()
    pending = data.get(LOGIN_SESSION_KEY)
    values = [data.get("_auth_user_id"), data.get(OWNER_KEY)]
    if isinstance(pending, dict):
        values.append(pending.get("user_pk"))
    owners = set()
    for value in values:
        try:
            owners.add(str(UUID(str(value))))
        except (ValueError, TypeError, AttributeError):
            pass
    return owners


@receiver(authentication_step_completed, dispatch_uid="privacy.auth_metadata_owner")
def bind_authentication_metadata(sender, request, user, **kwargs):
    if settings.ENABLE_LOCAL_ACCOUNTS and user and user.pk:
        # The library can record a password step before login has completed.
        request.session[OWNER_KEY] = str(user.pk)


@receiver(post_save, sender=Session, dispatch_uid="privacy.discard_late_session")
def discard_late_session(sender, instance, using, **kwargs):
    if not settings.ENABLE_LOCAL_ACCOUNTS:
        return
    owners = owner_ids(instance.get_decoded())
    if not owners:
        return
    key = instance.session_key

    def discard():
        from .models import Closure

        # Inspect closure after the session commit: either it is already closed,
        # or a later closure/purge can see this now-committed session row.
        if Closure.objects.using(using).filter(owner_id__in=owners).exists():
            Session.objects.using(using).filter(session_key=key).delete()

    transaction.on_commit(discard, using=using)
