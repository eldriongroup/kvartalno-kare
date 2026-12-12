"""Single-owner asyncio table actor with commit-before-adopt semantics."""

import asyncio
import json
import secrets
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TypeAlias
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.poker import (
    ActionKind,
    Card,
    HandId,
    PlayerAction,
    PokerDomainError,
    SeatedPlayer,
    TableState,
    apply_action,
    legal_actions,
    project_table,
    standard_deck,
    start_hand,
    to_between_hands,
)

from .model import (
    ActionDeadline,
    BetweenHandsCommand,
    CommandOutcome,
    CommitRequest,
    CommittedEvent,
    FundingCommand,
    FundingKind,
    LobbyCommand,
    LobbyKind,
    OutcomeCode,
    PlayerActionCommand,
    SeatSyncCommand,
    StartHandCommand,
    StoredTable,
    TableCommand,
    TableId,
    TableSnapshot,
    TimeoutCommand,
)
from .store import StoreError, TableCommandStore

DeckSource: TypeAlias = Callable[[], Sequence[Card]]
HandIdSource: TypeAlias = Callable[[], HandId]
EventNotifier: TypeAlias = Callable[[CommittedEvent], Awaitable[None]]


def secure_deck() -> tuple[Card, ...]:
    deck = list(standard_deck())
    secrets.SystemRandom().shuffle(deck)
    return tuple(deck)


def opaque_hand_id() -> HandId:
    return HandId(str(uuid4()))


def _fingerprint(command: TableCommand) -> str:
    base: dict[str, object] = {
        "table_id": command.table_id,
        "type": type(command).__name__,
        "expected_revision": command.expected_revision,
        "caller_player_id": command.caller.player_id,
        "caller_is_admin": command.caller.is_admin,
    }
    if isinstance(command, StartHandCommand):
        base["payload"] = {
            "dealer_seat": command.dealer_seat,
            "small_blind": command.small_blind,
            "big_blind": command.big_blind,
        }
    elif isinstance(command, PlayerActionCommand):
        base["payload"] = {
            "player_id": command.player_id,
            "hand_id": command.hand_id,
            "hand_sequence": command.hand_sequence,
            "action": command.action.kind.value,
            "amount": command.action.amount,
        }
    elif isinstance(command, TimeoutCommand):
        base["payload"] = {
            "deadline_token": str(command.deadline.token),
            "hand_id": command.deadline.hand_id,
            "hand_sequence": command.deadline.hand_sequence,
            "player_id": command.deadline.player_id,
        }
    elif isinstance(command, SeatSyncCommand):
        base["payload"] = {
            "seats": [
                {"player_id": seat.player_id, "seat": seat.seat, "stack": seat.stack}
                for seat in command.seats
            ]
        }
    elif isinstance(command, FundingCommand):
        base["payload"] = {
            "kind": command.kind.value,
            "account_id": command.account_id,
            "player_id": command.player_id,
            "seat": command.seat,
            "amount": command.amount,
            "minimum_buy_in": command.minimum_buy_in,
            "maximum_buy_in": command.maximum_buy_in,
            "claim_seat": command.claim_seat,
        }
    elif isinstance(command, LobbyCommand):
        base["payload"] = {
            "kind": command.kind.value,
            "account_id": command.account_id,
            "small_blind": command.small_blind,
            "big_blind": command.big_blind,
            "minimum_buy_in": command.minimum_buy_in,
            "maximum_buy_in": command.maximum_buy_in,
            "capacity": command.capacity,
        }
    else:
        base["payload"] = {}
    return json.dumps(base, sort_keys=True, separators=(",", ":"))


