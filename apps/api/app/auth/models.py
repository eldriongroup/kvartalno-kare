"""Durable authentication and invitation records."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def identifier() -> str:
    return str(uuid4())


class Account(Base):
    __tablename__ = "auth_accounts"
    __table_args__ = (
        CheckConstraint("wallet_balance >= 0", name="ck_auth_accounts_nonnegative_wallet"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="player")
    avatar: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    wallet_balance: Mapped[int] = mapped_column(BigInteger, default=0)


class WalletLedger(Base):
    __tablename__ = "wallet_ledger"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_wallet_ledger_positive_amount"),
        CheckConstraint("balance_after >= 0", name="ck_wallet_ledger_nonnegative_balance"),
        UniqueConstraint("actor_id", "operation_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    actor_id: Mapped[str] = mapped_column(ForeignKey("auth_accounts.id"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("auth_accounts.id"), index=True)
    operation_id: Mapped[str] = mapped_column(String(36))
    fingerprint: Mapped[str] = mapped_column(Text)
    operation_type: Mapped[str] = mapped_column(String(32))
    amount: Mapped[int] = mapped_column(BigInteger)
    balance_after: Mapped[int] = mapped_column(BigInteger)
    table_id: Mapped[str | None] = mapped_column(String(64))
    linked_movement_id: Mapped[str | None] = mapped_column(String(36))
    reason: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FundedTableSeat(Base):
    __tablename__ = "funded_table_seats"
    __table_args__ = (
        CheckConstraint("stack >= 0", name="ck_funded_table_seats_nonnegative_stack"),
        UniqueConstraint("table_id", "account_id"),
        UniqueConstraint("table_id", "seat"),
        UniqueConstraint("table_id", "player_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    table_id: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("auth_accounts.id"), index=True)
    player_id: Mapped[str] = mapped_column(String(64))
    seat: Mapped[int] = mapped_column(Integer)
    stack: Mapped[int] = mapped_column(BigInteger)
    ready: Mapped[bool] = mapped_column(default=True)
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PokerTableSession(Base):
    __tablename__ = "poker_table_sessions"
    table_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_sequence: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(16), default="closed")
    small_blind: Mapped[int] = mapped_column(BigInteger, default=10)
    big_blind: Mapped[int] = mapped_column(BigInteger, default=20)
    minimum_buy_in: Mapped[int] = mapped_column(BigInteger, default=20)
    maximum_buy_in: Mapped[int] = mapped_column(BigInteger, default=100)
    capacity: Mapped[int] = mapped_column(Integer, default=8)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WalletOperation(Base):
    __tablename__ = "wallet_operations"
    __table_args__ = (UniqueConstraint("actor_id", "operation_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    actor_id: Mapped[str] = mapped_column(ForeignKey("auth_accounts.id"), index=True)
    operation_id: Mapped[str] = mapped_column(String(36))
    fingerprint: Mapped[str] = mapped_column(Text)
    wallet_balance: Mapped[int] = mapped_column(BigInteger)
    stack: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Invitation(Base):
    __tablename__ = "auth_invitations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(16))
    account_id: Mapped[str | None] = mapped_column(ForeignKey("auth_accounts.id"))
    created_by_id: Mapped[str] = mapped_column(ForeignKey("auth_accounts.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AccessSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("auth_accounts.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TableMembership(Base):
    __tablename__ = "auth_table_memberships"
    __table_args__ = (
        UniqueConstraint("table_id", "account_id"),
        UniqueConstraint("table_id", "player_id"),
        UniqueConstraint("table_id", "seat"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    table_id: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("auth_accounts.id"), index=True)
    player_id: Mapped[str] = mapped_column(String(64))
    seat: Mapped[int] = mapped_column(Integer)
