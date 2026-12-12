"""Invitation-only authentication application service."""

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select, update
from sqlalchemy.engine import Engine, create_engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.poker import PlayerId, SeatedPlayer

from .models import (
    AccessSession,
    Account,
    FundedTableSeat,
    Invitation,
    TableMembership,
    WalletLedger,
    WalletOperation,
)

AVATARS = frozenset({"clubs", "diamonds", "hearts", "spades"})


class AuthError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Identity:
    account_id: str
    username: str
    role: str
    session_id: str


@dataclass(frozen=True, slots=True)
class WalletResult:
    operation_id: str
    account_id: str
    balance: int
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class TableFundsResult:
    operation_id: str
    wallet_balance: int
    stack: int
    replayed: bool = False


def _now() -> datetime:
    return datetime.now(UTC)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _expired(value: datetime) -> bool:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value <= _now()


def normalize_username(value: str) -> str:
    normalized = value.strip().casefold()
    if not 3 <= len(normalized) <= 50 or not all(c.isalnum() or c in "_-" for c in normalized):
        raise AuthError("invalid_username")
    return normalized


def normalize_database_url(value: str) -> str:
    url = make_url(value)
    if url.drivername in ("postgres", "postgresql"):
        url = url.set(drivername="postgresql+psycopg")
    return url.render_as_string(hide_password=False)


def validate_password(value: str) -> None:
    if not 10 <= len(value) <= 200:
        raise AuthError("invalid_password")


