"""Add durable lobby and table-session lifecycle state."""

from collections.abc import Sequence
import sqlalchemy as sa
from alembic import op

revision = "0004_lobby_administration"
down_revision = "0003_wallet_fingerprints"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("funded_table_seats", sa.Column("ready", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table(
        "poker_table_sessions",
        sa.Column("table_id", sa.String(64), primary_key=True),
        sa.Column("session_sequence", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="closed"),
        sa.Column("small_blind", sa.BigInteger(), nullable=False, server_default="10"),
        sa.Column("big_blind", sa.BigInteger(), nullable=False, server_default="20"),
        sa.Column("minimum_buy_in", sa.BigInteger(), nullable=False, server_default="20"),
        sa.Column("maximum_buy_in", sa.BigInteger(), nullable=False, server_default="100"),
        sa.Column("capacity", sa.Integer(), nullable=False, server_default="8"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('closed','open','closing')", name="ck_table_session_status"),
        sa.CheckConstraint("small_blind > 0 AND big_blind > small_blind", name="ck_table_session_blinds"),
        sa.CheckConstraint("minimum_buy_in > 0 AND maximum_buy_in >= minimum_buy_in", name="ck_table_session_buyins"),
        sa.CheckConstraint("capacity BETWEEN 2 AND 8", name="ck_table_session_capacity"),
    )
    op.execute("REVOKE ALL ON poker_table_sessions FROM anon, authenticated")


def downgrade() -> None:
    op.drop_table("poker_table_sessions")
    op.drop_column("funded_table_seats", "ready")
