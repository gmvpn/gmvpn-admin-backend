"""Initial GMVPN Admin schema.

Revision ID: 0001_initial
"""
from alembic import op
from app.database import Base
import app.models  # noqa: F401

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Bootstrap migration for the initial schema. Future schema changes must use
    # explicit follow-up Alembic revisions; do not edit an applied revision.
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
