"""Create invitation-only authentication tables."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision = "0001_auth"
down_revision = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auth_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(50), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("avatar", sa.String(32)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("username"),
    )
    op.create_index("ix_auth_accounts_username", "auth_accounts", ["username"], unique=True)
    op.create_table(
        "auth_invitations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("auth_accounts.id")),
        sa.Column(
            "created_by_id", sa.String(36), sa.ForeignKey("auth_accounts.id"), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("token_digest"),
    )
    op.create_index(
        "ix_auth_invitations_token_digest", "auth_invitations", ["token_digest"], unique=True
    )
    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("auth_accounts.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("token_digest"),
    )
    op.create_index("ix_auth_sessions_account_id", "auth_sessions", ["account_id"])
    op.create_index("ix_auth_sessions_token_digest", "auth_sessions", ["token_digest"], unique=True)
    op.create_table(
        "auth_table_memberships",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("table_id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("auth_accounts.id"), nullable=False),
        sa.Column("player_id", sa.String(64), nullable=False),
        sa.Column("seat", sa.Integer(), nullable=False),
        sa.UniqueConstraint("table_id", "account_id"),
        sa.UniqueConstraint("table_id", "player_id"),
        sa.UniqueConstraint("table_id", "seat"),
    )
    op.create_index(
        "ix_auth_table_memberships_account_id", "auth_table_memberships", ["account_id"]
    )
    op.create_index("ix_auth_table_memberships_table_id", "auth_table_memberships", ["table_id"])


def downgrade() -> None:
    op.drop_table("auth_table_memberships")
    op.drop_table("auth_sessions")
    op.drop_table("auth_invitations")
    op.drop_table("auth_accounts")
