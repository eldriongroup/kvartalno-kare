"""HTTP boundary for invitation-only authentication."""

# FastAPI dependencies intentionally use Depends in defaults.
# ruff: noqa: B008

from collections import OrderedDict, deque
from dataclasses import dataclass
from time import monotonic
from typing import cast

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from app.poker import PlayerId

from .service import AuthError, AuthService, Identity


@dataclass(frozen=True, slots=True)
class AuthSettings:
    database_url: str
    allowed_origins: tuple[str, ...]
    session_ttl_seconds: int = 3600
    invitation_ttl_seconds: int = 86400
    attempts_per_minute: int = 10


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
        except AuthError as error:
            raise HTTPException(403, detail=error.code) from None
        runtime = request.app.state.multiplayer
        ticket = await runtime.issue_authenticated_ticket(current, PlayerId(membership.player_id))
        return {"ticket": ticket, "table_id": body.table_id}

    return router
