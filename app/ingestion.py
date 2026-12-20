import hmac
import json
import re
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import ApiCredential, IngestionEvent
from app.security import hash_token
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

router = APIRouter(prefix="/api/v1/ingest", tags=["ingestion"])
credential_scheme = HTTPBearer(auto_error=False)
SourceName = Literal[
    "goatvpn", "probe", "backend", "subscription", "github", "telegram_scraper", "engine"
]


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    schema_version: int = Field(ge=1, le=1)
    source: SourceName
    source_instance_id: str = Field(min_length=1, max_length=160)
    event_type: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    occurred_at: datetime
    sent_at: datetime
    sequence_number: int = Field(ge=0)
    correlation_id: UUID | None = None
    session_id: UUID | None = None
    payload: dict[str, Any]
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("occurred_at", "sent_at")
    @classmethod
    def require_timezone_and_normalize_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp must include a UTC offset")
        return value.astimezone(timezone.utc)


class IngestBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: UUID
    source: SourceName
    events: list[dict[str, Any]] = Field(min_length=1, max_length=100)


def _contains_sensitive_content(value: Any) -> bool:
    forbidden_fragments = (
        "password", "passwd", "token", "secret", "authorization", "private_key",
        "config_url", "config_link", "raw_config", "connection_uri",
        "imei", "imsi", "phone", "email", "serial_number", "android_id",
        "mac_address", "hardware_id", "advertising_id", "subscriber_id",
        "sim_serial", "device_id",
    )
    if isinstance(value, dict):
        for key, child in value.items():
            normalized_key = re.sub(r"[^a-z0-9]+", "_", str(key).casefold()).strip("_")
            if any(fragment in normalized_key for fragment in forbidden_fragments) or _contains_sensitive_content(child):
                return True
    elif isinstance(value, list):
        return any(_contains_sensitive_content(item) for item in value)
    elif isinstance(value, str):
        return re.search(r"(?:vless|vmess|ss|trojan|hysteria2)://", value, re.IGNORECASE) is not None
    return False


def get_device_credential(
    credentials: HTTPAuthorizationCredentials | None = Depends(credential_scheme),
    db: Session = Depends(get_db),
) -> ApiCredential:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid device credential",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized
    token = credentials.credentials
    prefix, separator, secret = token.partition(".")
    if not separator or not secret or not re.fullmatch(r"gmad_[a-f0-9]{12}", prefix):
        raise unauthorized

    credential = db.scalar(select(ApiCredential).where(ApiCredential.token_prefix == prefix))
    now = datetime.now(timezone.utc)
    if (
        credential is None
        or credential.credential_type != "device"
        or credential.revoked_at is not None
        or (credential.expires_at is not None and credential.expires_at <= now)
        or not hmac.compare_digest(credential.token_hash, hash_token(token))
        or "ingest:events" not in (credential.scopes or [])
    ):
        raise unauthorized
    credential.last_used_at = now
    db.commit()
    return credential


@router.post("/events")
def ingest_events(
    batch: IngestBatch,
    credential: ApiCredential = Depends(get_device_credential),
    db: Session = Depends(get_db),
) -> dict:
    if len(batch.events) > settings.max_ingest_batch_size:
        raise HTTPException(status_code=413, detail="Batch exceeds configured event limit")
    if batch.source != credential.source:
        raise HTTPException(status_code=403, detail="Credential is not authorized for this source")

    accepted_events: list[EventEnvelope] = []
    errors: list[dict[str, Any]] = []
    for index, raw_event in enumerate(batch.events):
        try:
            event = EventEnvelope.model_validate(raw_event)
            if event.source != batch.source:
                raise ValueError("event source does not match batch source")
            if _contains_sensitive_content(event.payload) or _contains_sensitive_content(event.metadata):
                raise ValueError("event contains prohibited sensitive content")
            if event.source_instance_id != credential.source_instance_id:
                raise ValueError("event instance does not match credential")
            event_size = len(json.dumps(event.model_dump(mode="json"), separators=(",", ":")).encode("utf-8"))
            if len(json.dumps(event.payload, separators=(",", ":")).encode("utf-8")) > 65_536:
                raise ValueError("payload exceeds 64 KiB")
            if len(json.dumps(event.metadata, separators=(",", ":")).encode("utf-8")) > 16_384:
                raise ValueError("metadata exceeds 16 KiB")
            if event_size > 98_304:
                raise ValueError("event exceeds 96 KiB")
            accepted_events.append(event)
        except (ValidationError, ValueError, TypeError):
            errors.append({"index": index, "code": "INVALID_EVENT"})

    inserted_count = 0
    if accepted_events:
        rows = [
            {
                "id": uuid4(),
                "event_id": event.event_id,
                "schema_version": event.schema_version,
                "source": event.source,
                "source_instance_id": event.source_instance_id,
                "event_type": event.event_type,
                "occurred_at": event.occurred_at,
                "sent_at": event.sent_at,
                "sequence_number": event.sequence_number,
                "correlation_id": event.correlation_id,
                "session_id": event.session_id,
                "payload_json": event.payload,
                "metadata_json": event.metadata,
                "processing_status": "RECEIVED",
            }
            for event in accepted_events
        ]
        statement = (
            pg_insert(IngestionEvent)
            .values(rows)
            .on_conflict_do_nothing(
                index_elements=["source", "source_instance_id", "event_id"]
            )
            .returning(IngestionEvent.event_id)
        )
        inserted_ids = db.execute(statement).scalars().all()
        inserted_count = len(inserted_ids)
        db.commit()

    valid_count = len(accepted_events)
    return {
        "batch_id": str(batch.batch_id),
        "accepted": inserted_count,
        "duplicates": valid_count - inserted_count,
        "rejected": len(errors),
        "errors": errors,
    }
