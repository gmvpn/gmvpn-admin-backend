from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.ingestion import EventEnvelope, IngestBatch


def valid_event():
    return {
        "event_id": str(uuid4()),
        "schema_version": 1,
        "source": "probe",
        "source_instance_id": "probe-installation-01",
        "event_type": "PROBE_BATCH_COMPLETED",
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "sequence_number": 12,
        "correlation_id": str(uuid4()),
        "session_id": str(uuid4()),
        "payload": {"processed_count": 10},
        "metadata": {"app_version": "1.0.0", "platform": "android"},
    }


def test_event_envelope_accepts_contract_fields_and_normalizes_utc():
    event = EventEnvelope.model_validate(valid_event())
    assert event.source == "probe"
    assert event.occurred_at.utcoffset().total_seconds() == 0


def test_event_envelope_rejects_naive_timestamps():
    data = valid_event()
    data["occurred_at"] = "2026-12-20T08:30:00"
    with pytest.raises(ValidationError):
        EventEnvelope.model_validate(data)


def test_event_envelope_rejects_unknown_fields():
    data = valid_event()
    data["secret"] = "must-not-be-accepted"
    with pytest.raises(ValidationError):
        EventEnvelope.model_validate(data)


def test_batch_is_bounded_and_requires_at_least_one_event():
    with pytest.raises(ValidationError):
        IngestBatch.model_validate({"batch_id": str(uuid4()), "source": "probe", "events": []})
    batch = IngestBatch.model_validate(
        {"batch_id": str(uuid4()), "source": "probe", "events": [valid_event()]}
    )
    assert len(batch.events) == 1


def test_sensitive_payload_keys_and_embedded_config_links_are_rejected():
    from app.ingestion import _contains_sensitive_content

    assert _contains_sensitive_content({"access_token": "do-not-ingest"})
    assert _contains_sensitive_content({"debug": "received link: vless://example"})
    assert not _contains_sensitive_content({"config_hash": "a1b2c3", "download_speed_kbps": 42})


def test_sensitive_hardware_and_personal_identifiers_are_rejected():
    from app.ingestion import _contains_sensitive_content

    assert _contains_sensitive_content({"imei": "123456789012345"})
    assert _contains_sensitive_content({"device": {"serial number": "SN-001"}})
    assert _contains_sensitive_content({"android_id": "opaque-hardware-id"})
    assert _contains_sensitive_content({"contact": {"phone_number": "+10000000000"}})
    assert not _contains_sensitive_content({"device_model": "Redmi Note 9S", "manufacturer": "Xiaomi"})
