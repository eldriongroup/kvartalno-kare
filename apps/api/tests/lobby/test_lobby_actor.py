import asyncio
from uuid import uuid4

from app.poker import PlayerId, SeatedPlayer, TableState
from app.table_actor import (
    CallerContext,
    InMemoryTableCommandStore,
    LobbyCommand,
    LobbyKind,
    OutcomeCode,
    TableActor,
)


def test_lobby_commands_are_authorized_serialized_and_idempotent() -> None:
    asyncio.run(_exercise_lobby_commands())


async def _exercise_lobby_commands() -> None:
    store = InMemoryTableCommandStore()
    actor = await TableActor.create(
        "demo",
        store,
        TableState((SeatedPlayer(PlayerId("player"), 1, 100),)),
    )
    await actor.start()
    try:
        command_id = uuid4()
        open_command = LobbyCommand(
            "demo",
            command_id,
            CallerContext("admin", is_admin=True),
            0,
            LobbyKind.OPEN,
            small_blind=10,
            big_blind=20,
            minimum_buy_in=20,
            maximum_buy_in=100,
            capacity=8,
        )
        accepted = await actor.submit(open_command)
        replayed = await actor.submit(open_command)
        assert accepted.accepted and accepted.revision == 1
        assert replayed == accepted

        forbidden = await actor.submit(
            LobbyCommand(
                "demo",
                uuid4(),
                CallerContext("player"),
                1,
                LobbyKind.CLOSE,
            )
        )
        assert forbidden.code is OutcomeCode.UNAUTHORIZED

        sitting_out = await actor.submit(
            LobbyCommand(
                "demo",
                uuid4(),
                CallerContext("player"),
                1,
                LobbyKind.SIT_OUT,
                account_id="player",
            )
        )
        assert sitting_out.accepted and sitting_out.revision == 2
    finally:
        await actor.stop()
