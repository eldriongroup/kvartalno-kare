"""Local-only multiplayer runtime owned by the FastAPI lifespan."""

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import create_engine, select, text

from app.auth import Identity
from app.auth.models import FundedTableSeat
from app.auth.service import normalize_database_url
from app.poker import HandId, PlayerId, SeatedPlayer, TableState, standard_deck
from app.table_actor import (
    ActionDeadline,
    BetweenHandsCommand,
    CallerContext,
    CommittedEvent,
    FundingCommand,
    FundingKind,
    InMemoryTableCommandStore,
    LobbyCommand,
    LobbyKind,
    PostgreSQLTableCommandStore,
    SeatSyncCommand,
    StartHandCommand,
    TableActor,
    TableActorRegistry,
    TimeoutCommand,
)
from app.table_actor.actor import DeckSource, HandIdSource

from .hub import ConnectionHub
from .tickets import LocalTicketResolver, TicketGrant


@dataclass(frozen=True, slots=True)
class MultiplayerSettings:
    enabled: bool = False
    environment: str = "development"
    demo_table_id: str = "demo"
    allowed_origins: tuple[str, ...] = ("http://127.0.0.1:4200", "http://localhost:4200")
    max_message_bytes: int = 16_384
    commands_per_second: int = 20
    outbound_queue_size: int = 32
    ticket_file: str | None = None
    database_url: str | None = None
    local_funding_database_url: str | None = None
    between_hand_delay_seconds: float = 5
    empty_table_grace_seconds: float = 60
    disconnect_grace_seconds: float = 120
    action_timeout_seconds: float = 30

    def validate(self) -> None:
        if self.enabled and self.environment == "production" and self.database_url is None:
            raise RuntimeError("production multiplayer requires durable PostgreSQL")
        if self.environment == "production" and (
            not self.enabled
            or not self.allowed_origins
            or any(not origin.startswith("https://") for origin in self.allowed_origins)
        ):
            raise RuntimeError("production multiplayer requires exact HTTPS origins")
        if self.action_timeout_seconds <= 0 or self.disconnect_grace_seconds <= 0:
            raise RuntimeError("recovery timeouts must be positive")


