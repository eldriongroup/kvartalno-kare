import asyncio
import os
import re
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, text

from app.auth.service import AuthService
from app.poker import HandId, PlayerId, SeatedPlayer, TableState, standard_deck, start_hand
from app.table_actor import (
    CallerContext,
    FundingCommand,
    FundingKind,
    LobbyCommand,
    LobbyKind,
    PostgreSQLTableCommandStore,
    TableActor,
)
from app.table_actor.model import CommandOutcome, CommitRequest, OutcomeCode, StoredTable

DATABASE_URL = os.getenv("FEATURE006_TEST_DATABASE_URL")
TEST_SCHEMA = os.getenv("FEATURE006_TEST_SCHEMA")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL
    or not TEST_SCHEMA
    or re.fullmatch(r"feature006_test_[0-9a-f]{16}", TEST_SCHEMA) is None,
    reason="verified isolated Feature 006 PostgreSQL schema required",
)


def isolated_service() -> AuthService:
    assert DATABASE_URL and TEST_SCHEMA
    service = AuthService(DATABASE_URL)

    @event.listens_for(service.engine, "checkout")
    def search_path(connection: object, _: object, __: object) -> None:
        cursor = connection.cursor()  # type: ignore[attr-defined]
        try:
            cursor.execute(f'SET search_path TO "{TEST_SCHEMA}"')
        finally:
            cursor.close()

    return service


def isolate_store(store: PostgreSQLTableCommandStore) -> None:
    assert TEST_SCHEMA

    @event.listens_for(store.engine, "checkout")
    def search_path(connection: object, _: object, __: object) -> None:
        cursor = connection.cursor()  # type: ignore[attr-defined]
        try:
            cursor.execute(f'SET search_path TO "{TEST_SCHEMA}"')
        finally:
            cursor.close()


def test_concurrent_credit_and_restart_persistence() -> None:
    service = isolated_service()
    service.bootstrap_admin("admin", "correct horse battery")
    _, admin = service.login("admin", "correct horse battery")
    account = service.redeem_signup(
        service.create_invitation(admin), "player", "another safe passphrase", None
    )

    def credit(operation: str) -> int:
        return service.admin_credit(
            admin,
            account_id=account.id,
            amount=100,
            reason="concurrency test",
            operation_id=operation,
        ).balance

    operations = (str(uuid4()), str(uuid4()))
    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(credit, operations))
    repeated_operation = str(uuid4())
    with ThreadPoolExecutor(max_workers=2) as executor:
        repeated = list(executor.map(credit, (repeated_operation, repeated_operation)))
    assert repeated == [300, 300]
    service.close()

    restarted = isolated_service()
    _, player = restarted.login("player", "another safe passphrase")
    assert restarted.wallet_balance(player) == 300
    restarted.close()


def test_actor_store_uses_private_schema_and_is_restartable() -> None:
    assert DATABASE_URL and TEST_SCHEMA
    store = PostgreSQLTableCommandStore(DATABASE_URL)

    @event.listens_for(store.engine, "checkout")
    def search_path(connection: object, _: object, __: object) -> None:
        cursor = connection.cursor()  # type: ignore[attr-defined]
        try:
            cursor.execute(f'SET search_path TO "{TEST_SCHEMA}"')
        finally:
            cursor.close()

    with store.engine.connect() as connection:
        assert connection.execute(text("select current_schema() ")).scalar_one() == TEST_SCHEMA
    state = start_hand(
        TableState((SeatedPlayer(PlayerId("a"), 1, 100), SeatedPlayer(PlayerId("b"), 2, 100))),
        hand_id=HandId("restart"),
        hand_sequence=1,
        dealer_seat=1,
        small_blind=1,
        big_blind=2,
        ordered_deck=standard_deck(),
    )
    asyncio.run(store.initialize("restart-table", StoredTable(state, 0)))
    command_id = uuid4()
    outcome = CommandOutcome(True, OutcomeCode.ACCEPTED, 1)
    request = CommitRequest(
        table_id="restart-table",
        key=("actor", command_id),
        fingerprint="fingerprint",
        outcome=outcome,
        base_revision=0,
        new_revision=1,
        state=state,
        event_type="test",
    )
    asyncio.run(store.commit(request))
    restarted = PostgreSQLTableCommandStore(DATABASE_URL)
    event.listen(restarted.engine, "checkout", search_path)
    loaded = asyncio.run(restarted.load("restart-table"))
    duplicate = asyncio.run(restarted.lookup(("actor", command_id)))
    assert loaded == StoredTable(state, 1)
    assert duplicate is not None and duplicate.outcome == outcome
    assert loaded.state.active_hand is not None
    assert state.active_hand is not None
    assert loaded.state.active_hand.remaining_deck == state.active_hand.remaining_deck
    restarted.close()
    store.close()


