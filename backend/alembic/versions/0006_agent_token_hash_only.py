"""Stop storing plaintext agent tokens: keep only token_hash.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-23

Backward-compatible with the previous code version:
- token_hash is backfilled for every row (older code inserted agents with
  token_hash NULL and filled it on first auth), so the previous version finds
  every agent by hash and never needs the plaintext.
- `token` becomes nullable and is emptied, not dropped: the previous version
  still maps it, still writes it on insert/regenerate and reads it only to show
  a token it has just generated.
- Rows the previous version writes between this migration and the restart keep
  a plaintext token; the new code hashes and empties it on first auth or
  regenerate. Drop the column once no deployed version maps it.

Downgrade cannot restore the tokens; the column stays nullable.
"""

import hashlib

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, token FROM agents WHERE token_hash IS NULL")
    ).fetchall()
    for agent_id, token in rows:
        conn.execute(
            sa.text("UPDATE agents SET token_hash = :hash WHERE id = :id"),
            {"hash": hashlib.sha256(token.encode()).hexdigest(), "id": agent_id},
        )

    op.alter_column("agents", "token", existing_type=sa.String(64), nullable=True)
    op.execute("UPDATE agents SET token = NULL")


def downgrade() -> None:
    # Plaintext tokens are gone; NOT NULL can't come back without inventing
    # values. The previous code always writes the column, so nullable is safe.
    pass