def _apply_funding_state(state: TableState, command: FundingCommand) -> TableState:
    if state.active_hand is not None:
        raise PokerDomainError("funding is only allowed between hands")
    existing = next((seat for seat in state.seats if seat.player_id == command.player_id), None)
    if command.kind is FundingKind.BUY_IN:
        if (
            existing is not None
            or any(seat.seat == command.seat for seat in state.seats)
            or type(command.amount) is not int
            or not command.minimum_buy_in <= command.amount <= command.maximum_buy_in
        ):
            raise PokerDomainError("invalid buy-in")
        seats = (*state.seats, SeatedPlayer(command.player_id, command.seat, command.amount))
    elif command.kind is FundingKind.TOP_UP:
        if existing is None or type(command.amount) is not int or command.amount <= 0:
            raise PokerDomainError("invalid top-up")
        if existing.stack + command.amount > command.maximum_buy_in:
            raise PokerDomainError("stack limit")
        seats = tuple(
            replace(seat, stack=seat.stack + command.amount)
            if seat.player_id == command.player_id
            else seat
            for seat in state.seats
        )
    else:
        if existing is None or command.amount is not None:
            raise PokerDomainError("invalid cash-out")
        seats = tuple(seat for seat in state.seats if seat.player_id != command.player_id)
    return replace(state, seats=tuple(sorted(seats, key=lambda seat: seat.seat)))


@dataclass(slots=True)
class _QueuedCommand:
    submission_sequence: int
    command: TableCommand
    future: asyncio.Future[CommandOutcome]


