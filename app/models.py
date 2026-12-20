from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,
    UniqueConstraint, Uuid, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AdminUser(TimestampMixin, Base):
    __tablename__ = "admin_users"
    id: Mapped[uuid.UUID] = uuid_pk()
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    id: Mapped[uuid.UUID] = uuid_pk()
    project_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    repository: Mapped[str | None] = mapped_column(String(200))
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SourceInstance(Base):
    __tablename__ = "source_instances"
    __table_args__ = (UniqueConstraint("project_id", "instance_id", name="uq_source_instance_project_instance"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    instance_id: Mapped[str] = mapped_column(String(160), nullable=False)
    instance_type: Mapped[str] = mapped_column(String(40), nullable=False)
    app_version: Mapped[str | None] = mapped_column(String(80))
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="UNKNOWN")
    metadata_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class IngestionEvent(Base):
    __tablename__ = "ingestion_events"
    __table_args__ = (
        UniqueConstraint("source", "source_instance_id", "event_id", name="uq_ingestion_event_idempotency"),
        Index("ix_ingestion_events_received_at", "received_at"),
        Index("ix_ingestion_events_source_type_time", "source", "event_type", "occurred_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    source_instance_id: Mapped[str] = mapped_column(String(160), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    sequence_number: Mapped[int | None] = mapped_column(Integer)
    correlation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    session_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    metadata_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    processing_status: Mapped[str] = mapped_column(String(30), nullable=False, default="RECEIVED")


class BackendMetric(Base):
    __tablename__ = "backend_metrics"
    __table_args__ = (Index("ix_backend_metrics_name_captured", "metric_name", "captured_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(120), nullable=False)
    metric_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 6))
    unit: Mapped[str | None] = mapped_column(String(40))
    dimensions_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    source_status: Mapped[str] = mapped_column(String(40), nullable=False)


class AppEvent(Base):
    __tablename__ = "app_events"
    __table_args__ = (Index("ix_app_events_installation_time", "installation_id", "occurred_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    installation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    session_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    app_version: Mapped[str | None] = mapped_column(String(80))


class ProbeEvent(Base):
    __tablename__ = "probe_events"
    __table_args__ = (Index("ix_probe_events_probe_time", "probe_id", "occurred_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    probe_id: Mapped[str] = mapped_column(String(160), nullable=False)
    batch_id: Mapped[str | None] = mapped_column(String(160))
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class GithubMetric(Base):
    __tablename__ = "github_metrics"
    __table_args__ = (Index("ix_github_metrics_repo_time", "repository", "captured_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    repository: Mapped[str] = mapped_column(String(200), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(120), nullable=False)
    metric_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 6))
    dimensions_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class SystemSnapshot(Base):
    __tablename__ = "system_snapshots"
    __table_args__ = (Index("ix_system_snapshots_source_time", "source", "captured_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    snapshot_type: Mapped[str] = mapped_column(String(80), nullable=False)
    data_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class MetricDefinition(TimestampMixin, Base):
    __tablename__ = "metric_definitions"
    id: Mapped[uuid.UUID] = uuid_pk()
    metric_key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(String(40))
    calculation_method: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    availability_status: Mapped[str] = mapped_column(String(40), nullable=False)
    refresh_interval_seconds: Mapped[int | None] = mapped_column(Integer)


class CollectorRun(Base):
    __tablename__ = "collector_runs"
    __table_args__ = (Index("ix_collector_runs_name_started", "collector_name", "started_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    collector_name: Mapped[str] = mapped_column(String(120), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    records_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)


class SchemaVersion(Base):
    __tablename__ = "schema_versions"
    __table_args__ = (UniqueConstraint("source", "schema_version", name="uq_schema_version_source_version"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    compatibility_notes: Mapped[str | None] = mapped_column(Text)
