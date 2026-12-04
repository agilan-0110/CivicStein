"""Persist the read-only sandbox session marker."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("auth_sessions", sa.Column("is_sandbox", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    # Sandbox tokens use separate signing and hashing domains. Revoke the rows as well.
    op.execute(
        "UPDATE auth_sessions SET revoked_at = CURRENT_TIMESTAMP, revoked_reason = 'sandbox_downgrade' "
        "WHERE is_sandbox AND revoked_at IS NULL"
    )
    op.drop_column("auth_sessions", "is_sandbox")
