import copy
import uuid

import pytest
from django.conf import settings
from django.test import override_settings
from test_editorial import editor as editor
from test_editorial import editorial_case as editorial_case


@pytest.fixture(autouse=True)
def isolated_auth_counters():
    # Independent tests retain real cache/rate-limit behavior in distinct namespaces.
    config = copy.deepcopy(settings.CACHES)
    config["default"]["KEY_PREFIX"] = "anspruchradar-pytest-" + uuid.uuid4().hex
    # Preserve the real module identity used by the destructive synthetic seed guard.
    with override_settings(CACHES=config, SETTINGS_MODULE=settings.SETTINGS_MODULE):
        yield
