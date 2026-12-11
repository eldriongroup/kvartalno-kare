import asyncio
from collections.abc import Coroutine
from dataclasses import asdict
from typing import Any, TypeVar
from uuid import UUID, uuid4

import pytest

from app.poker import (
    ActionKind,
    HandId,
    PlayerAction,
    PlayerId,
    SeatedPlayer,
    TableState,
    standard_deck,
)
from app.table_actor import (
    BetweenHandsCommand,
    CallerContext,
    DuplicateTableOwnerError,
    InMemoryTableCommandStore,
    OutcomeCode,
    PlayerActionCommand,
    StartHandCommand,
    TableActor,
    TableActorRegistry,
)

T = TypeVar("T")
ADMIN = CallerContext("admin", is_admin=True)


def run(awaitable: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(awaitable)


def initial() -> TableState:
    return TableState(
        (SeatedPlayer(PlayerId("A"), 1, 100), SeatedPlayer(PlayerId("B"), 5, 100))
    )


def start_command(revision: int = 0, command_id: UUID | None = None) -> StartHandCommand:
    return StartHandCommand("table", command_id or uuid4(), ADMIN, revision, 1, 5, 10)


def action_from_snapshot(
    snapshot: Any,
    revision: int,
    action: PlayerAction,
    *,
    command_id: UUID | None = None,
    caller_player: PlayerId | None = None,
    target_player: PlayerId | None = None,
) -> PlayerActionCommand:
    hand = snapshot.projection.active_hand
    assert hand is not None and hand.current_actor_seat is not None
    actor = next(player for player in hand.players if player.seat == hand.current_actor_seat)
    player_id = target_player or actor.player_id
    caller_id = caller_player or actor.player_id
    return PlayerActionCommand(
        "table",
        command_id or uuid4(),
        CallerContext(f"actor:{caller_id}", player_id=caller_id),
        revision,
        player_id,
        hand.hand_id,
        hand.hand_sequence,
        action,
    )


async def make_actor(
    store: InMemoryTableCommandStore | None = None,
    **kwargs: object,
) -> tuple[TableActor, InMemoryTableCommandStore]:
    actual_store = store or InMemoryTableCommandStore()
    actor = await TableActor.create(
        "table",
        actual_store,
        initial(),
        deck_source=standard_deck,
        hand_id_source=lambda: HandId("hand-1"),
        **kwargs,
    )
    await actor.start()
    return actor, actual_store


def test_complete_heads_up_hand_revisions_projection_and_next_sequence() -> None:
    async def scenario() -> None:
        actor, _store = await make_actor()
        try:
            started = await actor.submit(start_command())
            assert started.accepted and started.revision == 1
            snapshot = await actor.snapshot(viewer_id="A")
            assert snapshot.projection.active_hand is not None
            own = {
                player.player_id: player.hole_cards
                for player in snapshot.projection.active_hand.players
            }
            assert own["A"] is not None and own["B"] is None

            revision = 1
            actions = [ActionKind.CALL, ActionKind.CHECK, *(ActionKind.CHECK for _ in range(6))]
            for kind in actions:
                snapshot = await actor.snapshot()
                outcome = await actor.submit(
                    action_from_snapshot(snapshot, revision, PlayerAction(kind))
                )
                revision += 1
                assert outcome.accepted and outcome.revision == revision
            terminal = await actor.snapshot()
            assert terminal.revision == 9
            assert terminal.projection.completed_hand is not None
            final_stacks = {
                item.player_id: item.amount
                for item in terminal.projection.completed_hand.final_stacks
            }
            assert final_stacks == {
                "A": 100,
                "B": 100,
            }
            advanced = await actor.submit(
                BetweenHandsCommand("table", uuid4(), ADMIN, terminal.revision)
            )
            assert advanced.accepted and advanced.revision == 10
        finally:
            await actor.stop()

    run(scenario())


def test_concurrent_commands_same_revision_fifo_and_stale_second() -> None:
    async def scenario() -> None:
        actor, _store = await make_actor()
        try:
            await actor.submit(start_command())
            snapshot = await actor.snapshot()
            first = action_from_snapshot(snapshot, 1, PlayerAction(ActionKind.CALL))
            second = action_from_snapshot(snapshot, 1, PlayerAction(ActionKind.FOLD))
            one, two = await asyncio.gather(actor.submit(first), actor.submit(second))
            assert one.accepted
            assert two.code is OutcomeCode.STALE_REVISION
            assert one.submission_sequence is not None and two.submission_sequence is not None
            assert one.submission_sequence < two.submission_sequence
            assert (await actor.snapshot()).revision == 2
        finally:
            await actor.stop()

    run(scenario())


def test_identical_retry_changed_payload_and_different_actor_same_uuid() -> None:
    async def scenario() -> None:
        actor, _store = await make_actor()
        try:
            command_id = uuid4()
            command = start_command(command_id=command_id)
            first, concurrent_retry = await asyncio.gather(
                actor.submit(command), actor.submit(command)
            )
            assert first == concurrent_retry
            assert (await actor.submit(command)) == first
            changed = StartHandCommand("table", command_id, ADMIN, 0, 1, 1, 2)
            assert (await actor.submit(changed)).code is OutcomeCode.COMMAND_ID_REUSED
            other = StartHandCommand(
                "table", command_id, CallerContext("other", is_admin=True), 1, 1, 5, 10
            )
            assert (await actor.submit(other)).code is OutcomeCode.DOMAIN_REJECTED
            assert (await actor.snapshot()).revision == 1
        finally:
            await actor.stop()

    run(scenario())


def test_rejections_are_stable_and_authorization_prevents_impersonation() -> None:
    async def scenario() -> None:
        actor, _store = await make_actor()
        try:
            unauthorized = StartHandCommand(
                "table", uuid4(), CallerContext("player", player_id=PlayerId("A")), 0, 1, 5, 10
            )
            first = await actor.submit(unauthorized)
            assert first.code is OutcomeCode.UNAUTHORIZED
            assert await actor.submit(unauthorized) == first
            await actor.submit(start_command())
            snapshot = await actor.snapshot()
            impersonated = action_from_snapshot(
                snapshot,
                1,
                PlayerAction(ActionKind.CALL),
                caller_player=PlayerId("B"),
                target_player=PlayerId("A"),
            )
            assert (await actor.submit(impersonated)).code is OutcomeCode.UNAUTHORIZED
            stale = action_from_snapshot(snapshot, 0, PlayerAction(ActionKind.CALL))
            assert (await actor.submit(stale)).code is OutcomeCode.STALE_REVISION
            assert (await actor.snapshot()).revision == 1
        finally:
            await actor.stop()

    run(scenario())


def test_commit_failure_stops_actor_without_adoption() -> None:
    async def scenario() -> None:
        events: list[object] = []

        async def notifier(event: object) -> None:
            events.append(event)

        actor, store = await make_actor(notifier=notifier)
        command = start_command(command_id=uuid4())
        store.fail_next_commit = True
        outcome = await actor.submit(command)
        assert outcome.code is OutcomeCode.STORE_UNAVAILABLE
        assert (await actor.snapshot()).revision == 0
        assert (await actor.submit(start_command())).code is OutcomeCode.ACTOR_UNAVAILABLE
        assert events == []
        await actor.stop(drain=False)

        reloaded, _ = await make_actor(store)
        try:
            retry = await reloaded.submit(command)
            assert retry.accepted and retry.revision == 1
            assert (await reloaded.snapshot()).revision == 1
        finally:
            await reloaded.stop()

    run(scenario())


def test_ambiguous_commit_reload_resolves_retry_without_duplicate_application() -> None:
    async def scenario() -> None:
        store = InMemoryTableCommandStore()
        actor, _ = await make_actor(store)
        command = start_command(command_id=uuid4())
        store.ambiguous_next_commit = True
        outcome = await actor.submit(command)
        assert outcome.code is OutcomeCode.STORE_UNAVAILABLE
        assert (await actor.snapshot()).revision == 0
        await actor.stop(drain=False)

        reloaded, _ = await make_actor(store)
        try:
            retry = await reloaded.submit(command)
            assert retry.accepted and retry.revision == 1
            assert (await reloaded.snapshot()).revision == 1
            assert len(store.commit_log) == 1
        finally:
            await reloaded.stop()

    run(scenario())


def test_snapshot_and_event_are_safe_and_notification_failure_does_not_rollback() -> None:
    async def failing_notifier(_event: object) -> None:
        raise RuntimeError("delivery failed")

    async def scenario() -> None:
        actor, _store = await make_actor(notifier=failing_notifier)
        try:
            outcome = await actor.submit(start_command())
            assert outcome.accepted
            snapshot = await actor.snapshot()
            serialized = repr(asdict(snapshot.projection))
            assert "remaining_deck" not in serialized
            assert all(
                player.hole_cards is None
                for player in snapshot.projection.active_hand.players  # type: ignore[union-attr]
            )
            assert snapshot.revision == 1
        finally:
            await actor.stop()

    run(scenario())


def test_registry_duplicate_owner_wrong_table_and_shutdown() -> None:
    async def scenario() -> None:
        store = InMemoryTableCommandStore()
        registry = TableActorRegistry(store)
        actor = await registry.create(
            "table",
            initial(),
            deck_source=standard_deck,
            hand_id_source=lambda: HandId("hand-1"),
        )
        with pytest.raises(DuplicateTableOwnerError):
            await registry.create("table", initial())
        wrong = StartHandCommand("wrong", uuid4(), ADMIN, 0, 1, 5, 10)
        assert (await actor.submit(wrong)).code is OutcomeCode.WRONG_TABLE
        await registry.close()
        assert (await actor.submit(start_command())).code is OutcomeCode.ACTOR_UNAVAILABLE

    run(scenario())


def test_cancelled_submitter_does_not_cancel_queued_command() -> None:
    class BlockingStore(InMemoryTableCommandStore):
        def __init__(self) -> None:
            super().__init__()
            self.entered = asyncio.Event()
            self.release = asyncio.Event()

        async def lookup(self, key: Any) -> Any:
            self.entered.set()
            await self.release.wait()
            return await super().lookup(key)

    async def scenario() -> None:
        store = BlockingStore()
        actor, _ = await make_actor(store)
        task = asyncio.create_task(actor.submit(start_command()))
        await store.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        store.release.set()
        for _ in range(20):
            if (await actor.snapshot()).revision == 1:
                break
            await asyncio.sleep(0)
        assert (await actor.snapshot()).revision == 1
        await actor.stop()

    run(scenario())


def test_bounded_queue_and_immediate_shutdown_resolve_all_callers() -> None:
    class BlockingStore(InMemoryTableCommandStore):
        def __init__(self) -> None:
            super().__init__()
            self.entered = asyncio.Event()
            self.release = asyncio.Event()

        async def lookup(self, key: Any) -> Any:
            self.entered.set()
            await self.release.wait()
            return await super().lookup(key)

    async def scenario() -> None:
        store = BlockingStore()
        actor, _ = await make_actor(store, queue_size=1)
        first = asyncio.create_task(actor.submit(start_command(command_id=uuid4())))
        await store.entered.wait()
        second = asyncio.create_task(actor.submit(start_command(command_id=uuid4())))
        await asyncio.sleep(0)
        third = await actor.submit(start_command(command_id=uuid4()))
        assert third.code is OutcomeCode.QUEUE_FULL
        assert third.submission_sequence is None
        await actor.stop(drain=False)
        one, two = await asyncio.gather(first, second)
        assert one.code is OutcomeCode.ACTOR_UNAVAILABLE
        assert two.code is OutcomeCode.ACTOR_UNAVAILABLE
        assert (one.submission_sequence, two.submission_sequence) == (1, 2)

    run(scenario())


def test_next_hand_uses_explicit_sequence_two() -> None:
    async def scenario() -> None:
        ids = iter((HandId("hand-1"), HandId("hand-2")))
        store = InMemoryTableCommandStore()
        actor = await TableActor.create(
            "table",
            store,
            initial(),
            deck_source=standard_deck,
            hand_id_source=lambda: next(ids),
        )
        await actor.start()
        try:
            assert (await actor.submit(start_command())).accepted
            snapshot = await actor.snapshot()
            folded = await actor.submit(
                action_from_snapshot(snapshot, 1, PlayerAction(ActionKind.FOLD))
            )
            assert folded.accepted and folded.revision == 2
            assert (
                await actor.submit(BetweenHandsCommand("table", uuid4(), ADMIN, 2))
            ).accepted
            second = StartHandCommand("table", uuid4(), ADMIN, 3, 5, 5, 10)
            assert (await actor.submit(second)).accepted
            current = await actor.snapshot()
            assert current.revision == 4
            assert current.projection.active_hand is not None
            assert current.projection.active_hand.hand_sequence == 2
            assert current.projection.active_hand.hand_id == HandId("hand-2")
        finally:
            await actor.stop()

    run(scenario())


def test_deterministic_domain_rejection_is_stored_and_stable() -> None:
    async def scenario() -> None:
        actor, store = await make_actor()
        try:
            await actor.submit(start_command())
            rejected = start_command(revision=1, command_id=uuid4())
            first = await actor.submit(rejected)
            assert first.code is OutcomeCode.DOMAIN_REJECTED
            assert await actor.submit(rejected) == first
            assert len(store.commit_log) == 2
            assert (await actor.snapshot()).revision == 1
        finally:
            await actor.stop()

    run(scenario())


def test_stale_hand_identity_and_illegal_action_do_not_mutate() -> None:
    async def scenario() -> None:
        actor, _store = await make_actor()
        try:
            await actor.submit(start_command())
            snapshot = await actor.snapshot()
            command = action_from_snapshot(
                snapshot, 1, PlayerAction(ActionKind.CHECK)
            )
            stale_identity = PlayerActionCommand(
                command.table_id,
                uuid4(),
                command.caller,
                command.expected_revision,
                command.player_id,
                HandId("previous-hand"),
                command.hand_sequence,
                PlayerAction(ActionKind.CALL),
            )
            assert (
                await actor.submit(stale_identity)
            ).code is OutcomeCode.DOMAIN_REJECTED
            assert (await actor.submit(command)).code is OutcomeCode.DOMAIN_REJECTED
            assert (await actor.snapshot()).revision == 1
        finally:
            await actor.stop()

    run(scenario())


def test_commit_is_visible_in_store_before_event_publication() -> None:
    async def scenario() -> None:
        store = InMemoryTableCommandStore()
        observed: list[tuple[int, int]] = []

        async def notifier(event: Any) -> None:
            durable = await store.load("table")
            assert durable is not None
            observed.append((durable.revision, event.revision))

        actor, _ = await make_actor(store, notifier=notifier)
        try:
            assert (await actor.submit(start_command())).accepted
            assert observed == [(1, 1)]
        finally:
            await actor.stop()

    run(scenario())
