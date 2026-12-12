"""PostgreSQL adapter for durable table actor state and idempotency."""

# SQL statements retain readable one-line column lists.
# ruff: noqa: E501

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.auth.service import normalize_database_url
from app.poker import TableState

from .codec import SCHEMA_VERSION, decode_outcome, decode_table, encode
from .model import (
    CommandOutcome,
    CommitRequest,
    FundingKind,
    IdempotencyKey,
    OutcomeCode,
    StoredCommand,
    StoredTable,
    TableId,
)
from .store import StoreAmbiguousError, StoreCommitError, StoreConflictError


class PostgreSQLTableCommandStore:
    def __init__(self, database_url: str) -> None:
        self.engine: Engine = create_engine(
            normalize_database_url(database_url), pool_pre_ping=True
        )
        self.fail_before_commit = False
        self.ambiguous_after_commit = False

    async def load(self, table_id: TableId) -> StoredTable | None:
        return await asyncio.to_thread(self._load, table_id)

    def _load(self, table_id: TableId) -> StoredTable | None:
        with self.engine.connect() as db:
            row = (
                db.execute(
                    text(
                        "SELECT revision, schema_version, state FROM poker_tables WHERE table_id=:id"
                    ),
                    {"id": table_id},
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        if row["schema_version"] != SCHEMA_VERSION:
            raise StoreCommitError("unsupported durable table schema")
        return StoredTable(decode_table(row["state"]), int(row["revision"]))

    async def lookup(self, key: IdempotencyKey) -> StoredCommand | None:
        return await asyncio.to_thread(self._lookup, key)

    def _lookup(self, key: IdempotencyKey) -> StoredCommand | None:
        actor_id, command_id = key
        with self.engine.connect() as db:
            row = (
                db.execute(
                    text(
                        "SELECT fingerprint, outcome FROM poker_commands WHERE actor_id=:actor AND command_id=:command"
                    ),
                    {"actor": actor_id, "command": str(command_id)},
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return StoredCommand(key, row["fingerprint"], decode_outcome(row["outcome"]))

    async def initialize(self, table_id: TableId, table: StoredTable) -> None:
        await asyncio.to_thread(self._initialize, table_id, table)

    def _initialize(self, table_id: TableId, table: StoredTable) -> None:
        payload = json.dumps(encode(table.state), separators=(",", ":"))
        try:
            with self.engine.begin() as db:
                result = db.execute(
                    text("""INSERT INTO poker_tables(table_id,revision,schema_version,state,updated_at)
                    VALUES (:id,:revision,:version,CAST(:state AS jsonb),:now)
                    ON CONFLICT (table_id) DO NOTHING"""),
                    {
                        "id": table_id,
                        "revision": table.revision,
                        "version": SCHEMA_VERSION,
                        "state": payload,
                        "now": datetime.now(UTC),
                    },
                )
                if result.rowcount == 0:
                    existing = (
                        db.execute(
                            text("SELECT revision,state FROM poker_tables WHERE table_id=:id"),
                            {"id": table_id},
                        )
                        .mappings()
                        .one()
                    )
                    if (
                        int(existing["revision"]) != table.revision
                        or decode_table(existing["state"]) != table.state
                    ):
                        raise StoreConflictError("table is already initialized differently")
        except StoreConflictError:
            raise
        except DBAPIError as error:
            raise StoreCommitError("table initialization failed") from error

    async def commit(self, request: CommitRequest) -> CommandOutcome:
        return await asyncio.to_thread(self._commit, request)

    def _commit(self, request: CommitRequest) -> CommandOutcome:
        actor_id, command_id = request.key
        committed: CommandOutcome | None = None
        try:
            with self.engine.begin() as db:
                duplicate = (
                    db.execute(
                        text(
                            "SELECT fingerprint,outcome FROM poker_commands "
                            "WHERE actor_id=:actor AND command_id=:command"
                        ),
                        {"actor": actor_id, "command": str(command_id)},
                    )
                    .mappings()
                    .one_or_none()
                )
                if duplicate is not None:
                    if duplicate["fingerprint"] != request.fingerprint:
                        raise StoreConflictError("command identity already has another fingerprint")
                    return decode_outcome(duplicate["outcome"])
                durable_revision = db.execute(
                    text("SELECT revision FROM poker_tables WHERE table_id=:id FOR UPDATE"),
                    {"id": request.table_id},
                ).scalar_one_or_none()
                if durable_revision != request.base_revision:
                    raise StoreConflictError("base revision does not match durable state")
                committed = request.outcome
                if request.funding is not None:
                    committed = self._apply_funding(db, request)
                committed_state = (
                    request.state if committed.accepted else self._load_locked(db, request.table_id)
                )
                committed_revision = (
                    request.new_revision if committed.accepted else request.base_revision
                )
                updated = db.execute(
                    text("""UPDATE poker_tables SET revision=:new_revision,
                    state=CAST(:state AS jsonb), updated_at=:now
                    WHERE table_id=:table_id AND revision=:base_revision"""),
                    {
                        "new_revision": committed_revision,
                        "state": json.dumps(encode(committed_state), separators=(",", ":")),
                        "now": datetime.now(UTC),
                        "table_id": request.table_id,
                        "base_revision": request.base_revision,
                    },
                )
                if updated.rowcount != 1:
                    raise StoreConflictError("base revision does not match durable state")
                if request.funding is None:
                    for seat in request.state.seats:
                        db.execute(
                            text(
                                "UPDATE funded_table_seats SET stack=:stack "
                                "WHERE table_id=:table_id AND player_id=:player_id"
                            ),
                            {
                                "stack": seat.stack,
                                "table_id": request.table_id,
                                "player_id": seat.player_id,
                            },
                        )
                if self.fail_before_commit:
                    self.fail_before_commit = False
                    raise StoreCommitError("injected failure before commit")
                db.execute(
                    text("""INSERT INTO poker_commands(actor_id,command_id,table_id,fingerprint,outcome,event_type,created_at)
                    VALUES (:actor,:command,:table,:fingerprint,CAST(:outcome AS jsonb),:event,:now)"""),
                    {
                        "actor": actor_id,
                        "command": str(command_id),
                        "table": request.table_id,
                        "fingerprint": request.fingerprint,
                        "outcome": json.dumps(encode(committed), separators=(",", ":")),
                        "event": request.event_type,
                        "now": datetime.now(UTC),
                    },
                )
        except StoreConflictError:
            raise
        except IntegrityError as error:
            raise StoreConflictError("durable command conflict") from error
        except DBAPIError as error:
            if error.connection_invalidated:
                raise StoreAmbiguousError("database connection lost during commit") from error
            raise StoreCommitError("durable commit failed") from error
        assert committed is not None
        if self.ambiguous_after_commit:
            self.ambiguous_after_commit = False
            raise StoreAmbiguousError("injected ambiguity after commit")
        return committed

    @staticmethod
    def _load_locked(db: Connection, table_id: str) -> TableState:
        row = db.execute(
            text("SELECT state FROM poker_tables WHERE table_id=:id"), {"id": table_id}
        ).scalar_one()
        return decode_table(row)

    @staticmethod
    def _apply_funding(db: Connection, request: CommitRequest) -> CommandOutcome:
        command = request.funding
        assert command is not None
        account = db.execute(
            text("SELECT wallet_balance FROM auth_accounts WHERE id=:id FOR UPDATE"),
            {"id": command.account_id},
        ).scalar_one_or_none()
        if account is None:
            return replace(
                request.outcome,
                accepted=False,
                code=OutcomeCode.DOMAIN_REJECTED,
                revision=request.base_revision,
                message="account_not_found",
            )
        membership = (
            db.execute(
                text(
                    "SELECT player_id,seat FROM auth_table_memberships WHERE table_id=:table AND account_id=:account FOR UPDATE"
                ),
                {"table": request.table_id, "account": command.account_id},
            )
            .mappings()
            .one_or_none()
        )
        funded = (
            db.execute(
                text(
                    "SELECT id,stack FROM funded_table_seats WHERE table_id=:table AND account_id=:account FOR UPDATE"
                ),
                {"table": request.table_id, "account": command.account_id},
            )
            .mappings()
            .one_or_none()
        )
        current_stack = 0 if funded is None else int(funded["stack"])

        def rejected(message: str) -> CommandOutcome:
            return replace(
                request.outcome,
                accepted=False,
                code=OutcomeCode.DOMAIN_REJECTED,
                revision=request.base_revision,
                message=message,
                wallet_balance=int(account),
                stack=current_stack,
            )

        if (
            membership is None
            or membership["player_id"] != command.player_id
            or membership["seat"] != command.seat
        ):
            return rejected("not_seated")
        amount: int
        new_stack: int
        new_wallet: int
        if command.kind is FundingKind.BUY_IN:
            if funded is not None or command.amount is None:
                return rejected("already_bought_in")
            amount = command.amount
            if int(account) < amount:
                return rejected("insufficient_funds")
            new_stack, new_wallet = amount, int(account) - amount
            db.execute(
                text(
                    "INSERT INTO funded_table_seats(id,table_id,account_id,player_id,seat,stack) VALUES (:id,:table,:account,:player,:seat,:stack)"
                ),
                {
                    "id": str(uuid4()),
                    "table": request.table_id,
                    "account": command.account_id,
                    "player": command.player_id,
                    "seat": command.seat,
                    "stack": new_stack,
                },
            )
        elif command.kind is FundingKind.TOP_UP:
            if funded is None or command.amount is None:
                return rejected("not_seated")
            amount = command.amount
            if int(account) < amount:
                return rejected("insufficient_funds")
            new_stack, new_wallet = current_stack + amount, int(account) - amount
            db.execute(
                text("UPDATE funded_table_seats SET stack=:stack WHERE id=:id"),
                {"stack": new_stack, "id": funded["id"]},
            )
        else:
            if funded is None:
                return rejected("not_seated")
            amount = current_stack
            if int(account) > 2**63 - 1 - amount:
                return rejected("balance_overflow")
            new_stack, new_wallet = 0, int(account) + amount
            db.execute(text("DELETE FROM funded_table_seats WHERE id=:id"), {"id": funded["id"]})
            db.execute(
                text(
                    "DELETE FROM auth_table_memberships WHERE table_id=:table AND account_id=:account"
                ),
                {"table": request.table_id, "account": command.account_id},
            )
        proposed = next(
            (seat for seat in request.state.seats if seat.player_id == command.player_id), None
        )
        if (new_stack == 0 and proposed is not None) or (
            new_stack > 0 and (proposed is None or proposed.stack != new_stack)
        ):
            raise StoreConflictError("funding state does not match accounting result")
        db.execute(
            text("UPDATE auth_accounts SET wallet_balance=:balance WHERE id=:id"),
            {"balance": new_wallet, "id": command.account_id},
        )
        operation_id = str(command.command_id)
        db.execute(
            text(
                "INSERT INTO wallet_operations(id,actor_id,operation_id,fingerprint,wallet_balance,stack,created_at) VALUES (:id,:actor,:operation,:fingerprint,:wallet,:stack,:now)"
            ),
            {
                "id": str(uuid4()),
                "actor": command.account_id,
                "operation": operation_id,
                "fingerprint": request.fingerprint,
                "wallet": new_wallet,
                "stack": new_stack,
                "now": datetime.now(UTC),
            },
        )
        if amount > 0:
            db.execute(
                text(
                    "INSERT INTO wallet_ledger(id,actor_id,account_id,operation_id,fingerprint,operation_type,amount,balance_after,table_id,linked_movement_id,reason,created_at) VALUES (:id,:actor,:account,:operation,:fingerprint,:kind,:amount,:balance,:table,:linked,NULL,:now)"
                ),
                {
                    "id": str(uuid4()),
                    "actor": command.account_id,
                    "account": command.account_id,
                    "operation": operation_id,
                    "fingerprint": request.fingerprint,
                    "kind": command.kind.value,
                    "amount": amount,
                    "balance": new_wallet,
                    "table": request.table_id,
                    "linked": operation_id,
                    "now": datetime.now(UTC),
                },
            )
        return replace(request.outcome, wallet_balance=new_wallet, stack=new_stack)

    def close(self) -> None:
        self.engine.dispose()
