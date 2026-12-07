import json
from urllib.parse import urlencode

import pytest
from auth_helpers import staff_login
from discovery_examples import definition
from django.test import Client
from django.urls import reverse
from test_discovery_api import discovery as discovery

from apps.checks.discovery_definition import validate_discovery
from apps.checks.models import DiscoveryDraft

pytestmark = pytest.mark.django_db


def test_staff_can_save_a_valid_64k_definition_without_publishing(discovery, editor):
    _, _, company, category, other, revision, _ = discovery
    value = definition(category.pk, company.pk, other.pk, extras=44)

    def size():
        return len(json.dumps(value, ensure_ascii=False).encode())

    for node in value["nodes"]:
        if node["type"] != "question":
            continue
        for key in ("label", "help"):
            needed = 65536 - size()
            if needed > 0:
                node[key]["en"] += "x" * min(needed, 2000 - len(node[key]["en"]))
    assert size() == 65536
    validate_discovery(value)
    client = Client()
    staff_login(client, editor)
    body = urlencode({"definition": json.dumps(value, ensure_ascii=False), "_save": "Save"})
    assert len(body.encode()) > 65536
    response = client.post(
        reverse("admin:checks_discoverydraft_change", args=[1]),
        body,
        content_type="application/x-www-form-urlencoded",
    )
    assert response.status_code == 302
    current = DiscoveryDraft.objects.get()
    assert current.definition == value and current.current_revision_id == revision.pk
