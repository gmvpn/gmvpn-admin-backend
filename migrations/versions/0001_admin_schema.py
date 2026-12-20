"""Initial GMVPN Admin schema baseline.

This baseline creates the complete initial SQLAlchemy metadata. Future schema
changes must use explicit Alembic operations in new revision files.
"""
from alembic import op

from app.models import Base
import app.models  # noqa: F401


revision = "0001_admin_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
