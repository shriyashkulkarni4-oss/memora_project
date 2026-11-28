"""Add a separate searchable description for analyzed images.

Revision ID: 020
Revises: 019
"""

import sqlalchemy as sa
from alembic import op

revision = "020"
down_revision = "019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("items", sa.Column("visual_description", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("items", "visual_description")
