"""Milestone 2 connections and project_connections tables.

Revision ID: 0002_m2_connections
Revises: 0001_m1_foundation
Create Date: 2026-12-06
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_m2_connections"
down_revision = "0001_m1_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")

    op.create_table(
        "connections",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False, unique=True),
        sa.Column("category", sa.String(50), nullable=False),
        sa.Column("connector_type", sa.String(60), nullable=False),
        sa.Column("is_stub", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("config", json_type, nullable=False),
        sa.Column("encrypted_secrets", sa.Text(), nullable=False, server_default=""),
        sa.Column("secret_fields_set", json_type, nullable=False),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_status", sa.String(30), nullable=False, server_default="untested"),
        sa.Column("last_test_message", sa.String(500), nullable=False, server_default=""),
        sa.Column("created_by", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_connections_name", "connections", ["name"], unique=True)
    op.create_index("ix_connections_category", "connections", ["category"])
    op.create_index("ix_connections_connector_type", "connections", ["connector_type"])

    op.create_table(
        "project_connections",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("connection_id", sa.Uuid(as_uuid=True), sa.ForeignKey("connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "connection_id", name="uq_project_connection"),
    )
    op.create_index("ix_project_connections_project_id", "project_connections", ["project_id"])
    op.create_index("ix_project_connections_connection_id", "project_connections", ["connection_id"])


def downgrade() -> None:
    op.drop_table("project_connections")
    op.drop_table("connections")
