"""Add authentication sessions, API credentials and login throttling.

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
