"""Add purchase_requests.refunded_amount.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-23

confirm no longer lowers spent on the agent's word: a failed purchase or a
lower actual amount stays counted until the owner refunds it, and
refunded_amount records that refund (once). Reconciliation counts failed
requests minus refunded_amount.

Backfill: requests the previous code already refunded automatically (every
failed one, and non-x402 completed ones with a lower actual_amount) get
refunded_amount, so they are not counted again or refunded twice.

Backward-compatible: a nullable column the previous code ignores.
"""

import sqlalchemy as sa

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "purchase_requests",
        sa.Column("refunded_amount", sa.Numeric(12, 2), nullable=True),
    )
    op.execute(
        "UPDATE purchase_requests SET refunded_amount = amount WHERE status = 'failed'"
    )
    op.execute(
        "UPDATE purchase_requests SET refunded_amount = amount - actual_amount "
        "WHERE status = 'completed' AND actual_amount < amount "
        "AND (settlement_method IS NULL OR settlement_method <> 'x402')"
    )


def downgrade() -> None:
    op.drop_column("purchase_requests", "refunded_amount")
