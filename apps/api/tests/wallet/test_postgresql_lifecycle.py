import asyncio
import os
import re
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine

from app.auth.service import AuthService
from app.poker import PlayerId, TableState
from app.realtime.runtime import LocalMultiplayerRuntime, MultiplayerSettings
from app.table_actor import (
    CallerContext,
    FundingCommand,
    FundingKind,
    LobbyCommand,
    LobbyKind,
    PostgreSQLTableCommandStore,
    StartHandCommand,
    TableActor,
    TimeoutCommand,
)

DATABASE_URL = os.getenv("FEATURE006_TEST_DATABASE_URL")
TEST_SCHEMA = os.getenv("FEATURE006_TEST_SCHEMA")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL
    or not TEST_SCHEMA
    or re.fullmatch(r"feature006_test_[0-9a-f]{16}", TEST_SCHEMA) is None,
    reason="verified isolated PostgreSQL schema required",
)


def isolate_engine(engine: object) -> None:
    assert TEST_SCHEMA
    quoted = f'"{TEST_SCHEMA}"'

    @event.listens_for(engine, "checkout")
    def set_search_path(dbapi_connection: object, _: object, __: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute(f"SET search_path TO {quoted}")
        cursor.close()


def assert_isolated(engine: object) -> None:
    assert TEST_SCHEMA
    with engine.connect() as connection:  # type: ignore[attr-defined]
        assert connection.execute(text("select current_schema() ")).scalar_one() == TEST_SCHEMA


def isolated_create_engine(url: str, **kwargs: Any) -> Engine:
    engine = create_engine(url, **kwargs)
    isolate_engine(engine)
    assert_isolated(engine)
    return engine


def test_full_lobby_recovery_and_close_lifecycle() -> None:
    assert DATABASE_URL
    service = AuthService(DATABASE_URL)
    isolate_engine(service.engine)
    assert_isolated(service.engine)
    service.bootstrap_admin("lifecycle_admin", "correct horse battery")
    _, admin = service.login("lifecycle_admin", "correct horse battery")
    players = []
    for index in (1, 2):
        account = service.redeem_signup(
            service.create_invitation(admin),
            f"lifecycle_player_{index}",
            "another safe passphrase",
            None,
        )
        service.admin_credit(
            admin,
            account_id=account.id,
            amount=200,
            reason="lifecycle test",
            operation_id=str(uuid4()),
        )
        players.append(account)

    async def scenario() -> None:
        store = PostgreSQLTableCommandStore(DATABASE_URL)
        isolate_engine(store.engine)
        assert_isolated(store.engine)
        actor = await TableActor.create("lifecycle", store, TableState(()))
        await actor.start()
        opened = await actor.submit(
            LobbyCommand(
                "lifecycle",
                uuid4(),
                CallerContext(admin.account_id, is_admin=True),
                0,
                LobbyKind.OPEN,
                small_blind=5,
                big_blind=10,
                minimum_buy_in=20,
                maximum_buy_in=100,
                capacity=8,
            )
        )
        assert opened.accepted and opened.revision == 1

        def buy(index: int, seat: int, revision: int) -> FundingCommand:
            account = players[index]
            player_id = PlayerId(f"lifecycle-{index + 1}")
            return FundingCommand(
                "lifecycle",
                uuid4(),
                CallerContext(account.id, player_id),
                revision,
                FundingKind.BUY_IN,
                account.id,
                player_id,
                seat,
                100,
                20,
                100,
                claim_seat=True,
            )

        race = await asyncio.gather(actor.submit(buy(0, 1, 1)), actor.submit(buy(1, 1, 1)))
        assert sum(item.accepted for item in race) == 1
        winner = next(index for index, item in enumerate(race) if item.accepted)
        loser = 1 - winner
        with service.engine.connect() as db:
            assert (
                db.execute(
                    text("select wallet_balance from auth_accounts where id=:id"),
                    {"id": players[loser].id},
                ).scalar_one()
                == 200
            )
        assert (await actor.submit(buy(loser, 5, 2))).accepted

        account = players[winner]
        assert (
            await actor.submit(
                LobbyCommand(
                    "lifecycle",
                    uuid4(),
                    CallerContext(account.id),
                    3,
                    LobbyKind.SIT_OUT,
                    account_id=account.id,
                )
            )
        ).accepted
        assert (
            await actor.submit(
                LobbyCommand(
                    "lifecycle",
                    uuid4(),
                    CallerContext(account.id),
                    4,
                    LobbyKind.RETURN,
                    account_id=account.id,
                )
            )
        ).accepted
        started = await actor.submit(
            StartHandCommand(
                "lifecycle",
                uuid4(),
                CallerContext(admin.account_id, is_admin=True),
                5,
                1,
                5,
                10,
            )
        )
        active = await actor.snapshot()
        assert started.accepted and active.deadline is not None
        await actor.stop()
        store.close()

        recovered_store = PostgreSQLTableCommandStore(DATABASE_URL)
        isolate_engine(recovered_store.engine)
        assert_isolated(recovered_store.engine)
        recovered = await TableActor.create("lifecycle", recovered_store, TableState(()))
        await recovered.start()
        restored = await recovered.snapshot()
        assert restored.deadline == active.deadline
        assert (
            await recovered.submit(
                TimeoutCommand(
                    "lifecycle",
                    active.deadline.token,
                    CallerContext("system:deadline", is_admin=True),
                    restored.revision,
                    active.deadline,
                )
            )
        ).accepted
        await recovered.stop()
        recovered_store.close()

        disconnected_account = players[winner].id
        with patch("app.realtime.runtime.create_engine", side_effect=isolated_create_engine):
            disconnect_runtime = LocalMultiplayerRuntime(
                MultiplayerSettings(
                    enabled=True,
                    demo_table_id="lifecycle",
                    database_url=DATABASE_URL,
                    between_hand_delay_seconds=999,
                    disconnect_grace_seconds=0.01,
                )
            )
            isolate_engine(disconnect_runtime.store.engine)  # type: ignore[union-attr]
            assert_isolated(disconnect_runtime.store.engine)  # type: ignore[union-attr]
            await disconnect_runtime.start()
            await disconnect_runtime.player_disconnected(disconnected_account)
            ready = True
            for _attempt in range(40):
                await asyncio.sleep(0.05)
                with service.engine.connect() as db:
                    ready = db.execute(
                        text("select ready from funded_table_seats where account_id=:id"),
                        {"id": disconnected_account},
                    ).scalar_one()
                if ready is False:
                    break
            assert ready is False
            await disconnect_runtime.player_connected(disconnected_account)
            assert disconnect_runtime.actor is not None
            snapshot = await disconnect_runtime.actor.snapshot()
            assert (
                await disconnect_runtime.actor.submit(
                    LobbyCommand(
                        "lifecycle",
                        uuid4(),
                        CallerContext(disconnected_account),
                        snapshot.revision,
                        LobbyKind.RETURN,
                        account_id=disconnected_account,
                    )
                )
            ).accepted
            await disconnect_runtime.close()

        with patch("app.realtime.runtime.create_engine", side_effect=isolated_create_engine):
            automatic = LocalMultiplayerRuntime(
                MultiplayerSettings(
                    enabled=True,
                    demo_table_id="lifecycle",
                    database_url=DATABASE_URL,
                    between_hand_delay_seconds=0.01,
                    action_timeout_seconds=60,
                )
            )
            isolate_engine(automatic.store.engine)  # type: ignore[union-attr]
            assert_isolated(automatic.store.engine)  # type: ignore[union-attr]
            await automatic.start()
            assert automatic.actor is not None
            for _attempt in range(40):
                next_hand = await automatic.actor.snapshot()
                if next_hand.projection.active_hand is not None:
                    break
                await asyncio.sleep(0.05)
            assert next_hand.projection.active_hand is not None
            assert next_hand.projection.hand_sequence == 2
            assert next_hand.deadline is not None
            assert (
                await automatic.actor.submit(
                    TimeoutCommand(
                        "lifecycle",
                        next_hand.deadline.token,
                        CallerContext("system:deadline", is_admin=True),
                        next_hand.revision,
                        next_hand.deadline,
                    )
                )
            ).accepted
            await automatic.close()

        closing_store = PostgreSQLTableCommandStore(DATABASE_URL)
        isolate_engine(closing_store.engine)
        assert_isolated(closing_store.engine)
        closing = await TableActor.create("lifecycle", closing_store, TableState(()))
        await closing.start()
        snapshot = await closing.snapshot()
        assert (
            await closing.submit(
                LobbyCommand(
                    "lifecycle",
                    uuid4(),
                    CallerContext(admin.account_id, is_admin=True),
                    snapshot.revision,
                    LobbyKind.CLOSE,
                )
            )
        ).accepted
        for index, account in enumerate(players, start=1):
            snapshot = await closing.snapshot()
            player_id = PlayerId(f"lifecycle-{index}")
            seat = next(item for item in snapshot.projection.seats if item.player_id == player_id)
            assert (
                await closing.submit(
                    FundingCommand(
                        "lifecycle",
                        uuid4(),
                        CallerContext(account.id, player_id),
                        snapshot.revision,
                        FundingKind.CASH_OUT,
                        account.id,
                        player_id,
                        seat.seat,
                        None,
                        20,
                        100,
                    )
                )
            ).accepted
        snapshot = await closing.snapshot()
        assert (
            await closing.submit(
                LobbyCommand(
                    "lifecycle",
                    uuid4(),
                    CallerContext(admin.account_id, is_admin=True),
                    snapshot.revision,
                    LobbyKind.CLOSE,
                )
            )
        ).accepted
        await closing.stop()
        closing_store.close()

        with service.engine.connect() as db:
            status = db.execute(
                text("select status from poker_table_sessions where table_id='lifecycle'")
            ).scalar_one()
            wallets = db.execute(
                text(
                    "select sum(wallet_balance) from auth_accounts "
                    "where username like 'lifecycle_player_%'"
                )
            ).scalar_one()
            seats = db.execute(
                text("select count(1) from funded_table_seats where table_id='lifecycle'")
            ).scalar_one()
        assert (status, wallets, seats) == ("closed", 400, 0)

    asyncio.run(scenario())
    service.close()