class TableActor:
    def __init__(
        self,
        table_id: TableId,
        store: TableCommandStore,
        adopted: StoredTable,
        *,
        queue_size: int = 128,
        deck_source: DeckSource = secure_deck,
        hand_id_source: HandIdSource = opaque_hand_id,
        notifier: EventNotifier | None = None,
        notification_timeout: float = 0.25,
        action_timeout_seconds: float = 30,
    ) -> None:
        if queue_size <= 0:
            raise ValueError("queue_size must be positive")
        self.table_id = table_id
        self._store = store
        self._adopted = adopted
        self._queue: asyncio.Queue[_QueuedCommand] = asyncio.Queue(queue_size)
        self._deck_source = deck_source
        self._hand_id_source = hand_id_source
        self._notifier = notifier
        self._notification_timeout = notification_timeout
        self._action_timeout_seconds = action_timeout_seconds
        self._task: asyncio.Task[None] | None = None
        self._accepting = False
        self._failed = False
        self._submission_sequence = 0
        self._inflight: _QueuedCommand | None = None

    @classmethod
    async def create(
        cls,
        table_id: TableId,
        store: TableCommandStore,
        initial_state: TableState,
        **kwargs: object,
    ) -> "TableActor":
        loaded = await store.load(table_id)
        if loaded is None:
            loaded = StoredTable(initial_state, 0)
            await store.initialize(table_id, loaded)
        return cls(table_id, store, loaded, **kwargs)  # type: ignore[arg-type]

    async def start(self) -> None:
        if self._task is not None:
            return
        self._accepting = True
        self._task = asyncio.create_task(self._run(), name=f"table-actor:{self.table_id}")

    async def submit(self, command: TableCommand) -> CommandOutcome:
        revision = self._adopted.revision
        if command.table_id != self.table_id:
            return CommandOutcome(False, OutcomeCode.WRONG_TABLE, revision)
        if not self._accepting or self._failed or self._task is None:
            return CommandOutcome(False, OutcomeCode.ACTOR_UNAVAILABLE, revision)
        future: asyncio.Future[CommandOutcome] = asyncio.get_running_loop().create_future()
        if self._queue.full():
            return CommandOutcome(False, OutcomeCode.QUEUE_FULL, revision)
        self._submission_sequence += 1
        sequence = self._submission_sequence
        self._queue.put_nowait(_QueuedCommand(sequence, command, future))
        return await asyncio.shield(future)

    async def snapshot(self, *, viewer_id: str | None = None) -> TableSnapshot:
        adopted = self._adopted
        return TableSnapshot(
            adopted.revision,
            project_table(adopted.state, viewer_id=viewer_id),  # type: ignore[arg-type]
            adopted.deadline,
        )

    async def stop(self, *, drain: bool = True) -> None:
        self._accepting = False
        task = self._task
        if task is None:
            return
        if drain and not self._failed:
            await self._queue.join()
        inflight = self._inflight
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self._task = None
        if inflight is not None and not inflight.future.done():
            inflight.future.set_result(
                CommandOutcome(
                    False,
                    OutcomeCode.ACTOR_UNAVAILABLE,
                    self._adopted.revision,
                    resync_required=True,
                    submission_sequence=inflight.submission_sequence,
                )
            )
        self._inflight = None
        self._resolve_pending(OutcomeCode.ACTOR_UNAVAILABLE)

    async def _run(self) -> None:
        while True:
            queued = await self._queue.get()
            self._inflight = queued
            try:
                outcome = await self._process(queued.command, queued.submission_sequence)
                if not queued.future.done():
                    queued.future.set_result(outcome)
            except StoreError:
                self._failed = True
                self._accepting = False
                if not queued.future.done():
                    queued.future.set_result(
                        CommandOutcome(
                            False,
                            OutcomeCode.STORE_UNAVAILABLE,
                            self._adopted.revision,
                            resync_required=True,
                            submission_sequence=queued.submission_sequence,
                        )
                    )
                self._resolve_pending(OutcomeCode.STORE_UNAVAILABLE)
                return
            finally:
                self._inflight = None
                self._queue.task_done()

    async def _process(self, command: TableCommand, sequence: int) -> CommandOutcome:
        key = (command.caller.actor_id, command.command_id)
        fingerprint = _fingerprint(command)
        stored = await self._store.lookup(key)
        if stored is not None:
            if stored.fingerprint == fingerprint:
                return stored.outcome
            return CommandOutcome(
                False,
                OutcomeCode.COMMAND_ID_REUSED,
                self._adopted.revision,
                submission_sequence=sequence,
            )

        state = self._adopted.state
        revision = self._adopted.revision
        rejection = self._validate(command, revision, sequence)
        if rejection is not None:
            await self._commit(command, fingerprint, rejection, state, revision, None)
            return rejection

        try:
            if isinstance(command, StartHandCommand):
                next_state = start_hand(
                    state,
                    hand_id=self._hand_id_source(),
                    hand_sequence=state.hand_sequence + 1,
                    dealer_seat=command.dealer_seat,
                    small_blind=command.small_blind,
                    big_blind=command.big_blind,
                    ordered_deck=self._deck_source(),
                )
            elif isinstance(command, PlayerActionCommand):
                next_state = apply_action(
                    state,
                    hand_id=command.hand_id,
                    hand_sequence=command.hand_sequence,
                    player_id=command.player_id,
                    action=command.action,
                )
            elif isinstance(command, TimeoutCommand):
                if self._adopted.deadline != command.deadline:
                    raise PokerDomainError("stale action deadline")
                legal = legal_actions(
                    state,
                    hand_id=command.deadline.hand_id,
                    hand_sequence=command.deadline.hand_sequence,
                    player_id=command.deadline.player_id,
                )
                timeout_action = PlayerAction(
                    ActionKind.CHECK if legal.can_check else ActionKind.FOLD
                )
                next_state = apply_action(
                    state,
                    hand_id=command.deadline.hand_id,
                    hand_sequence=command.deadline.hand_sequence,
                    player_id=command.deadline.player_id,
                    action=timeout_action,
                )
            elif isinstance(command, BetweenHandsCommand):
                next_state = to_between_hands(state)
            elif isinstance(command, SeatSyncCommand):
                if state.active_hand is not None:
                    raise PokerDomainError("cannot synchronize seats during a hand")
                next_state = replace(state, seats=command.seats)
            elif isinstance(command, FundingCommand):
                next_state = _apply_funding_state(state, command)
            else:
                if command.kind in (LobbyKind.SIT_OUT, LobbyKind.RETURN) and state.active_hand:
                    raise PokerDomainError("readiness changes are only allowed between hands")
                next_state = state
        except PokerDomainError as error:
            outcome = CommandOutcome(
                False,
                OutcomeCode.DOMAIN_REJECTED,
                revision,
                message=type(error).__name__,
                submission_sequence=sequence,
            )
            await self._commit(command, fingerprint, outcome, state, revision, None)
            return outcome

        next_revision = revision + (next_state != state or isinstance(command, LobbyCommand))
        next_deadline = self._deadline_for(next_state, next_revision)
        outcome = CommandOutcome(
            True,
            OutcomeCode.ACCEPTED,
            next_revision,
            submission_sequence=sequence,
        )
        committed = await self._commit(
            command,
            fingerprint,
            outcome,
            next_state,
            next_revision,
            type(command).__name__,
            next_deadline,
        )
        if not committed.accepted:
            return committed
        self._adopted = StoredTable(next_state, next_revision, next_deadline)
        await self._notify(command, committed, next_state)
        return committed

    def _validate(
        self, command: TableCommand, revision: int, sequence: int
    ) -> CommandOutcome | None:
        if (
            type(command.expected_revision) is not int
            or command.expected_revision < 0
            or not command.caller.actor_id.strip()
        ):
            return CommandOutcome(
                False,
                OutcomeCode.INVALID_COMMAND,
                revision,
                submission_sequence=sequence,
            )
        if isinstance(command, (StartHandCommand, BetweenHandsCommand, SeatSyncCommand)):
            authorized = command.caller.is_admin
        elif isinstance(command, LobbyCommand):
            authorized = (
                command.caller.is_admin
                if command.kind in (LobbyKind.OPEN, LobbyKind.CLOSE)
                else command.caller.actor_id == command.account_id
            )
        elif isinstance(command, TimeoutCommand):
            authorized = command.caller.is_admin
        elif isinstance(command, FundingCommand):
            authorized = (
                command.caller.actor_id == command.account_id
                and command.caller.player_id == command.player_id
            )
        else:
            authorized = (
                command.caller.player_id is not None
                and command.caller.player_id == command.player_id
            )
        if not authorized:
            return CommandOutcome(
                False,
                OutcomeCode.UNAUTHORIZED,
                revision,
                submission_sequence=sequence,
            )
        if command.expected_revision != revision:
            return CommandOutcome(
                False,
                OutcomeCode.STALE_REVISION,
                revision,
                resync_required=True,
                submission_sequence=sequence,
            )
        return None

    async def _commit(
        self,
        command: TableCommand,
        fingerprint: str,
        outcome: CommandOutcome,
        state: TableState,
        new_revision: int,
        event_type: str | None,
        deadline: ActionDeadline | None = None,
    ) -> CommandOutcome:
        return await self._store.commit(
            CommitRequest(
                table_id=self.table_id,
                key=(command.caller.actor_id, command.command_id),
                fingerprint=fingerprint,
                outcome=outcome,
                base_revision=self._adopted.revision,
                new_revision=new_revision,
                state=state,
                event_type=event_type,
                funding=(
                    command if outcome.accepted and isinstance(command, FundingCommand) else None
                ),
                lobby=(command if outcome.accepted and isinstance(command, LobbyCommand) else None),
                deadline=deadline if outcome.accepted else self._adopted.deadline,
            )
        )

    def _deadline_for(self, state: TableState, revision: int) -> ActionDeadline | None:
        hand = state.active_hand
        if hand is None or hand.current_actor_seat is None:
            return None
        player = next(item for item in hand.players if item.seat == hand.current_actor_seat)
        token = uuid5(
            NAMESPACE_URL,
            f"{self.table_id}:{revision}:{hand.hand_sequence}:{player.player_id}",
        )
        return ActionDeadline(
            token,
            datetime.now(UTC) + timedelta(seconds=self._action_timeout_seconds),
            hand.hand_id,
            hand.hand_sequence,
            player.player_id,
        )

    async def _notify(
        self, command: TableCommand, outcome: CommandOutcome, state: TableState
    ) -> None:
        if self._notifier is None:
            return
        event = CommittedEvent(
            self.table_id,
            outcome.revision,
            command.command_id,
            type(command).__name__,
            project_table(state),
        )
        try:
            await asyncio.wait_for(self._notifier(event), self._notification_timeout)
        except (TimeoutError, Exception):
            return

    def _resolve_pending(self, code: OutcomeCode) -> None:
        while True:
            try:
                queued = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            if not queued.future.done():
                queued.future.set_result(
                    CommandOutcome(
                        False,
                        code,
                        self._adopted.revision,
                        resync_required=True,
                        submission_sequence=queued.submission_sequence,
                    )
                )
            self._queue.task_done()
