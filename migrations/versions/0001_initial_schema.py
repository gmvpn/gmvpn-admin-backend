"""Initial GMVPN Admin schema.

Revision ID: 0001_initial
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

UUID = sa.Uuid(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "admin_users",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("username", sa.String(80), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True)),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "projects",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("project_key", sa.String(80), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("repository", sa.String(200)),
        sa.Column("source_type", sa.String(40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "metric_definitions",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("metric_key", sa.String(120), nullable=False, unique=True),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("unit", sa.String(40)),
        sa.Column("calculation_method", sa.Text()),
        sa.Column("source", sa.String(60), nullable=False),
        sa.Column("availability_status", sa.String(40), nullable=False),
        sa.Column("refresh_interval_seconds", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "schema_versions",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("source", sa.String(60), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("compatibility_notes", sa.Text()),
        sa.UniqueConstraint("source", "schema_version", name="uq_schema_version_source_version"),
    )
    op.create_table(
        "source_instances",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("instance_id", sa.String(160), nullable=False),
        sa.Column("instance_type", sa.String(40), nullable=False),
        sa.Column("app_version", sa.String(80)),
        sa.Column("registered_at", sa.DateTime(timezone=True)),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("metadata_json", JSONB, nullable=False),
        sa.UniqueConstraint("project_id", "instance_id", name="uq_source_instance_project_instance"),
    )
    op.create_table(
        "ingestion_events",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("event_id", UUID, nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("source_instance_id", sa.String(160), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("sequence_number", sa.Integer()),
        sa.Column("correlation_id", UUID),
        sa.Column("session_id", UUID),
        sa.Column("payload_json", JSONB, nullable=False),
        sa.Column("metadata_json", JSONB, nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("processing_status", sa.String(30), nullable=False),
        sa.UniqueConstraint("source", "source_instance_id", "event_id", name="uq_ingestion_event_idempotency"),
    )
    op.create_index("ix_ingestion_events_received_at", "ingestion_events", ["received_at"])
    op.create_index("ix_ingestion_events_source_type_time", "ingestion_events", ["source", "event_type", "occurred_at"])
    op.create_table(
        "backend_metrics",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metric_name", sa.String(120), nullable=False),
        sa.Column("metric_value", sa.Numeric(24, 6)),
        sa.Column("unit", sa.String(40)),
        sa.Column("dimensions_json", JSONB, nullable=False),
        sa.Column("source_status", sa.String(40), nullable=False),
    )
    op.create_index("ix_backend_metrics_name_captured", "backend_metrics", ["metric_name", "captured_at"])
    op.create_table(
        "app_events",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("installation_id", UUID),
        sa.Column("session_id", UUID),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload_json", JSONB, nullable=False),
        sa.Column("app_version", sa.String(80)),
    )
    op.create_index("ix_app_events_installation_time", "app_events", ["installation_id", "occurred_at"])
    op.create_table(
        "probe_events",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("probe_id", sa.String(160), nullable=False),
        sa.Column("batch_id", sa.String(160)),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload_json", JSONB, nullable=False),
    )
    op.create_index("ix_probe_events_probe_time", "probe_events", ["probe_id", "occurred_at"])
    op.create_table(
        "github_metrics",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("repository", sa.String(200), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metric_name", sa.String(120), nullable=False),
        sa.Column("metric_value", sa.Numeric(24, 6)),
        sa.Column("dimensions_json", JSONB, nullable=False),
    )
    op.create_index("ix_github_metrics_repo_time", "github_metrics", ["repository", "captured_at"])
    op.create_table(
        "system_snapshots",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("snapshot_type", sa.String(80), nullable=False),
        sa.Column("data_json", JSONB, nullable=False),
    )
    op.create_table(
        "collector_runs",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("collector_name", sa.String(120), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("records_received", sa.Integer(), nullable=False),
        sa.Column("records_rejected", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text()),
    )
    op.create_index("ix_collector_runs_name_started", "collector_runs", ["collector_name", "started_at"])


def downgrade() -> None:
    op.drop_index("ix_collector_runs_name_started", table_name="collector_runs")
    op.drop_table("collector_runs")
    op.drop_table("system_snapshots")
    op.drop_index("ix_github_metrics_repo_time", table_name="github_metrics")
    op.drop_table("github_metrics")
    op.drop_index("ix_probe_events_probe_time", table_name="probe_events")
    op.drop_table("probe_events")
    op.drop_index("ix_app_events_installation_time", table_name="app_events")
    op.drop_table("app_events")
    op.drop_index("ix_backend_metrics_name_captured", table_name="backend_metrics")
    op.drop_table("backend_metrics")
    op.drop_index("ix_ingestion_events_source_type_time", table_name="ingestion_events")
    op.drop_index("ix_ingestion_events_received_at", table_name="ingestion_events")
    op.drop_table("ingestion_events")
    op.drop_table("source_instances")
    op.drop_table("schema_versions")
    op.drop_table("metric_definitions")
    op.drop_table("projects")
    op.drop_table("admin_users")
