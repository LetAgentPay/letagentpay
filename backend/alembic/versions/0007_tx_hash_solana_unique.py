"""Widen purchase_requests.tx_hash for Solana and make it unique.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-23

Solana signatures are 87-88 chars; the column was VARCHAR(66) (EVM only), so
reporting one failed with a 500. The partial unique index replaces the
application-level duplicate check, which a race could slip past.

Backward-compatible: widening VARCHAR is metadata-only in PostgreSQL, and the
previous code already rejects duplicate tx_hash itself. Fails if duplicate
tx_hash values already exist — resolve them by hand first.

Downgrade drops the index but keeps VARCHAR(88): shrinking would fail on (or
cut) stored Solana signatures, and the previous code works with the wider
column.
"""

import sqlalchemy as sa

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "purchase_requests",
        "tx_hash",
        existing_type=sa.String(66),
        type_=sa.String(88),
        existing_nullable=True,
    )
    op.create_index(
        "ix_requests_tx_hash",
        "purchase_requests",
        ["tx_hash"],
        unique=True,
        postgresql_where=sa.text("tx_hash IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_requests_tx_hash", table_name="purchase_requests")
