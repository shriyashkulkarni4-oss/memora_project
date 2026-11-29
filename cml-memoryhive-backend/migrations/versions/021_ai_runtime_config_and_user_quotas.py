"""Add runtime AI configuration and per-user daily token quota overrides.

Revision ID: 021
Revises: 020
"""

import sqlalchemy as sa
from alembic import op

revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("daily_token_limit", sa.Integer(), nullable=True))
    op.create_table(
        "ai_runtime_configs",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("active_preset", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=255), nullable=True),
        sa.Column("base_url", sa.String(length=512), nullable=True),
        sa.Column("encrypted_api_key", sa.Text(), nullable=True),
        sa.Column("plan_name", sa.String(length=120), nullable=True),
        sa.Column(
            "external_content_allowed",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "daily_token_budget", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "monthly_token_budget", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "daily_cost_budget_usd", sa.Float(), server_default="0", nullable=False
        ),
        sa.Column(
            "monthly_cost_budget_usd", sa.Float(), server_default="0", nullable=False
        ),
        sa.Column(
            "per_user_daily_token_quota",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("ai_runtime_configs")
    op.drop_column("users", "daily_token_limit")
