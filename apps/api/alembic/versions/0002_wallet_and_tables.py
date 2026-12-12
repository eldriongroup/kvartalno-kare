"""Add virtual wallets, ledger, and durable table actor storage."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0002_wallet_and_tables"
down_revision = "0001_auth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "auth_accounts",
        sa.Column("wallet_balance", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        "ck_auth_accounts_nonnegative_wallet", "auth_accounts", "wallet_balance >= 0"
    )
    op.create_table(
        "wallet_ledger",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("auth_accounts.id"), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("auth_accounts.id"), nullable=False),
        sa.Column("operation_id", sa.String(36), nullable=False),
        sa.Column("fingerprint", sa.String(255), nullable=False),
        sa.Column("operation_type", sa.String(32), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("balance_after", sa.BigInteger(), nullable=False),
        sa.Column("table_id", sa.String(64)),
        sa.Column("linked_movement_id", sa.String(36)),
        sa.Column("reason", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_wallet_ledger_positive_amount"),
        sa.CheckConstraint("balance_after >= 0", name="ck_wallet_ledger_nonnegative_balance"),
        sa.UniqueConstraint("actor_id", "operation_id"),
    )
    op.create_index("ix_wallet_ledger_actor_id", "wallet_ledger", ["actor_id"])
    op.create_index("ix_wallet_ledger_account_id", "wallet_ledger", ["account_id"])
    op.create_table(
        "funded_table_seats",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("table_id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("auth_accounts.id"), nullable=False),
        sa.Column("player_id", sa.String(64), nullable=False),
        sa.Column("seat", sa.Integer(), nullable=False),
        sa.Column("stack", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("stack >= 0", name="ck_funded_table_seats_nonnegative_stack"),
        sa.UniqueConstraint("table_id", "account_id"),
        sa.UniqueConstraint("table_id", "seat"),
        sa.UniqueConstraint("table_id", "player_id"),
    )
    op.create_index("ix_funded_table_seats_table_id", "funded_table_seats", ["table_id"])
    op.create_index("ix_funded_table_seats_account_id", "funded_table_seats", ["account_id"])
    op.create_table(
        "wallet_operations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("auth_accounts.id"), nullable=False),
        sa.Column("operation_id", sa.String(36), nullable=False),
        sa.Column("fingerprint", sa.String(255), nullable=False),
        sa.Column("wallet_balance", sa.BigInteger(), nullable=False),
        sa.Column("stack", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("actor_id", "operation_id"),
    )
    op.create_index("ix_wallet_operations_actor_id", "wallet_operations", ["actor_id"])
    op.create_table(
        "poker_tables",
        sa.Column("table_id", sa.String(64), primary_key=True),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("state", postgresql.JSONB(), nullable=False),
        sa.Column("hand_checkpoint", postgresql.JSONB()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("revision >= 0", name="ck_poker_tables_revision"),
    )
    op.create_table(
        "poker_commands",
        sa.Column("actor_id", sa.String(36), primary_key=True),
        sa.Column("command_id", sa.String(36), primary_key=True),
        sa.Column(
            "table_id", sa.String(64), sa.ForeignKey("poker_tables.table_id"), nullable=False
        ),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("outcome", postgresql.JSONB(), nullable=False),
        sa.Column("event_type", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_poker_commands_table_id", "poker_commands", ["table_id"])
    # Supabase Data API roles must never read authentication, wallet, or recovery state.
    op.execute(
        "REVOKE ALL ON auth_accounts, auth_invitations, auth_sessions, "
        "auth_table_memberships, wallet_ledger, wallet_operations, funded_table_seats, "
        "poker_tables, poker_commands FROM anon, authenticated"
    )


def downgrade() -> None:
    op.drop_table("poker_commands")
    op.drop_table("poker_tables")
    op.drop_table("wallet_operations")
    op.drop_table("funded_table_seats")
    op.drop_table("wallet_ledger")
    op.drop_constraint("ck_auth_accounts_nonnegative_wallet", "auth_accounts", type_="check")
    op.drop_column("auth_accounts", "wallet_balance")