def test_actor_funding_is_atomic_idempotent_and_recoverable() -> None:
    assert DATABASE_URL
    service = isolated_service()
    service.bootstrap_admin("funding_admin", "correct horse battery")
    _, admin = service.login("funding_admin", "correct horse battery")
    account = service.redeem_signup(
        service.create_invitation(admin), "funded_player", "another safe passphrase", None
    )
    _, player = service.login("funded_player", "another safe passphrase")
    service.seat_account("funded_player", "atomic", "funded-player", 1)
    service.admin_credit(
        admin,
        account_id=account.id,
        amount=200,
        reason="atomic funding test",
        operation_id=str(uuid4()),
    )

    async def scenario() -> None:
        store = PostgreSQLTableCommandStore(DATABASE_URL)
        isolate_store(store)
        actor = await TableActor.create("atomic", store, TableState(()))
        await actor.start()
        caller = CallerContext(account.id, PlayerId("funded-player"))
        opened = await actor.submit(
            LobbyCommand(
                "atomic",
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

        def command(
            kind: FundingKind,
            revision: int,
            amount: int | None,
            operation_id: UUID | None = None,
        ) -> FundingCommand:
            return FundingCommand(
                "atomic",
                operation_id if operation_id is not None else uuid4(),
                caller,
                revision,
                kind,
                account.id,
                PlayerId("funded-player"),
                1,
                amount,
                20,
                100,
            )

        buy_id = uuid4()
        bought = await actor.submit(command(FundingKind.BUY_IN, 1, 20, buy_id))
        assert bought.accepted, bought
        assert (bought.accepted, bought.revision, bought.wallet_balance, bought.stack) == (
            True,
            2,
            180,
            20,
        )
        replay = await actor.submit(command(FundingKind.BUY_IN, 1, 20, buy_id))
        assert replay == bought
        topped = await actor.submit(command(FundingKind.TOP_UP, 2, 30))
        assert (topped.wallet_balance, topped.stack, topped.revision) == (150, 50, 3)
        cashed = await actor.submit(command(FundingKind.CASH_OUT, 3, None))
        assert (cashed.wallet_balance, cashed.stack, cashed.revision) == (200, 0, 4)
        await actor.stop()

        with service.engine.connect() as db:
            assert (
                db.execute(
                    text("select wallet_balance from auth_accounts where id=:id"),
                    {"id": account.id},
                ).scalar_one()
                == 200
            )
            assert (
                db.execute(
                    text("select count(id) from funded_table_seats where table_id='atomic'")
                ).scalar_one()
                == 0
            )
            assert (
                db.execute(
                    text("select revision from poker_tables where table_id='atomic'")
                ).scalar_one()
                == 4
            )
            assert (
                db.execute(
                    text("select count(id) from wallet_ledger where account_id=:id"),
                    {"id": account.id},
                ).scalar_one()
                == 4
            )  # grant + buy-in + top-up + cash-out

        # Re-authorize the seat, then inject a definite failure: every row must roll back.
        service.seat_account("funded_player", "atomic", "funded-player", 1)
        failed_store = PostgreSQLTableCommandStore(DATABASE_URL)
        isolate_store(failed_store)
        failed_actor = await TableActor.create("atomic", failed_store, TableState(()))
        await failed_actor.start()
        failed_store.fail_before_commit = True
        failed = await failed_actor.submit(command(FundingKind.BUY_IN, 4, 20))
        assert failed.code is OutcomeCode.STORE_UNAVAILABLE
        await failed_actor.stop(drain=False)
        with service.engine.connect() as db:
            assert (
                db.execute(
                    text("select wallet_balance from auth_accounts where id=:id"),
                    {"id": account.id},
                ).scalar_one()
                == 200
            )
            assert (
                db.execute(
                    text("select count(id) from funded_table_seats where table_id='atomic'")
                ).scalar_one()
                == 0
            )
            assert (
                db.execute(
                    text("select revision from poker_tables where table_id='atomic'")
                ).scalar_one()
                == 4
            )

        # Commit succeeds but acknowledgement is ambiguous; restart recovers and retry is stable.
        ambiguous_store = PostgreSQLTableCommandStore(DATABASE_URL)
        isolate_store(ambiguous_store)
        ambiguous_actor = await TableActor.create("atomic", ambiguous_store, TableState(()))
        await ambiguous_actor.start()
        ambiguous_id = uuid4()
        ambiguous_store.ambiguous_after_commit = True
        uncertain = await ambiguous_actor.submit(command(FundingKind.BUY_IN, 4, 20, ambiguous_id))
        assert uncertain.code is OutcomeCode.STORE_UNAVAILABLE
        await ambiguous_actor.stop(drain=False)

        recovered_store = PostgreSQLTableCommandStore(DATABASE_URL)
        isolate_store(recovered_store)
        recovered = await TableActor.create("atomic", recovered_store, TableState(()))
        await recovered.start()
        duplicate = await recovered.submit(command(FundingKind.BUY_IN, 4, 20, ambiguous_id))
        assert (
            duplicate.accepted,
            duplicate.revision,
            duplicate.wallet_balance,
            duplicate.stack,
        ) == (
            True,
            5,
            180,
            20,
        )
        first = command(FundingKind.TOP_UP, 5, 10)
        second = command(FundingKind.TOP_UP, 5, 10)
        outcomes = await asyncio.gather(recovered.submit(first), recovered.submit(second))
        assert sorted(item.code.value for item in outcomes) == ["accepted", "stale_revision"]
        await recovered.stop()
        with service.engine.connect() as db:
            wallet = db.execute(
                text("select wallet_balance from auth_accounts where id=:id"), {"id": account.id}
            ).scalar_one()
            stack = db.execute(
                text("select stack from funded_table_seats where table_id='atomic'")
            ).scalar_one()
            assert (wallet, stack, wallet + stack) == (170, 30, 200)
        store.close()
        failed_store.close()
        ambiguous_store.close()
        recovered_store.close()

    asyncio.run(scenario())
    service.close()