class LocalMultiplayerRuntime:
    def __init__(
        self,
        settings: MultiplayerSettings,
        *,
        deck_source: DeckSource | None = None,
        hand_id_source: HandIdSource | None = None,
    ) -> None:
        settings.validate()
        self.settings = settings
        self.tickets = LocalTicketResolver()
        self.store = (
            PostgreSQLTableCommandStore(settings.database_url)
            if settings.database_url is not None
            else InMemoryTableCommandStore()
        )
        self.registry = TableActorRegistry(self.store)
        self.hub = ConnectionHub(outbound_size=settings.outbound_queue_size)
        self.actor: TableActor | None = None
        self._deck_source = deck_source
        self._hand_id_source = hand_id_source
        self._lifecycle_task: asyncio.Task[None] | None = None
        self._deadline_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if not self.settings.enabled:
            return
        seats: tuple[SeatedPlayer, ...]
        funding_url = self.settings.database_url or self.settings.local_funding_database_url
        if funding_url is None:
            seats = (
                SeatedPlayer(PlayerId("player-a"), 1, 100),
                SeatedPlayer(PlayerId("player-b"), 5, 100),
            )
        else:
            engine = create_engine(normalize_database_url(funding_url))
            try:
                with engine.connect() as db:
                    funded = db.execute(
                        select(
                            FundedTableSeat.player_id,
                            FundedTableSeat.seat,
                            FundedTableSeat.stack,
                        ).where(FundedTableSeat.table_id == self.settings.demo_table_id)
                    ).all()
                    seats = tuple(
                        SeatedPlayer(PlayerId(player_id), seat, stack)
                        for player_id, seat, stack in funded
                    )
            finally:
                engine.dispose()
        state = TableState(seats)

        async def notifier(_event: CommittedEvent) -> None:
            actor = self.actor
            if actor is not None:
                if (
                    self.settings.database_url is None
                    and self.settings.local_funding_database_url is not None
                ):
                    snapshot = await actor.snapshot()
                    await asyncio.to_thread(self._persist_local_stacks, snapshot.projection.seats)
                await self.hub.broadcast_latest(self.settings.demo_table_id, actor)
                self._schedule_lifecycle()
                await self._schedule_deadline()
                await self._process_expired_disconnects()

        sources: dict[str, object] = {"notifier": notifier}
        sources["action_timeout_seconds"] = self.settings.action_timeout_seconds
        if self._deck_source is not None:
            sources["deck_source"] = self._deck_source
        if self._hand_id_source is not None:
            sources["hand_id_source"] = self._hand_id_source
        self.actor = await self.registry.create(self.settings.demo_table_id, state, **sources)
        if self.settings.database_url is not None:
            adopted = await self.actor.snapshot()
            if adopted.projection.seats != seats:
                raise RuntimeError("durable funded seats conflict with authoritative table state")
            self._schedule_lifecycle()
            await self._schedule_deadline()
            await self._process_expired_disconnects()
        if self.settings.ticket_file is not None:
            tickets = {
                "player-a": await self.issue_admin_ticket(ttl_seconds=300),
                "player-b": await self.issue_demo_ticket(PlayerId("player-b"), ttl_seconds=300),
            }
            Path(self.settings.ticket_file).write_text(json.dumps(tickets), encoding="utf-8")

    async def close(self) -> None:
        if self._lifecycle_task is not None:
            self._lifecycle_task.cancel()
            await asyncio.gather(self._lifecycle_task, return_exceptions=True)
        if self._deadline_task is not None:
            self._deadline_task.cancel()
            await asyncio.gather(self._deadline_task, return_exceptions=True)
        await self.hub.close()
        await self.registry.close()
        close = getattr(self.store, "close", None)
        if close is not None:
            close()
        self.actor = None
        if self.settings.ticket_file is not None:
            Path(self.settings.ticket_file).unlink(missing_ok=True)

    async def _schedule_deadline(self) -> None:
        if self._deadline_task is not None and self._deadline_task is not asyncio.current_task():
            self._deadline_task.cancel()
        actor = self.actor
        if actor is None:
            return
        snapshot = await actor.snapshot()
        if snapshot.deadline is not None:
            self._deadline_task = asyncio.create_task(
                self._expire_deadline(snapshot.revision, snapshot.deadline)
            )

    async def _expire_deadline(self, revision: int, deadline: ActionDeadline) -> None:
        delay = max(0.0, (deadline.expires_at - datetime.now(UTC)).total_seconds())
        await asyncio.sleep(delay)
        actor = self.actor
        if actor is None:
            return
        await actor.submit(
            TimeoutCommand(
                self.settings.demo_table_id,
                deadline.token,
                CallerContext("system:deadline", is_admin=True),
                revision,
                deadline,
            )
        )

    async def player_connected(self, actor_id: str) -> None:
        if self.settings.database_url is None:
            return
        await asyncio.to_thread(self._set_disconnected, actor_id, None)

    async def player_disconnected(self, actor_id: str) -> None:
        if self.settings.database_url is None or self.hub.has_actor(
            self.settings.demo_table_id, actor_id
        ):
            return
        now = datetime.now(UTC)
        await asyncio.to_thread(self._set_disconnected, actor_id, now)
        asyncio.create_task(self._disconnect_grace(actor_id, now))

    def _set_disconnected(self, actor_id: str, value: datetime | None) -> None:
        assert self.settings.database_url is not None
        engine = create_engine(normalize_database_url(self.settings.database_url))
        try:
            with engine.begin() as db:
                db.execute(
                    text(
                        "UPDATE funded_table_seats SET disconnected_at=:value "
                        "WHERE table_id=:table AND account_id=:account"
                    ),
                    {"value": value, "table": self.settings.demo_table_id, "account": actor_id},
                )
        finally:
            engine.dispose()

    async def _disconnect_grace(self, actor_id: str, disconnected_at: datetime) -> None:
        await asyncio.sleep(self.settings.disconnect_grace_seconds)
        await self._process_expired_disconnects(actor_id, disconnected_at)

    async def _process_expired_disconnects(
        self, actor_id: str | None = None, disconnected_at: datetime | None = None
    ) -> None:
        if self.settings.database_url is None or self.actor is None:
            return
        snapshot = await self.actor.snapshot()
        if snapshot.projection.active_hand is not None:
            return
        cutoff = datetime.now(UTC).timestamp() - self.settings.disconnect_grace_seconds
        engine = create_engine(normalize_database_url(self.settings.database_url))
        try:
            with engine.connect() as db:
                rows = (
                    db.execute(
                        text(
                            "SELECT account_id,disconnected_at FROM funded_table_seats "
                            "WHERE table_id=:table AND ready AND disconnected_at IS NOT NULL"
                        ),
                        {"table": self.settings.demo_table_id},
                    )
                    .mappings()
                    .all()
                )
        finally:
            engine.dispose()
        for row in rows:
            value = row["disconnected_at"]
            if value.timestamp() > cutoff or (
                actor_id is not None and row["account_id"] != actor_id
            ):
                continue
            if disconnected_at is not None and value != disconnected_at:
                continue
            snapshot = await self.actor.snapshot()
            await self.actor.submit(
                LobbyCommand(
                    self.settings.demo_table_id,
                    uuid5(NAMESPACE_URL, f"disconnect:{row['account_id']}:{value.isoformat()}"),
                    CallerContext(row["account_id"]),
                    snapshot.revision,
                    LobbyKind.SIT_OUT,
                    account_id=row["account_id"],
                )
            )

    def _schedule_lifecycle(self) -> None:
        if self.settings.database_url is None:
            return
        if self._lifecycle_task is not None:
            self._lifecycle_task.cancel()
        self._lifecycle_task = asyncio.create_task(self._advance_lifecycle())

    async def _advance_lifecycle(self) -> None:
        await asyncio.sleep(self.settings.between_hand_delay_seconds)
        actor = self.actor
        if actor is None or self.settings.database_url is None:
            return
        engine = create_engine(normalize_database_url(self.settings.database_url))
        try:
            with engine.connect() as db:
                session = (
                    db.execute(
                        text("SELECT * FROM poker_table_sessions WHERE table_id=:table"),
                        {"table": self.settings.demo_table_id},
                    )
                    .mappings()
                    .one_or_none()
                )
                rows = (
                    db.execute(
                        text(
                            "SELECT account_id,player_id,seat,stack,ready FROM funded_table_seats "
                            "WHERE table_id=:table ORDER BY seat"
                        ),
                        {"table": self.settings.demo_table_id},
                    )
                    .mappings()
                    .all()
                )
        finally:
            engine.dispose()
        if session is None:
            return
        snapshot = await actor.snapshot()
        sequence = int(session["session_sequence"])
        if session["status"] == "open" and not rows:
            remaining = (
                self.settings.empty_table_grace_seconds - self.settings.between_hand_delay_seconds
            )
            if remaining > 0:
                await asyncio.sleep(remaining)
            engine = create_engine(normalize_database_url(self.settings.database_url))
            try:
                with engine.connect() as db:
                    current = (
                        db.execute(
                            text(
                                "SELECT status,session_sequence FROM poker_table_sessions "
                                "WHERE table_id=:table"
                            ),
                            {"table": self.settings.demo_table_id},
                        )
                        .mappings()
                        .one_or_none()
                    )
                    occupied = db.execute(
                        text("SELECT count(*) FROM funded_table_seats WHERE table_id=:table"),
                        {"table": self.settings.demo_table_id},
                    ).scalar_one()
            finally:
                engine.dispose()
            if (
                current is not None
                and current["status"] == "open"
                and int(current["session_sequence"]) == sequence
                and occupied == 0
            ):
                snapshot = await actor.snapshot()
                await actor.submit(
                    LobbyCommand(
                        self.settings.demo_table_id,
                        uuid5(NAMESPACE_URL, f"empty-close:{sequence}"),
                        CallerContext("system:lobby", is_admin=True),
                        snapshot.revision,
                        LobbyKind.CLOSE,
                    )
                )
            return
        if session["status"] == "closing" and snapshot.projection.active_hand is None:
            for row in rows:
                snapshot = await actor.snapshot()
                await actor.submit(
                    FundingCommand(
                        self.settings.demo_table_id,
                        uuid5(NAMESPACE_URL, f"close:{sequence}:{row['account_id']}"),
                        CallerContext(row["account_id"], player_id=PlayerId(row["player_id"])),
                        snapshot.revision,
                        FundingKind.CASH_OUT,
                        row["account_id"],
                        PlayerId(row["player_id"]),
                        int(row["seat"]),
                        None,
                        int(session["minimum_buy_in"]),
                        int(session["maximum_buy_in"]),
                    )
                )
            snapshot = await actor.snapshot()
            await actor.submit(
                LobbyCommand(
                    self.settings.demo_table_id,
                    uuid5(NAMESPACE_URL, f"close-final:{sequence}"),
                    CallerContext("system:lobby", is_admin=True),
                    snapshot.revision,
                    LobbyKind.CLOSE,
                )
            )
            return
        eligible = [row for row in rows if row["ready"] and int(row["stack"]) > 0]
        if (
            session["status"] != "open"
            or len(eligible) < 2
            or snapshot.projection.active_hand is not None
            or snapshot.projection.hand_sequence == 0
        ):
            return
        hand_sequence = snapshot.projection.hand_sequence + 1
        if snapshot.projection.completed_hand is not None:
            outcome = await actor.submit(
                BetweenHandsCommand(
                    self.settings.demo_table_id,
                    uuid5(NAMESPACE_URL, f"auto-between:{sequence}:{hand_sequence}"),
                    CallerContext("system:lobby", is_admin=True),
                    snapshot.revision,
                )
            )
            if not outcome.accepted:
                return
            snapshot = await actor.snapshot()
        dealer_seat = snapshot.projection.next_dealer_seat
        if dealer_seat is None:
            dealer_seat = int(eligible[0]["seat"])
        await actor.submit(
            StartHandCommand(
                self.settings.demo_table_id,
                uuid5(NAMESPACE_URL, f"auto-start:{sequence}:{hand_sequence}"),
                CallerContext("system:lobby", is_admin=True),
                snapshot.revision,
                dealer_seat,
                int(session["small_blind"]),
                int(session["big_blind"]),
            )
        )

    async def issue_demo_ticket(
        self, player_id: PlayerId, *, is_admin: bool = False, ttl_seconds: float = 30
    ) -> str:
        if not self.settings.enabled or player_id not in (
            PlayerId("player-a"),
            PlayerId("player-b"),
        ):
            raise ValueError("unknown local demo player")
        return await self.tickets.issue(
            self.settings.demo_table_id,
            CallerContext(f"demo:{player_id}", player_id=player_id, is_admin=is_admin),
            ttl_seconds=ttl_seconds,
        )

    async def issue_admin_ticket(self, *, ttl_seconds: float = 30) -> str:
        return await self.issue_demo_ticket(
            PlayerId("player-a"), is_admin=True, ttl_seconds=ttl_seconds
        )

    async def consume_ticket(self, table_id: str, token: str) -> CallerContext | None:
        grant = await self.consume_ticket_grant(table_id, token)
        return None if grant is None else grant.caller

    async def consume_ticket_grant(self, table_id: str, token: str) -> TicketGrant | None:
        if table_id != self.settings.demo_table_id:
            return None
        grant = await self.tickets.consume_grant(token, table_id)
        if grant is None or grant.caller.player_id not in (
            PlayerId("player-a"),
            PlayerId("player-b"),
        ):
            return None
        return grant

    async def issue_authenticated_ticket(
        self, identity: Identity, player_id: PlayerId, *, ttl_seconds: float = 30
    ) -> str:
        if not self.settings.enabled:
            raise ValueError("gameplay is disabled")
        return await self.tickets.issue(
            self.settings.demo_table_id,
            CallerContext(
                identity.account_id,
                player_id=player_id,
                is_admin=identity.role == "admin",
            ),
            ttl_seconds=ttl_seconds,
            session_id=identity.session_id,
        )

    async def synchronize_funded_seats(self, seats: tuple[SeatedPlayer, ...]) -> None:
        if self.actor is None:
            return
        snapshot = await self.actor.snapshot()
        outcome = await self.actor.submit(
            SeatSyncCommand(
                table_id=self.settings.demo_table_id,
                command_id=uuid4(),
                caller=CallerContext("system:wallet", is_admin=True),
                expected_revision=snapshot.revision,
                seats=seats,
            )
        )
        if not outcome.accepted:
            raise RuntimeError(f"seat synchronization failed: {outcome.code.value}")

    def _persist_local_stacks(self, seats: tuple[SeatedPlayer, ...]) -> None:
        url = self.settings.local_funding_database_url
        if url is None:
            return
        engine = create_engine(normalize_database_url(url))
        try:
            with engine.begin() as db:
                for seat in seats:
                    db.execute(
                        text(
                            "UPDATE funded_table_seats SET stack=:stack "
                            "WHERE table_id=:table_id AND player_id=:player_id"
                        ),
                        {
                            "stack": seat.stack,
                            "table_id": self.settings.demo_table_id,
                            "player_id": seat.player_id,
                        },
                    )
        finally:
            engine.dispose()

    @staticmethod
    def deterministic_for_tests(settings: MultiplayerSettings) -> "LocalMultiplayerRuntime":
        ids = iter((HandId("hand-1"), HandId("hand-2"), HandId("hand-3")))
        return LocalMultiplayerRuntime(
            settings,
            deck_source=standard_deck,
            hand_id_source=lambda: next(ids),
        )
