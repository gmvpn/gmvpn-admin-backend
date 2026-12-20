"""Add sender timestamp to the canonical ingestion event envelope.

Revision ID: 0003_event_sent_at
Revises: 0002_auth_ingestion
"""
from alembic import op
import sqlalchemy as sa


revision = "0003_event_sent_at"
down_revision = "0002_auth_ingestion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ingestion_events",
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ingestion_events", "sent_at")
