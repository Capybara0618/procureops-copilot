"""Add immutable Agent review records and input freshness fingerprints.

Revision ID: 20260728_0003
Revises: 20260727_0002
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260728_0003"
down_revision = "20260727_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_reviews",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("subject_id", sa.String(length=36), nullable=False),
        sa.Column("domain", sa.String(length=30), nullable=False),
        sa.Column("input_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("recommendation", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("trace_id", sa.String(length=36), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["procurement_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trace_id"], ["trace_records.trace_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_reviews_project_id", "agent_reviews", ["project_id"])
    op.create_index("ix_agent_reviews_subject_id", "agent_reviews", ["subject_id"])
    op.create_index("ix_agent_reviews_domain", "agent_reviews", ["domain"])
    op.create_index("ix_agent_reviews_input_fingerprint", "agent_reviews", ["input_fingerprint"])
    op.create_index("ix_agent_reviews_status", "agent_reviews", ["status"])
    op.create_index("ix_agent_reviews_trace_id", "agent_reviews", ["trace_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_reviews_trace_id", table_name="agent_reviews")
    op.drop_index("ix_agent_reviews_status", table_name="agent_reviews")
    op.drop_index("ix_agent_reviews_input_fingerprint", table_name="agent_reviews")
    op.drop_index("ix_agent_reviews_domain", table_name="agent_reviews")
    op.drop_index("ix_agent_reviews_subject_id", table_name="agent_reviews")
    op.drop_index("ix_agent_reviews_project_id", table_name="agent_reviews")
    op.drop_table("agent_reviews")
