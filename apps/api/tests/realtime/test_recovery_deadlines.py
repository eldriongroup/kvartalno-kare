import asyncio
from uuid import uuid4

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
    CallerContext,
    InMemoryTableCommandStore,
    OutcomeCode,
    PlayerActionCommand,
    StartHandCommand,
    TableActor,
    TimeoutCommand,
)


def test_timeout_is_actor_serialized_and_stale_callback_is_safe() -> None:
    asyncio.run(_exercise_timeout())


async def _exercise_timeout() -> None:
    actor = await TableActor.create(
        "table",
        InMemoryTableCommandStore(),
        TableState(
            (
                SeatedPlayer(PlayerId("A"), 1, 100),
                SeatedPlayer(PlayerId("B"), 5, 100),
                SeatedPlayer(PlayerId("C"), 7, 100),
            )
        ),
        deck_source=standard_deck,
        hand_id_source=lambda: HandId("hand"),
        action_timeout_seconds=60,
    )
    await actor.start()
    try:
        started = await actor.submit(
            StartHandCommand("table", uuid4(), CallerContext("admin", is_admin=True), 0, 1, 5, 10)
        )
        snapshot = await actor.snapshot(viewer_id="A")
        assert started.accepted and snapshot.deadline is not None
        assert snapshot.deadline.player_id == "A"

        timed_out = await actor.submit(
            TimeoutCommand(
                "table",
                snapshot.deadline.token,
                CallerContext("system:deadline", is_admin=True),
                snapshot.revision,
                snapshot.deadline,
            )
        )
        assert timed_out.accepted
        after = await actor.snapshot(viewer_id="A")
        player = next(
            item for item in after.projection.active_hand.players if item.player_id == "A"
        )
        assert player.folded

        stale = await actor.submit(
            TimeoutCommand(
                "table",
                uuid4(),
                CallerContext("system:deadline", is_admin=True),
                snapshot.revision,
                snapshot.deadline,
            )
        )
        assert stale.code is OutcomeCode.STALE_REVISION
        assert await actor.snapshot(viewer_id="A") == after

        called = await actor.submit(
            PlayerActionCommand(
                "table",
                uuid4(),
                CallerContext("B", player_id=PlayerId("B")),
                after.revision,
                PlayerId("B"),
                HandId("hand"),
                1,
                PlayerAction(ActionKind.CALL),
            )
        )
        check_snapshot = await actor.snapshot(viewer_id="C")
        assert called.accepted and check_snapshot.deadline is not None
        checked = await actor.submit(
            TimeoutCommand(
                "table",
                check_snapshot.deadline.token,
                CallerContext("system:deadline", is_admin=True),
                check_snapshot.revision,
                check_snapshot.deadline,
            )
        )
        assert checked.accepted
    finally:
        await actor.stop()
