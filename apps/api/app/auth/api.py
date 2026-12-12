"""HTTP boundary for invitation-only authentication."""

# FastAPI dependencies intentionally use Depends in defaults.
# ruff: noqa: B008
import asyncio
from collections import OrderedDict, deque
from dataclasses import dataclass
from time import monotonic
from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from app.poker import PlayerId
from app.table_actor import (
    CallerContext,
    FundingCommand,
    FundingKind,
    InMemoryTableCommandStore,
    OutcomeCode,
)

from .service import AuthError, AuthService, Identity


@dataclass(frozen=True, slots=True)
class AuthSettings:
    database_url: str
    allowed_origins: tuple[str, ...]
    session_ttl_seconds: int = 3600
    invitation_ttl_seconds: int = 86400
    attempts_per_minute: int = 10
    minimum_buy_in: int = 20
    maximum_buy_in: int = 100


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginBody(StrictBody):
    username: str
    password: str


class RedeemBody(LoginBody):
    token: str
    avatar: str | None = None


class RecoveryBody(StrictBody):
    token: str
    password: str


class InviteBody(StrictBody):
    recovery_username: str | None = None


class TicketBody(StrictBody):
    table_id: str = "demo"


class WalletCreditBody(StrictBody):
    username: str
    amount: int
    reason: str
    operation_id: UUID


class TableFundsBody(StrictBody):
    table_id: str = "demo"
    operation_id: UUID
    amount: int
    seat: int | None = None


class CashOutBody(StrictBody):
    table_id: str = "demo"
    operation_id: UUID


class BoundedRateLimiter:
    def __init__(self, limit: int, maximum_keys: int = 1024) -> None:
        self.limit = limit
        self.maximum_keys = maximum_keys
        self.entries: OrderedDict[str, deque[float]] = OrderedDict()

    def check(self, key: str) -> None:
        now = monotonic()
        values = self.entries.setdefault(key, deque())
        self.entries.move_to_end(key)
        while values and values[0] <= now - 60:
            values.popleft()
        if len(values) >= self.limit:
            raise HTTPException(429, detail="rate_limited")
        values.append(now)
        while len(self.entries) > self.maximum_keys:
            self.entries.popitem(last=False)


