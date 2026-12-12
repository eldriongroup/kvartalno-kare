"""Invitation-only authentication application service."""

import hashlib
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

from .models import AccessSession, Account, Invitation, TableMembership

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
