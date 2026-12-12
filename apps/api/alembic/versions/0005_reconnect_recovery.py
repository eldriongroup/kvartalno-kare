"""Persist authoritative action deadlines and disconnect grace state."""

from collections.abc import Sequence
import sqlalchemy as sa
from alembic import op

revision = "0005_reconnect_recovery"
down_revision = "0004_lobby_administration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("poker_tables", sa.Column("deadline_token", sa.String(36)))
    op.add_column("poker_tables", sa.Column("deadline_at", sa.DateTime(timezone=True)))
    op.add_column("poker_tables", sa.Column("deadline_hand_id", sa.String(128)))
    op.add_column("poker_tables", sa.Column("deadline_hand_sequence", sa.BigInteger()))
    op.add_column("poker_tables", sa.Column("deadline_player_id", sa.String(64)))
    op.add_column("funded_table_seats", sa.Column("disconnected_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("funded_table_seats", "disconnected_at")
    op.drop_column("poker_tables", "deadline_player_id")
    op.drop_column("poker_tables", "deadline_hand_sequence")
    op.drop_column("poker_tables", "deadline_hand_id")
    op.drop_column("poker_tables", "deadline_at")
    op.drop_column("poker_tables", "deadline_token")
