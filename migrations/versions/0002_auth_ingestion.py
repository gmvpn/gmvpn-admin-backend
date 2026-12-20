"""Add missing contract history tables and authentication/ingestion support.

Revision ID: 0002_auth_ingestion
Revises: 0001_initial
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_auth_ingestion"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

UUID = sa.Uuid(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    # These history tables were already represented in ORM metadata but were
    # absent from the initial migration. Add them before enabling the API.
    op.create_table(
        "backend_run_history",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("workflow_run_id", sa.String(100)),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("configs_discovered", sa.Integer()),
        sa.Column("configs_tested", sa.Integer()),
        sa.Column("configs_passed", sa.Integer()),
        sa.Column("configs_failed", sa.Integer()),
        sa.Column("configs_published", sa.Integer()),
        sa.Column("probe_jobs_created", sa.Integer()),
        sa.Column("probe_jobs_completed", sa.Integer()),
        sa.Column("error_count", sa.Integer()),
        sa.Column("summary_json", JSONB),
    )
    op.create_index("ix_backend_run_history_workflow_run_id", "backend_run_history", ["workflow_run_id"])

    op.create_table(
        "probe_batch_history",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("batch_id", sa.String(160), nullable=False, unique=True),
        sa.Column("probe_id", sa.String(160), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("assigned_count", sa.Integer()),
        sa.Column("processed_count", sa.Integer()),
        sa.Column("passed_count", sa.Integer()),
        sa.Column("failed_count", sa.Integer()),
        sa.Column("skipped_count", sa.Integer()),
        sa.Column("average_speed_kbps", sa.Numeric(16, 3)),
        sa.Column("total_bytes_read", sa.BigInteger()),
        sa.Column("error_count", sa.Integer()),
    )
    op.create_index("ix_probe_batch_history_probe_id", "probe_batch_history", ["probe_id"])

    op.create_table(
        "probe_heartbeat_history",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("probe_id", sa.String(160), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("app_version", sa.String(80)),
        sa.Column("network_transport", sa.String(40)),
        sa.Column("battery_percent", sa.Integer()),
        sa.Column("service_status", sa.String(40)),
    )
    op.create_index("ix_probe_heartbeat_probe_sent", "probe_heartbeat_history", ["probe_id", "sent_at"])

    op.create_table(
        "subscription_snapshots",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("commit_sha", sa.String(64)),
        sa.Column("total_configs", sa.Integer()),
        sa.Column("protocol_counts", JSONB),
        sa.Column("content_hash", sa.String(128), nullable=False),
    )
    op.create_index("ix_subscription_snapshots_captured_at", "subscription_snapshots", ["captured_at"])

    op.create_table(
        "workflow_run_history",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("repository", sa.String(200), nullable=False),
        sa.Column("workflow_id", sa.String(100)),
        sa.Column("run_id", sa.String(100), nullable=False, unique=True),
        sa.Column("run_number", sa.Integer()),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("conclusion", sa.String(40)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("duration_seconds", sa.Integer()),
        sa.Column("branch", sa.String(200)),
        sa.Column("commit_sha", sa.String(64)),
        sa.Column("actor", sa.String(120)),
    )
    op.create_index("ix_workflow_run_history_repository", "workflow_run_history", ["repository"])

    op.create_table(
        "vpn_connection_history",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("installation_id", UUID, nullable=False),
        sa.Column("session_id", UUID),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("config_hash", sa.String(128)),
        sa.Column("duration_seconds", sa.Integer()),
        sa.Column("payload_json", JSONB),
    )
    op.create_index("ix_vpn_connection_history_installation_id", "vpn_connection_history", ["installation_id"])

    op.create_table(
        "app_session_history",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("installation_id", UUID, nullable=False),
        sa.Column("session_id", UUID, nullable=False, unique=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("duration_seconds", sa.Integer()),
        sa.Column("app_version", sa.String(80)),
        sa.Column("termination_reason", sa.String(100)),
    )
    op.create_index("ix_app_session_history_installation_id", "app_session_history", ["installation_id"])

    op.create_table(
        "daily_usage_metrics",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("metric_date", sa.Date(), nullable=False),
        sa.Column("metric_key", sa.String(140), nullable=False),
        sa.Column("metric_value", sa.Numeric(24, 6)),
        sa.Column("dimensions_hash", sa.String(128), nullable=False),
        sa.Column("dimensions_json", JSONB, nullable=False),
        sa.Column("source_status", sa.String(40), nullable=False),
        sa.UniqueConstraint("metric_date", "metric_key", "dimensions_hash", name="uq_daily_usage_metric_dimension"),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("actor_type", sa.String(40), nullable=False),
        sa.Column("actor_id", sa.String(160)),
        sa.Column("action", sa.String(120), nullable=False),
        sa.Column("target_type", sa.String(100)),
        sa.Column("target_id", sa.String(160)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("outcome", sa.String(40), nullable=False),
        sa.Column("details_json", JSONB),
    )

    # The initial migration omitted two indexes already declared by the ORM.
    op.create_index("ix_source_instances_last_seen_at", "source_instances", ["last_seen_at"])
    op.create_index("ix_system_snapshots_source_time", "system_snapshots", ["source", "captured_at"])

    op.create_table(
        "admin_sessions",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("admin_user_id", UUID, sa.ForeignKey("admin_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("refresh_token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_admin_sessions_admin_user_id", "admin_sessions", ["admin_user_id"])
    op.create_index("ix_admin_sessions_expires_at", "admin_sessions", ["expires_at"])

    op.create_table(
        "api_credentials",
        sa.Column("id", UUID, primary_key=True, nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("credential_type", sa.String(30), nullable=False),
        sa.Column("token_prefix", sa.String(24), nullable=False, unique=True),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("source_instance_id", sa.String(160), nullable=False),
        sa.Column("scopes", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_api_credentials_expires_at", "api_credentials", ["expires_at"])
    op.create_index("ix_api_credentials_source_instance", "api_credentials", ["source", "source_instance_id"])

    op.create_table(
        "login_attempts",
        sa.Column("key_hash", sa.String(64), primary_key=True, nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("login_attempts")
    op.drop_index("ix_api_credentials_source_instance", table_name="api_credentials")
    op.drop_index("ix_api_credentials_expires_at", table_name="api_credentials")
    op.drop_table("api_credentials")
    op.drop_index("ix_admin_sessions_expires_at", table_name="admin_sessions")
    op.drop_index("ix_admin_sessions_admin_user_id", table_name="admin_sessions")
    op.drop_table("admin_sessions")
    op.drop_index("ix_system_snapshots_source_time", table_name="system_snapshots")
    op.drop_index("ix_source_instances_last_seen_at", table_name="source_instances")
    op.drop_table("audit_logs")
    op.drop_table("daily_usage_metrics")
    op.drop_index("ix_app_session_history_installation_id", table_name="app_session_history")
    op.drop_table("app_session_history")
    op.drop_index("ix_vpn_connection_history_installation_id", table_name="vpn_connection_history")
    op.drop_table("vpn_connection_history")
    op.drop_index("ix_workflow_run_history_repository", table_name="workflow_run_history")
    op.drop_table("workflow_run_history")
    op.drop_index("ix_subscription_snapshots_captured_at", table_name="subscription_snapshots")
    op.drop_table("subscription_snapshots")
    op.drop_index("ix_probe_heartbeat_probe_sent", table_name="probe_heartbeat_history")
    op.drop_table("probe_heartbeat_history")
    op.drop_index("ix_probe_batch_history_probe_id", table_name="probe_batch_history")
    op.drop_table("probe_batch_history")
    op.drop_index("ix_backend_run_history_workflow_run_id", table_name="backend_run_history")
    op.drop_table("backend_run_history")