class AuthService:
    def __init__(
        self, database_url: str, *, session_ttl: int = 3600, invite_ttl: int = 86400
    ) -> None:
        self.engine: Engine = create_engine(
            normalize_database_url(database_url), pool_pre_ping=True
        )
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)
        self._hasher = PasswordHasher()
        self.session_ttl = session_ttl
        self.invite_ttl = invite_ttl

    def close(self) -> None:
        self.engine.dispose()

    def bootstrap_admin(self, username: str, password: str) -> Account:
        username = normalize_username(username)
        validate_password(password)
        with self._sessions.begin() as db:
            existing = db.scalar(select(Account).where(Account.username == username))
            if existing:
                if existing.role != "admin":
                    raise AuthError("username_unavailable")
                return existing
            account = Account(
                username=username,
                password_hash=self._hasher.hash(password),
                role="admin",
                created_at=_now(),
            )
            db.add(account)
            return account

    def create_invitation(self, admin: Identity, *, recovery_username: str | None = None) -> str:
        if admin.role != "admin":
            raise AuthError("forbidden")
        raw = secrets.token_urlsafe(32)
        with self._sessions.begin() as db:
            account_id = None
            kind = "signup"
            if recovery_username is not None:
                account = db.scalar(
                    select(Account).where(Account.username == normalize_username(recovery_username))
                )
                if account is None:
                    raise AuthError("account_not_found")
                account_id = account.id
                kind = "recovery"
                self._revoke_account_sessions(db, account.id)
            db.add(
                Invitation(
                    token_digest=_digest(raw),
                    kind=kind,
                    account_id=account_id,
                    created_by_id=admin.account_id,
                    expires_at=_now() + timedelta(seconds=self.invite_ttl),
                    used_at=None,
                )
            )
        return raw

    def redeem_signup(
        self, token: str, username: str, password: str, avatar: str | None
    ) -> Account:
        username = normalize_username(username)
        validate_password(password)
        if avatar is not None and avatar not in AVATARS:
            raise AuthError("invalid_avatar")
        try:
            with self._sessions.begin() as db:
                invite = self._consume_invite(db, token, "signup")
                account = Account(
                    username=username,
                    password_hash=self._hasher.hash(password),
                    role="player",
                    avatar=avatar,
                    created_at=_now(),
                )
                db.add(account)
                db.flush()
                invite.used_at = _now()
                return account
        except IntegrityError as error:
            raise AuthError("username_unavailable") from error

    def redeem_recovery(self, token: str, password: str) -> None:
        validate_password(password)
        with self._sessions.begin() as db:
            invite = self._consume_invite(db, token, "recovery")
            assert invite.account_id is not None
            account = db.get(Account, invite.account_id)
            if account is None:
                raise AuthError("invalid_token")
            account.password_hash = self._hasher.hash(password)
            invite.used_at = _now()
            self._revoke_account_sessions(db, account.id)

    def login(self, username: str, password: str) -> tuple[str, Identity]:
        try:
            normalized = normalize_username(username)
        except AuthError:
            raise AuthError("invalid_credentials") from None
        with self._sessions.begin() as db:
            account = db.scalar(select(Account).where(Account.username == normalized))
            if account is None:
                raise AuthError("invalid_credentials")
            try:
                self._hasher.verify(account.password_hash, password)
            except VerifyMismatchError:
                raise AuthError("invalid_credentials") from None
            raw = secrets.token_urlsafe(32)
            record = AccessSession(
                token_digest=_digest(raw),
                account_id=account.id,
                expires_at=_now() + timedelta(seconds=self.session_ttl),
                revoked_at=None,
                created_at=_now(),
            )
            db.add(record)
            db.flush()
            return raw, Identity(account.id, account.username, account.role, record.id)

    def authenticate(self, token: str) -> Identity:
        with self._sessions() as db:
            record = db.scalar(
                select(AccessSession).where(AccessSession.token_digest == _digest(token))
            )
            if record is None or record.revoked_at is not None or _expired(record.expires_at):
                raise AuthError("invalid_session")
            account = db.get(Account, record.account_id)
            if account is None:
                raise AuthError("invalid_session")
            return Identity(account.id, account.username, account.role, record.id)

    def session_is_valid(self, session_id: str) -> bool:
        try:
            self.identity_for_session(session_id)
            return True
        except AuthError:
            return False

    def identity_for_session(self, session_id: str) -> Identity:
        with self._sessions() as db:
            record = db.get(AccessSession, session_id)
            if record is None or record.revoked_at is not None or _expired(record.expires_at):
                raise AuthError("invalid_session")
            account = db.get(Account, record.account_id)
            if account is None:
                raise AuthError("invalid_session")
            return Identity(account.id, account.username, account.role, record.id)

    def logout(self, identity: Identity) -> None:
        with self._sessions.begin() as db:
            record = db.get(AccessSession, identity.session_id)
            if record is not None:
                record.revoked_at = _now()

    def membership(self, identity: Identity, table_id: str) -> TableMembership:
        with self._sessions() as db:
            membership = db.scalar(
                select(TableMembership).where(
                    TableMembership.account_id == identity.account_id,
                    TableMembership.table_id == table_id,
                )
            )
            if membership is None:
                raise AuthError("not_seated")
            db.expunge(membership)
            return membership

    def seat_account(self, username: str, table_id: str, player_id: str, seat: int) -> None:
        with self._sessions.begin() as db:
            account = db.scalar(
                select(Account).where(Account.username == normalize_username(username))
            )
            if account is None:
                raise AuthError("account_not_found")
            db.add(
                TableMembership(
                    table_id=table_id, account_id=account.id, player_id=player_id, seat=seat
                )
            )

    def account_id(self, username: str) -> str:
        with self._sessions() as db:
            account = db.scalar(
                select(Account).where(Account.username == normalize_username(username))
            )
            if account is None:
                raise AuthError("account_not_found")
            return account.id

    def wallet_balance(self, identity: Identity) -> int:
        with self._sessions() as db:
            account = db.get(Account, identity.account_id)
            if account is None:
                raise AuthError("account_not_found")
            return account.wallet_balance

    def funded_seats(self, table_id: str) -> tuple[SeatedPlayer, ...]:
        with self._sessions() as db:
            rows = db.scalars(
                select(FundedTableSeat)
                .where(FundedTableSeat.table_id == table_id)
                .order_by(FundedTableSeat.seat)
            ).all()
            return tuple(SeatedPlayer(PlayerId(row.player_id), row.seat, row.stack) for row in rows)

    def has_funded_seat(self, identity: Identity, table_id: str) -> bool:
        with self._sessions() as db:
            return (
                db.scalar(
                    select(FundedTableSeat.id).where(
                        FundedTableSeat.table_id == table_id,
                        FundedTableSeat.account_id == identity.account_id,
                    )
                )
                is not None
            )

    def admin_credit(
        self,
        admin: Identity,
        *,
        account_id: str,
        amount: int,
        reason: str,
        operation_id: str,
    ) -> WalletResult:
        if admin.role != "admin":
            raise AuthError("forbidden")
        if type(amount) is not int or amount <= 0 or amount > 2**63 - 1:
            raise AuthError("invalid_amount")
        reason = reason.strip()
        if not reason or len(reason) > 500:
            raise AuthError("invalid_reason")
        fingerprint = json.dumps(
            {"type": "admin_credit", "account_id": account_id, "amount": amount, "reason": reason},
            sort_keys=True,
            separators=(",", ":"),
        )
        with self._sessions.begin() as db:
            db.scalar(select(Account).where(Account.id == admin.account_id).with_for_update())
            existing = db.scalar(
                select(WalletLedger).where(
                    WalletLedger.actor_id == admin.account_id,
                    WalletLedger.operation_id == operation_id,
                )
            )
            if existing is not None:
                if existing.fingerprint != fingerprint:
                    raise AuthError("operation_id_reused")
                return WalletResult(operation_id, existing.account_id, existing.balance_after, True)
            account = db.scalar(select(Account).where(Account.id == account_id).with_for_update())
            if account is None:
                raise AuthError("account_not_found")
            if account.wallet_balance > 2**63 - 1 - amount:
                raise AuthError("balance_overflow")
            account.wallet_balance += amount
            db.add(
                WalletLedger(
                    actor_id=admin.account_id,
                    account_id=account.id,
                    operation_id=operation_id,
                    fingerprint=fingerprint,
                    operation_type="admin_credit",
                    amount=amount,
                    balance_after=account.wallet_balance,
                    table_id=None,
                    linked_movement_id=None,
                    reason=reason,
                    created_at=_now(),
                )
            )
            return WalletResult(operation_id, account.id, account.wallet_balance)

    def buy_in(
        self,
        identity: Identity,
        *,
        table_id: str,
        amount: int,
        operation_id: str,
        minimum: int,
        maximum: int,
        between_hands: bool,
    ) -> TableFundsResult:
        if not between_hands:
            raise AuthError("hand_in_progress")
        if type(amount) is not int or not minimum <= amount <= maximum:
            raise AuthError("invalid_buy_in")
        fingerprint = self._funds_fingerprint("buy_in", table_id, amount)
        with self._sessions.begin() as db:
            account = db.scalar(
                select(Account).where(Account.id == identity.account_id).with_for_update()
            )
            if account is None:
                raise AuthError("account_not_found")
            replay = self._funds_replay(db, identity, operation_id, fingerprint)
            if replay is not None:
                return replay
            membership = db.scalar(
                select(TableMembership).where(
                    TableMembership.table_id == table_id,
                    TableMembership.account_id == identity.account_id,
                )
            )
            if membership is None:
                raise AuthError("not_seated")
            if (
                db.scalar(
                    select(FundedTableSeat).where(
                        FundedTableSeat.table_id == table_id,
                        FundedTableSeat.account_id == identity.account_id,
                    )
                )
                is not None
            ):
                raise AuthError("already_bought_in")
            if account.wallet_balance < amount:
                raise AuthError("insufficient_funds")
            account.wallet_balance -= amount
            seat = FundedTableSeat(
                table_id=table_id,
                account_id=identity.account_id,
                player_id=membership.player_id,
                seat=membership.seat,
                stack=amount,
            )
            db.add(seat)
            self._record_funds(
                db,
                identity,
                operation_id,
                fingerprint,
                "buy_in",
                amount,
                account.wallet_balance,
                table_id,
            )
            return TableFundsResult(operation_id, account.wallet_balance, amount)

    def top_up(
        self,
        identity: Identity,
        *,
        table_id: str,
        amount: int,
        operation_id: str,
        maximum: int,
        between_hands: bool,
    ) -> TableFundsResult:
        if not between_hands:
            raise AuthError("hand_in_progress")
        if type(amount) is not int or amount <= 0:
            raise AuthError("invalid_amount")
        fingerprint = self._funds_fingerprint("top_up", table_id, amount)
        with self._sessions.begin() as db:
            account = db.scalar(
                select(Account).where(Account.id == identity.account_id).with_for_update()
            )
            if account is None:
                raise AuthError("account_not_found")
            replay = self._funds_replay(db, identity, operation_id, fingerprint)
            if replay is not None:
                return replay
            seat = db.scalar(
                select(FundedTableSeat)
                .where(
                    FundedTableSeat.table_id == table_id,
                    FundedTableSeat.account_id == identity.account_id,
                )
                .with_for_update()
            )
            if seat is None:
                raise AuthError("not_seated")
            if seat.stack + amount > maximum:
                raise AuthError("stack_limit")
            if account.wallet_balance < amount:
                raise AuthError("insufficient_funds")
            account.wallet_balance -= amount
            seat.stack += amount
            self._record_funds(
                db,
                identity,
                operation_id,
                fingerprint,
                "top_up",
                amount,
                account.wallet_balance,
                table_id,
            )
            return TableFundsResult(operation_id, account.wallet_balance, seat.stack)

    def cash_out(
        self,
        identity: Identity,
        *,
        table_id: str,
        operation_id: str,
        between_hands: bool,
    ) -> TableFundsResult:
        if not between_hands:
            raise AuthError("hand_in_progress")
        fingerprint = self._funds_fingerprint("cash_out", table_id, None)
        with self._sessions.begin() as db:
            account = db.scalar(
                select(Account).where(Account.id == identity.account_id).with_for_update()
            )
            if account is None:
                raise AuthError("account_not_found")
            replay = self._funds_replay(db, identity, operation_id, fingerprint)
            if replay is not None:
                return replay
            seat = db.scalar(
                select(FundedTableSeat)
                .where(
                    FundedTableSeat.table_id == table_id,
                    FundedTableSeat.account_id == identity.account_id,
                )
                .with_for_update()
            )
            if seat is None:
                raise AuthError("not_seated")
            amount = seat.stack
            if account.wallet_balance > 2**63 - 1 - amount:
                raise AuthError("balance_overflow")
            account.wallet_balance += amount
            db.delete(seat)
            membership = db.scalar(
                select(TableMembership).where(
                    TableMembership.table_id == table_id,
                    TableMembership.account_id == identity.account_id,
                )
            )
            if membership is not None:
                db.delete(membership)
            self._record_funds(
                db,
                identity,
                operation_id,
                fingerprint,
                "cash_out",
                amount,
                account.wallet_balance,
                table_id,
                stack=0,
            )
            return TableFundsResult(operation_id, account.wallet_balance, 0)

    @staticmethod
    def _funds_fingerprint(kind: str, table_id: str, amount: int | None) -> str:
        return json.dumps(
            {"type": kind, "table_id": table_id, "amount": amount},
            sort_keys=True,
            separators=(",", ":"),
        )

    @staticmethod
    def _funds_replay(
        db: Session, identity: Identity, operation_id: str, fingerprint: str
    ) -> TableFundsResult | None:
        existing = db.scalar(
            select(WalletOperation).where(
                WalletOperation.actor_id == identity.account_id,
                WalletOperation.operation_id == operation_id,
            )
        )
        if existing is None:
            return None
        if existing.fingerprint != fingerprint:
            raise AuthError("operation_id_reused")
        return TableFundsResult(operation_id, existing.wallet_balance, existing.stack, True)

    @staticmethod
    def _record_funds(
        db: Session,
        identity: Identity,
        operation_id: str,
        fingerprint: str,
        kind: str,
        amount: int,
        balance: int,
        table_id: str,
        *,
        stack: int | None = None,
    ) -> None:
        if stack is None:
            seat = db.scalar(
                select(FundedTableSeat).where(
                    FundedTableSeat.table_id == table_id,
                    FundedTableSeat.account_id == identity.account_id,
                )
            )
            stack = 0 if seat is None else seat.stack
        db.add(
            WalletOperation(
                actor_id=identity.account_id,
                operation_id=operation_id,
                fingerprint=fingerprint,
                wallet_balance=balance,
                stack=stack,
                created_at=_now(),
            )
        )
        if amount > 0:
            db.add(
                WalletLedger(
                    actor_id=identity.account_id,
                    account_id=identity.account_id,
                    operation_id=operation_id,
                    fingerprint=fingerprint,
                    operation_type=kind,
                    amount=amount,
                    balance_after=balance,
                    table_id=table_id,
                    linked_movement_id=operation_id,
                    reason=None,
                    created_at=_now(),
                )
            )

    def _consume_invite(self, db: Session, token: str, kind: str) -> Invitation:
        invite = db.scalar(
            select(Invitation).where(Invitation.token_digest == _digest(token)).with_for_update()
        )
        if (
            invite is None
            or invite.kind != kind
            or invite.used_at is not None
            or _expired(invite.expires_at)
        ):
            raise AuthError("invalid_token")
        return invite

    def _revoke_account_sessions(self, db: Session, account_id: str) -> None:
        db.execute(
            update(AccessSession)
            .where(AccessSession.account_id == account_id, AccessSession.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
