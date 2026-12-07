import base64
import json
import uuid
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.test import Client, override_settings
from django.utils import timezone

from apps.core.operations import healthy
from apps.measurement.models import Erasure
from apps.privacy.recovery import canonical

pytestmark = pytest.mark.django_db


def test_operations_alarm_requires_recent_real_backup_independent_signature_and_timely_jobs(
    tmp_path,
):
    key = Ed25519PrivateKey.generate()
    public = tmp_path / "public.pem"
    public.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    source = str(uuid.uuid4())
    stamp = timezone.now().isoformat()
    with override_settings(
        PUBLIC_MODE=True,
        OPERATIONS_STATE_DIR=str(tmp_path),
        RECOVERY_SOURCE_ID=source,
        RECOVERY_PUBLIC_KEY_FILE=str(public),
    ):
        assert not healthy()
        (tmp_path / "backup-status.json").write_text(
            json.dumps({"last_successful_at": stamp, "source_id": source, "failure_code": ""})
        )
        (tmp_path / "checkpoint-status.json").write_text(
            json.dumps({"exported_at": stamp, "failure_code": ""})
        )
        (tmp_path / "retention-status.json").write_text(
            json.dumps({"last_successful_at": stamp, "failure_code": ""})
        )
        receipt = {
            "schema_version": 1,
            "kind": "anspruchradar-offsite-copy",
            "source_id": source,
            "snapshot_id": "a" * 64,
            "archive_sha256": "b" * 64,
            "copied_at": stamp,
            "snapshot_time": stamp,
        }

        def signed(values):
            body = {**values, "signature": base64.b64encode(key.sign(canonical(values))).decode()}
            (tmp_path / "offsite-status.json").write_text(json.dumps(body))

        signed(receipt)
        assert healthy()
        response = Client().get("/health/operations/")
        assert response.status_code == 200 and response.json() == {"status": "ok"}
        signed({**receipt, "snapshot_time": (timezone.now() - timedelta(hours=25)).isoformat()})
        assert not healthy()
        signed(receipt)
        (tmp_path / "offsite-status.json").write_text(
            json.dumps({**receipt, "signature": base64.b64encode(b"invalid").decode()})
        )
        assert not healthy()
        signed(receipt)
        Erasure.objects.create(
            pseudonym="a" * 64, requested_at=timezone.now() - timedelta(minutes=31)
        )
        response = Client().get("/health/operations/")
        assert response.status_code == 503 and response.json() == {"status": "unavailable"}
        assert response["Cache-Control"] == "no-store" and len(response.content) < 100