def create_auth_router(settings: AuthSettings) -> APIRouter:
    if settings.minimum_buy_in <= 0 or settings.maximum_buy_in < settings.minimum_buy_in:
        raise ValueError("invalid buy-in configuration")
    router = APIRouter(prefix="/auth", tags=["auth"])
    limiter = BoundedRateLimiter(settings.attempts_per_minute)

    def service(request: Request) -> AuthService:
        return cast(AuthService, request.app.state.auth)

    def identity(
        authorization: str | None = Header(default=None),
        auth: AuthService = Depends(service),
    ) -> Identity:
        if authorization is None or not authorization.startswith("Bearer "):
            raise HTTPException(401, detail="invalid_session")
        try:
            return auth.authenticate(authorization[7:])
        except AuthError:
            raise HTTPException(401, detail="invalid_session") from None

    @router.post("/login")
    def login(
        body: LoginBody, request: Request, auth: AuthService = Depends(service)
    ) -> dict[str, object]:
        limiter.check(f"login:{request.client.host if request.client else 'unknown'}")
        try:
            token, current = auth.login(body.username, body.password)
        except AuthError:
            raise HTTPException(401, detail="invalid_credentials") from None
        return {
            "access_token": token,
            "account": {
                "id": current.account_id,
                "username": current.username,
                "role": current.role,
            },
        }

    @router.post("/logout", status_code=204)
    async def logout(
        request: Request,
        current: Identity = Depends(identity),
        auth: AuthService = Depends(service),
    ) -> None:
        auth.logout(current)
        await request.app.state.multiplayer.hub.disconnect_actor(current.account_id)

    @router.get("/me")
    def me(current: Identity = Depends(identity)) -> dict[str, str]:
        return {"id": current.account_id, "username": current.username, "role": current.role}

    @router.get("/wallet")
    def wallet(
        current: Identity = Depends(identity), auth: AuthService = Depends(service)
    ) -> dict[str, int]:
        return {"balance": auth.wallet_balance(current)}

    @router.post("/wallet/credits", status_code=201)
    def wallet_credit(
        body: WalletCreditBody,
        current: Identity = Depends(identity),
        auth: AuthService = Depends(service),
    ) -> dict[str, object]:
        if current.role != "admin":
            raise HTTPException(403, detail="forbidden")
        try:
            result = auth.admin_credit(
                current,
                account_id=auth.account_id(body.username),
                amount=body.amount,
                reason=body.reason,
                operation_id=str(body.operation_id),
            )
        except AuthError as error:
            status = (
                403
                if error.code == "forbidden"
                else 409
                if error.code == "operation_id_reused"
                else 400
            )
            raise HTTPException(status, detail=error.code) from None
        return {
            "operation_id": result.operation_id,
            "account_id": result.account_id,
            "balance": result.balance,
            "replayed": result.replayed,
        }

    async def submit_funding(
        request: Request,
        auth: AuthService,
        current: Identity,
        *,
        table_id: str,
        operation_id: UUID,
        kind: FundingKind,
        amount: int | None,
    ) -> dict[str, object]:
        runtime = request.app.state.multiplayer
        if runtime.actor is None:
            raise HTTPException(503, detail="actor_unavailable")
        membership = None
        try:
            membership = auth.membership(current, table_id)
        except AuthError as error:
            if kind is not FundingKind.BUY_IN:
                raise HTTPException(403, detail=error.code) from None
        snapshot = await runtime.actor.snapshot()
        if isinstance(runtime.store, InMemoryTableCommandStore):
            try:
                if kind is FundingKind.BUY_IN:
                    assert amount is not None
                    result = await asyncio.to_thread(
                        auth.buy_in,
                        current,
                        table_id=table_id,
                        amount=amount,
                        operation_id=str(operation_id),
                        minimum=settings.minimum_buy_in,
                        maximum=settings.maximum_buy_in,
                        between_hands=snapshot.projection.active_hand is None,
                    )
                elif kind is FundingKind.TOP_UP:
                    assert amount is not None
                    result = await asyncio.to_thread(
                        auth.top_up,
                        current,
                        table_id=table_id,
                        amount=amount,
                        operation_id=str(operation_id),
                        maximum=settings.maximum_buy_in,
                        between_hands=snapshot.projection.active_hand is None,
                    )
                else:
                    result = await asyncio.to_thread(
                        auth.cash_out,
                        current,
                        table_id=table_id,
                        operation_id=str(operation_id),
                        between_hands=snapshot.projection.active_hand is None,
                    )
            except AuthError as error:
                raise HTTPException(409, detail=error.code) from None
            if kind is FundingKind.CASH_OUT:
                await runtime.hub.disconnect_actor(current.account_id)
            await runtime.synchronize_funded_seats(auth.funded_seats(table_id))
            return {
                "operation_id": str(operation_id),
                "wallet_balance": result.wallet_balance,
                "stack": result.stack,
                "replayed": result.replayed,
            }
        seat = (
            membership.seat
            if membership is not None
            else getattr(request.state, "claim_seat", None)
        )
        if seat is None:
            raise HTTPException(400, detail="seat_required")
        player_id = PlayerId(membership.player_id if membership is not None else current.account_id)
        outcome = await runtime.actor.submit(
            FundingCommand(
                table_id=table_id,
                command_id=operation_id,
                caller=CallerContext(
                    current.account_id,
                    player_id=player_id,
                    is_admin=current.role == "admin",
                ),
                expected_revision=snapshot.revision,
                kind=kind,
                account_id=current.account_id,
                player_id=player_id,
                seat=seat,
                amount=amount,
                minimum_buy_in=settings.minimum_buy_in,
                maximum_buy_in=settings.maximum_buy_in,
                claim_seat=membership is None,
            )
        )
        if not outcome.accepted:
            status = (
                503
                if outcome.code in (OutcomeCode.STORE_UNAVAILABLE, OutcomeCode.ACTOR_UNAVAILABLE)
                else 409
            )
            raise HTTPException(status, detail=outcome.message or outcome.code.value)
        return {
            "operation_id": str(operation_id),
            "wallet_balance": outcome.wallet_balance,
            "stack": outcome.stack,
            "replayed": outcome.submission_sequence is None,
        }

    @router.post("/table-funds/buy-in", status_code=201)
    async def buy_in(
        body: TableFundsBody,
        request: Request,
        current: Identity = Depends(identity),
        auth: AuthService = Depends(service),
    ) -> dict[str, object]:
        request.state.claim_seat = body.seat
        return await submit_funding(
            request,
            auth,
            current,
            table_id=body.table_id,
            operation_id=body.operation_id,
            kind=FundingKind.BUY_IN,
            amount=body.amount,
        )

    @router.post("/table-funds/top-up")
    async def top_up(
        body: TableFundsBody,
        request: Request,
        current: Identity = Depends(identity),
        auth: AuthService = Depends(service),
    ) -> dict[str, object]:
        return await submit_funding(
            request,
            auth,
            current,
            table_id=body.table_id,
            operation_id=body.operation_id,
            kind=FundingKind.TOP_UP,
            amount=body.amount,
        )

    @router.post("/table-funds/cash-out")
    async def cash_out(
        body: CashOutBody,
        request: Request,
        current: Identity = Depends(identity),
        auth: AuthService = Depends(service),
    ) -> dict[str, object]:
        await request.app.state.multiplayer.hub.disconnect_actor(current.account_id)
        result = await submit_funding(
            request,
            auth,
            current,
            table_id=body.table_id,
            operation_id=body.operation_id,
            kind=FundingKind.CASH_OUT,
            amount=None,
        )
        return result

    @router.post("/redeem", status_code=201)
    def redeem(
        body: RedeemBody, request: Request, auth: AuthService = Depends(service)
    ) -> dict[str, str]:
        limiter.check(f"redeem:{request.client.host if request.client else 'unknown'}")
        try:
            account = auth.redeem_signup(body.token, body.username, body.password, body.avatar)
        except AuthError as error:
            status = 409 if error.code == "username_unavailable" else 400
            raise HTTPException(status, detail=error.code) from None
        return {"id": account.id, "username": account.username}

    @router.post("/recover", status_code=204)
    def recover(body: RecoveryBody, request: Request, auth: AuthService = Depends(service)) -> None:
        limiter.check(f"recover:{request.client.host if request.client else 'unknown'}")
        try:
            auth.redeem_recovery(body.token, body.password)
        except AuthError as error:
            raise HTTPException(400, detail=error.code) from None

    @router.post("/invitations", status_code=201)
    async def invitation(
        body: InviteBody,
        request: Request,
        current: Identity = Depends(identity),
        auth: AuthService = Depends(service),
    ) -> dict[str, str]:
        try:
            token = auth.create_invitation(current, recovery_username=body.recovery_username)
        except AuthError as error:
            raise HTTPException(
                403 if error.code == "forbidden" else 404, detail=error.code
            ) from None
        if body.recovery_username:
            await request.app.state.multiplayer.hub.disconnect_actor(
                auth.account_id(body.recovery_username)
            )
        route = "recover" if body.recovery_username else "redeem"
        return {"url_fragment": f"/{route}#token={token}"}

    @router.post("/gameplay-ticket")
    async def gameplay_ticket(
        body: TicketBody,
        request: Request,
        current: Identity = Depends(identity),
        auth: AuthService = Depends(service),
    ) -> dict[str, str]:
        limiter.check(f"ticket:{current.account_id}")
        try:
            membership = auth.membership(current, body.table_id)
            if not auth.has_funded_seat(current, body.table_id):
                raise AuthError("not_funded")
        except AuthError as error:
            raise HTTPException(403, detail=error.code) from None
        runtime = request.app.state.multiplayer
        ticket = await runtime.issue_authenticated_ticket(current, PlayerId(membership.player_id))
        return {"ticket": ticket, "table_id": body.table_id}

    return router
