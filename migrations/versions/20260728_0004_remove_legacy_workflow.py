"""Normalize legacy workflow and contract artifact names.

Revision ID: 20260728_0004
Revises: 20260728_0003
"""

from __future__ import annotations

from alembic import op


revision = "20260728_0004"
down_revision = "20260728_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # final_approval was never part of the public workflow. Existing local
    # demo rows are moved to the real signing stage before runtime support is
    # removed, so the application has one unambiguous state machine.
    op.execute(
        "UPDATE procurement_projects SET current_stage = 'signing' "
        "WHERE current_stage = 'final_approval'"
    )
    for column in ("stage", "from_stage", "to_stage"):
        op.execute(
            f"UPDATE project_stage_records SET {column} = 'signing' "
            f"WHERE {column} = 'final_approval'"
        )
    op.execute("UPDATE project_tasks SET stage = 'signing' WHERE stage = 'final_approval'")
    op.execute("UPDATE project_artifacts SET stage = 'signing' WHERE stage = 'final_approval'")
    op.execute(
        "UPDATE project_artifacts SET artifact_type = 'our_procurement_contract' "
        "WHERE artifact_type = 'standard_contract_dispatch'"
    )
    op.execute(
        "UPDATE project_artifacts SET artifact_type = 'counterparty_redline_contract' "
        "WHERE artifact_type = 'vendor_redline_contract'"
    )
    op.execute(
        "UPDATE vendor_candidates SET manual_decision = 'returned_by_legal' "
        "WHERE manual_decision = 'returned_by_final_approval'"
    )


def downgrade() -> None:
    # The old states were ambiguous aliases. Reconstructing them on downgrade
    # would corrupt the meaning of projects legitimately in signing.
    pass
