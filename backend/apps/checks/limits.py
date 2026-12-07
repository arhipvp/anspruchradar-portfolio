"""Only short-lived counters, never answers or raw addresses."""

from django.conf import settings
from django.utils.crypto import salted_hmac
from redis import Redis
from redis.exceptions import RedisError
from rest_framework.exceptions import APIException


class Unavailable(APIException):
    status_code = 503


class RateLimited(APIException):
    status_code = 429

    def __init__(self, seconds=60):
        self.wait = seconds
        super().__init__()


SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


def rate_limit(request, case_id, *, namespace="checks", maximum=120, seconds=60):
    # X-Real-IP is replaced, not appended, by the only ingress. Backend has no host port.
    address = request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR", "")
    digest = salted_hmac(
        f"{namespace}-rate-v1", f"{case_id}:{address}", algorithm="sha256"
    ).hexdigest()
    client = None
    try:
        client = Redis.from_url(
            settings.CHECK_RATE_LIMIT_URL, socket_timeout=1, socket_connect_timeout=1
        )
        if client.eval(SCRIPT, 1, f"anspruchradar:{namespace}:v1:" + digest, seconds) > maximum:
            raise RateLimited(seconds)
    except RedisError as error:
        raise Unavailable from error
    finally:
        if client is not None:
            client.close()
