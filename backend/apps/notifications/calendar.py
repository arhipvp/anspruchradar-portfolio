"""Scheduling boundaries are operational windows, never invented legal hours."""

import calendar
import hashlib
import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")


def version(deadline):
    value = [
        str(deadline.action.revision.case_id),
        str(deadline.action.identity),
        deadline.precision,
        str(deadline.date),
        str(deadline.instant),
        deadline.timezone,
    ]
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()


def day(deadline):
    return (
        deadline.date
        if deadline.precision == "date"
        else deadline.instant.astimezone(ZoneInfo(deadline.timezone)).date()
    )


def expiry(deadline, scheduled):
    end = datetime.combine(
        scheduled.astimezone(BERLIN).date() + timedelta(days=1), time.min, BERLIN
    )
    if deadline.precision == "instant":
        end = min(end, deadline.instant)
    return end.astimezone(UTC)


def points(deadline):
    date = day(deadline)
    year, month = (date.year - 1, 12) if date.month == 1 else (date.year, date.month - 1)
    month_day = date.replace(
        year=year, month=month, day=min(date.day, calendar.monthrange(year, month)[1])
    )
    for name, point_date in (
        ("month", month_day),
        ("week", date - timedelta(days=7)),
        ("three_days", date - timedelta(days=3)),
    ):
        due = datetime.combine(point_date, time(10), BERLIN).astimezone(UTC)
        yield name, due, expiry(deadline, due)


def fresh(deadline, point, now):
    revision, source = deadline.action.revision, deadline.source
    age = timedelta(days=7 if point in {"month", "appearance"} else 1)
    return bool(
        revision.reviewed_at
        and revision.review_due_at
        and revision.review_due_at > now
        and revision.reviewed_at <= now
        and now - revision.reviewed_at <= age
        and source.access == "read"
        and source.read_at
        and source.read_at <= now
        and now - source.read_at <= age
        and deadline.confirmation == "confirmed"
        and deadline.action.availability == "open"
        and (
            deadline.instant > now
            if deadline.precision == "instant"
            else deadline.date >= now.astimezone(ZoneInfo(deadline.timezone)).date()
        )
    )
