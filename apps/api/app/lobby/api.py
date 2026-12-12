"""Redacted lobby projection and actor-serialized lifecycle operations."""

# ruff: noqa: B008
from typing import Any, cast
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import create_engine, text

from app.auth import AuthError, AuthService, Identity
from app.auth.service import normalize_database_url
from app.poker import PlayerId
from app.table_actor import (
    BetweenHandsCommand,
    CallerContext,
    FundingCommand,
    FundingKind,
    LobbyCommand,
    LobbyKind,
    OutcomeCode,
    StartHandCommand,
)


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OpenBody(StrictBody):
    operation_id: UUID
    small_blind: int
    big_blind: int
    minimum_buy_in: int
    maximum_buy_in: int
    capacity: int


class OperationBody(StrictBody):
    operation_id: UUID


class RemoveBody(OperationBody):
    username: str


def create_lobby_router(database_url: str, table_id: str = "demo") -> APIRouter:
    router = APIRouter(prefix="/lobby", tags=["lobby"])
    engine = create_engine(normalize_database_url(database_url), pool_pre_ping=True)

    def auth(request: Request) -> AuthService:
        return cast(AuthService, request.app.state.auth)

    def identity(
        authorization: str | None = Header(default=None), service: AuthService = Depends(auth)
    ) -> Identity:
        if authorization is None or not authorization.startswith("Bearer "):
            raise HTTPException(401, detail="invalid_session")
        try:
            return service.authenticate(authorization[7:])
        except AuthError:
            raise HTTPException(401, detail="invalid_session") from None

    def projection(current: Identity) -> dict[str, Any]:
        with engine.connect() as db:
            session = (
                db.execute(
                    text("SELECT * FROM poker_table_sessions WHERE table_id=:table"),
                    {"table": table_id},
                )
                .mappings()
                .one_or_none()
            )
            seats = (
                db.execute(
                    text("""SELECT f.account_id,f.player_id,f.seat,f.stack,f.ready,
                    f.disconnected_at,a.username
                FROM funded_table_seats f JOIN auth_accounts a ON a.id=f.account_id
                WHERE f.table_id=:table ORDER BY f.seat"""),
                    {"table": table_id},
                )
                .mappings()
                .all()
            )
            wallet = db.execute(
                text("SELECT wallet_balance FROM auth_accounts WHERE id=:id"),
                {"id": current.account_id},
            ).scalar_one()
        values = (
            dict(session)
            if session
            else {
                "status": "closed",
                "small_blind": 10,
                "big_blind": 20,
                "minimum_buy_in": 20,
                "maximum_buy_in": 100,
                "capacity": 8,
                "session_sequence": 0,
            }
        )
        public_seats = [
            {
                "seat": int(row["seat"]),
                "username": row["username"],
                "stack": int(row["stack"]),
                "ready": bool(row["ready"]),
                "disconnected": row["disconnected_at"] is not None,
            }
            for row in seats
        ]
        own = next(
            (
                item
                for item, row in zip(public_seats, seats, strict=True)
                if row["account_id"] == current.account_id
            ),
            None,
        )
        return {
            "table_id": table_id,
            "status": values["status"],
            "session_sequence": int(values["session_sequence"]),
            "small_blind": int(values["small_blind"]),
            "big_blind": int(values["big_blind"]),
            "minimum_buy_in": int(values["minimum_buy_in"]),
            "maximum_buy_in": int(values["maximum_buy_in"]),
            "capacity": int(values["capacity"]),
            "seats": public_seats,
            "available_seats": [
                seat
                for seat in range(int(values["capacity"]))
                if all(item["seat"] != seat for item in public_seats)
            ],
            "own_wallet": int(wallet),
            "own_seat": own,
        }

    async def submit(request: Request, command: object) -> object:
        actor = request.app.state.multiplayer.actor
        if actor is None:
            raise HTTPException(503, detail="actor_unavailable")
        outcome = await actor.submit(command)
        if not outcome.accepted:
            status = (
                503
                if outcome.code in (OutcomeCode.ACTOR_UNAVAILABLE, OutcomeCode.STORE_UNAVAILABLE)
                else 409
            )
            raise HTTPException(status, detail=outcome.message or outcome.code.value)
        return outcome

    @router.get("")
    def get_lobby(current: Identity = Depends(identity)) -> dict[str, object]:
        return projection(current)

    @router.get("/admin/accounts")
    def accounts(current: Identity = Depends(identity)) -> list[dict[str, object]]:
        if current.role != "admin":
            raise HTTPException(403, detail="forbidden")
        with engine.connect() as db:
            rows = (
                db.execute(
                    text("SELECT username,role,wallet_balance FROM auth_accounts ORDER BY username")
                )
                .mappings()
                .all()
            )
        return [
            {
                "username": row["username"],
                "role": row["role"],
                "wallet_balance": int(row["wallet_balance"]),
            }
            for row in rows
        ]

    @router.post("/admin/open", status_code=201)
    async def open_table(
        body: OpenBody, request: Request, current: Identity = Depends(identity)
    ) -> dict[str, object]:
        actor = request.app.state.multiplayer.actor
        if actor is None:
            raise HTTPException(503, detail="actor_unavailable")
        snap = await actor.snapshot()
        await submit(
            request,
            LobbyCommand(
                table_id,
                body.operation_id,
                CallerContext(current.account_id, is_admin=current.role == "admin"),
                snap.revision,
                LobbyKind.OPEN,
                small_blind=body.small_blind,
                big_blind=body.big_blind,
                minimum_buy_in=body.minimum_buy_in,
                maximum_buy_in=body.maximum_buy_in,
                capacity=body.capacity,
            ),
        )
        return projection(current)

    @router.post("/sit-out")
    async def sit_out(
        body: OperationBody, request: Request, current: Identity = Depends(identity)
    ) -> dict[str, object]:
        actor = request.app.state.multiplayer.actor
        if actor is None:
            raise HTTPException(503, detail="actor_unavailable")
        snap = await actor.snapshot()
        await submit(
            request,
            LobbyCommand(
                table_id,
                body.operation_id,
                CallerContext(current.account_id),
                snap.revision,
                LobbyKind.SIT_OUT,
                account_id=current.account_id,
            ),
        )
        return projection(current)

    @router.post("/return")
    async def return_to_table(
        body: OperationBody, request: Request, current: Identity = Depends(identity)
    ) -> dict[str, object]:
        actor = request.app.state.multiplayer.actor
        if actor is None:
            raise HTTPException(503, detail="actor_unavailable")
        snap = await actor.snapshot()
        await submit(
            request,
            LobbyCommand(
                table_id,
                body.operation_id,
                CallerContext(current.account_id),
                snap.revision,
                LobbyKind.RETURN,
                account_id=current.account_id,
            ),
        )
        return projection(current)

    @router.post("/admin/start")
    async def start_first(
        body: OperationBody, request: Request, current: Identity = Depends(identity)
    ) -> dict[str, object]:
        if current.role != "admin":
            raise HTTPException(403, detail="forbidden")
        state = projection(current)
        eligible = [seat for seat in state["seats"] if seat["ready"] and seat["stack"] > 0]
        if state["status"] != "open" or len(eligible) < 2:
            raise HTTPException(409, detail="not_enough_ready_players")
        actor = request.app.state.multiplayer.actor
        snap = await actor.snapshot()
        if snap.projection.completed_hand is not None:
            await submit(
                request,
                BetweenHandsCommand(
                    table_id,
                    uuid5(NAMESPACE_URL, f"{body.operation_id}:between"),
                    CallerContext(current.account_id, is_admin=True),
                    snap.revision,
                ),
            )
            snap = await actor.snapshot()
        await submit(
            request,
            StartHandCommand(
                table_id,
                body.operation_id,
                CallerContext(current.account_id, is_admin=True),
                snap.revision,
                int(eligible[0]["seat"]),
                int(state["small_blind"]),
                int(state["big_blind"]),
            ),
        )
        return projection(current)

    @router.post("/admin/close")
    async def close_table(
        body: OperationBody, request: Request, current: Identity = Depends(identity)
    ) -> dict[str, object]:
        if current.role != "admin":
            raise HTTPException(403, detail="forbidden")
        actor = request.app.state.multiplayer.actor
        if actor is None:
            raise HTTPException(503, detail="actor_unavailable")
        snap = await actor.snapshot()
        await submit(
            request,
            LobbyCommand(
                table_id,
                body.operation_id,
                CallerContext(current.account_id, is_admin=True),
                snap.revision,
                LobbyKind.CLOSE,
            ),
        )
        snap = await actor.snapshot()
        if snap.projection.active_hand is None:
            with engine.connect() as db:
                rows = (
                    db.execute(
                        text(
                            "SELECT account_id,player_id,seat FROM funded_table_seats "
                            "WHERE table_id=:table ORDER BY seat"
                        ),
                        {"table": table_id},
                    )
                    .mappings()
                    .all()
                )
            state = projection(current)
            for row in rows:
                snap = await actor.snapshot()
                await submit(
                    request,
                    FundingCommand(
                        table_id,
                        uuid5(
                            NAMESPACE_URL, f"close:{state['session_sequence']}:{row['account_id']}"
                        ),
                        CallerContext(row["account_id"], player_id=PlayerId(row["player_id"])),
                        snap.revision,
                        FundingKind.CASH_OUT,
                        row["account_id"],
                        PlayerId(row["player_id"]),
                        int(row["seat"]),
                        None,
                        int(state["minimum_buy_in"]),
                        int(state["maximum_buy_in"]),
                    ),
                )
            snap = await actor.snapshot()
            await submit(
                request,
                LobbyCommand(
                    table_id,
                    uuid5(NAMESPACE_URL, f"close-final:{state['session_sequence']}"),
                    CallerContext(current.account_id, is_admin=True),
                    snap.revision,
                    LobbyKind.CLOSE,
                ),
            )
        return projection(current)

    @router.post("/admin/remove")
    async def remove_player(
        body: RemoveBody, request: Request, current: Identity = Depends(identity)
    ) -> dict[str, Any]:
        if current.role != "admin":
            raise HTTPException(403, detail="forbidden")
        actor = request.app.state.multiplayer.actor
        if actor is None:
            raise HTTPException(503, detail="actor_unavailable")
        snapshot = await actor.snapshot()
        if snapshot.projection.active_hand is not None:
            raise HTTPException(409, detail="hand_active")
        with engine.connect() as db:
            row = (
                db.execute(
                    text("""SELECT f.account_id,f.player_id,f.seat
                    FROM funded_table_seats f JOIN auth_accounts a ON a.id=f.account_id
                    WHERE f.table_id=:table AND a.username=:username"""),
                    {"table": table_id, "username": body.username.strip().casefold()},
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise HTTPException(404, detail="not_seated")
        state = projection(current)
        await submit(
            request,
            FundingCommand(
                table_id,
                body.operation_id,
                CallerContext(row["account_id"], player_id=PlayerId(row["player_id"])),
                snapshot.revision,
                FundingKind.CASH_OUT,
                row["account_id"],
                PlayerId(row["player_id"]),
                int(row["seat"]),
                None,
                int(state["minimum_buy_in"]),
                int(state["maximum_buy_in"]),
            ),
        )
        return projection(current)

    return router
