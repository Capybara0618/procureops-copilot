"""Remove project columns that are no longer part of the domain model.

Revision ID: 20260728_0005
Revises: 20260728_0004
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260728_0005"
down_revision = "20260728_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("procurement_projects") as batch:
        batch.drop_column("business_value")
        batch.drop_column("target_go_live_date")
        batch.drop_column("chat_session_id")


def downgrade() -> None:
    with op.batch_alter_table("procurement_projects") as batch:
        batch.add_column(
            sa.Column(
                "chat_session_id",
                sa.String(length=36),
                nullable=False,
                server_default="",
            )
        )
        batch.add_column(
            sa.Column(
                "target_go_live_date",
                sa.String(length=20),
                nullable=False,
                server_default="",
            )
        )
        batch.add_column(
            sa.Column(
                "business_value",
                sa.Text(),
                nullable=False,
                server_default="",
            )
        )
    # The defaults above are only needed to populate existing rows while the
    # non-null columns are restored. The original 0004 schema had no server
    # defaults, so remove them once the backfill is complete.
    with op.batch_alter_table("procurement_projects") as batch:
        batch.alter_column("chat_session_id", server_default=None)
        batch.alter_column("target_go_live_date", server_default=None)
        batch.alter_column("business_value", server_default=None)
