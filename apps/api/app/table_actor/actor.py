"""Single-owner asyncio table actor with commit-before-adopt semantics."""

import asyncio
import json
import secrets
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import TypeAlias
from uuid import uuid4

from app.poker import (
    Card,
    HandId,
    PokerDomainError,
    TableState,
    apply_action,
    project_table,
    standard_deck,
    start_hand,
    to_between_hands,
)

from .model import (
    BetweenHandsCommand,
    CommandOutcome,
    CommitRequest,
    CommittedEvent,
    OutcomeCode,
    PlayerActionCommand,
    StartHandCommand,
    StoredTable,
    TableCommand,
    TableId,
    TableSnapshot,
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
    else:
        base["payload"] = {}
    return json.dumps(base, sort_keys=True, separators=(",", ":"))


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
            else:
                next_state = to_between_hands(state)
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

        outcome = CommandOutcome(
            True,
            OutcomeCode.ACCEPTED,
            revision + 1,
            submission_sequence=sequence,
        )
        await self._commit(
            command, fingerprint, outcome, next_state, revision + 1, type(command).__name__
        )
        self._adopted = StoredTable(next_state, revision + 1)
        await self._notify(command, outcome, next_state)
        return outcome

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
        if isinstance(command, (StartHandCommand, BetweenHandsCommand)):
            authorized = command.caller.is_admin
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
    ) -> None:
        await self._store.commit(
            CommitRequest(
                table_id=self.table_id,
                key=(command.caller.actor_id, command.command_id),
                fingerprint=fingerprint,
                outcome=outcome,
                base_revision=self._adopted.revision,
                new_revision=new_revision,
                state=state,
                event_type=event_type,
            )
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
