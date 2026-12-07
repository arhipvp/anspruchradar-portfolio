"""Closed local auth, standard CSRF, bounded bodies and verified staff access."""

from allauth.account.models import EmailAddress
from django.conf import settings
from django.db import DatabaseError, transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.utils import translation
from redis.exceptions import RedisError

from apps.checks.limits import RateLimited, Unavailable, rate_limit
from apps.notifications.crypto import ring


class AccountSafetyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def process_exception(self, request, exception):
        if request.path.startswith("/_allauth/") and isinstance(
            exception, (DatabaseError, RedisError, OSError, Unavailable)
        ):
            return self.error(503, "SERVICE_UNAVAILABLE")
        return None

    def __call__(self, request):
        if settings.RECOVERY_ISOLATED:
            return self.error(503, "RECOVERY_CLOSED")
        auth = request.path.startswith("/_allauth/")
        private = (
            "/radar/" in request.path or "/konto/" in request.path or "/account/" in request.path
        )
        if request.path.startswith("/staff/") and request.user.is_authenticated:
            if not request.user.is_staff:
                return JsonResponse({"code": "FORBIDDEN"}, status=403)
            if not EmailAddress.objects.filter(
                user=request.user, email=request.user.email, verified=True
            ).exists():
                return HttpResponseRedirect("/de/konto/bestaetigen/")
        if not auth:
            response = self.get_response(request)
        else:
            if not settings.ENABLE_LOCAL_ACCOUNTS:
                return self.error(404, "NOT_FOUND")
            locale = request.headers.get("Accept-Language", "de").split(",")[0].split("-")[0]
            request.account_locale = locale if locale in {"de", "en"} else "de"
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                if CsrfViewMiddleware(lambda _: None).process_view(request, lambda _: None, (), {}):
                    return self.error(403, "CSRF_FAILED")
                if len(request.body) > 32768:
                    return self.error(400, "INVALID_REQUEST")
                if (
                    settings.PUBLIC_MODE
                    and request.method == "POST"
                    and request.path.endswith("/auth/signup")
                    and request.headers.get("X-AnspruchRadar-Declaration")
                    != settings.ACCOUNT_DECLARATION_VERSION
                ):
                    return self.error(400, "ACCOUNT_DECLARATION_REQUIRED")
                # Logout remains available when the counter or mail transport is down.
                if not (request.method == "DELETE" and request.path.endswith("/auth/session")):
                    try:
                        rate_limit(request, "all", namespace="accounts")
                        if request.path.endswith(
                            (
                                "/auth/signup",
                                "/auth/password/request",
                                "/auth/password/reset",
                                "/auth/email/verify",
                                "/auth/email/verify/resend",
                                "/account/email",
                                "/account/password/change",
                            )
                        ):
                            ring()
                    except RateLimited:
                        return self.error(429, "RATE_LIMITED")
                    except (Unavailable, RedisError, OSError):
                        return self.error(503, "SERVICE_UNAVAILABLE")
            try:
                with translation.override(request.account_locale):
                    with transaction.atomic():
                        response = self.get_response(request)
                        if response.status_code >= 500:
                            transaction.set_rollback(True)
            except (DatabaseError, RedisError, OSError, Unavailable):
                return self.error(503, "SERVICE_UNAVAILABLE")
            get_token(request)
        if auth or private:
            response["Cache-Control"] = "private, no-store"
            response["Referrer-Policy"] = "no-referrer"
        return response

    @staticmethod
    def error(status, code):
        response = JsonResponse({"status": status, "code": code}, status=status)
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        if status == 429:
            response["Retry-After"] = "60"
        return response
