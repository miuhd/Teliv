"""Milestone 4 schedule_config_json field on test_cases.

Revision ID: 0004_m4_wizard_fields
Revises: 0003_m3_engine_and_runs
Create Date: 2026-12-06
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_m4_wizard_fields"
down_revision = "0003_m3_engine_and_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")
    op.add_column(
        "test_cases",
        sa.Column("schedule_config_json", json_type, nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("test_cases", "schedule_config_json")
