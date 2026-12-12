"""Allow canonical wallet-operation fingerprints without truncation."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision = "0003_wallet_fingerprints"
down_revision = "0002_wallet_and_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("wallet_ledger", "fingerprint", type_=sa.Text())
    op.alter_column("wallet_operations", "fingerprint", type_=sa.Text())


def downgrade() -> None:
    op.alter_column("wallet_operations", "fingerprint", type_=sa.String(255))
    op.alter_column("wallet_ledger", "fingerprint", type_=sa.String(255))
