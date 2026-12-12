"""Persistence boundary and local-only atomic in-memory implementation."""

import asyncio
from typing import Protocol

from .model import (
    CommandOutcome,
    CommitRequest,
    IdempotencyKey,
    StoredCommand,
    StoredTable,
    TableId,
)


class StoreError(RuntimeError):
    """Base error for a commit whose safe outcome cannot be adopted in memory."""


class StoreConflictError(StoreError):
    """The durable revision or command identity conflicts with the request."""


class StoreCommitError(StoreError):
    """The commit definitely failed before becoming durable."""


class StoreAmbiguousError(StoreError):
    """The caller cannot know whether the commit became durable."""


class TableCommandStore(Protocol):
    async def load(self, table_id: TableId) -> StoredTable | None: ...

    async def lookup(self, key: IdempotencyKey) -> StoredCommand | None: ...

    async def initialize(self, table_id: TableId, table: StoredTable) -> None: ...

    async def commit(self, request: CommitRequest) -> CommandOutcome: ...


class InMemoryTableCommandStore:
    """Atomic local/test adapter; never a production durability implementation."""

    def __init__(self) -> None:
        self._tables: dict[TableId, StoredTable] = {}
        self._commands: dict[IdempotencyKey, StoredCommand] = {}
        self._lock = asyncio.Lock()
        self.fail_next_commit = False
        self.ambiguous_next_commit = False
        self.commit_log: list[CommitRequest] = []

    async def load(self, table_id: TableId) -> StoredTable | None:
        async with self._lock:
            return self._tables.get(table_id)

    async def lookup(self, key: IdempotencyKey) -> StoredCommand | None:
        async with self._lock:
            return self._commands.get(key)

    async def initialize(self, table_id: TableId, table: StoredTable) -> None:
        async with self._lock:
            existing = self._tables.get(table_id)
            if existing is not None and existing != table:
                raise StoreConflictError("table is already initialized")
            self._tables.setdefault(table_id, table)

    async def commit(self, request: CommitRequest) -> CommandOutcome:
        async with self._lock:
            if self.fail_next_commit:
                self.fail_next_commit = False
                raise StoreCommitError("injected commit failure")
            current = self._tables.get(request.table_id)
            if current is None or current.revision != request.base_revision:
                raise StoreConflictError("base revision does not match durable state")
            existing = self._commands.get(request.key)
            if existing is not None:
                if existing.fingerprint != request.fingerprint:
                    raise StoreConflictError("command identity already has another fingerprint")
                return existing.outcome
            if request.new_revision not in (
                request.base_revision,
                request.base_revision + 1,
            ):
                raise StoreConflictError("new revision is not valid for this commit")
            self._tables[request.table_id] = StoredTable(
                request.state, request.new_revision, request.deadline
            )
            self._commands[request.key] = StoredCommand(
                request.key, request.fingerprint, request.outcome
            )
            self.commit_log.append(request)
            if self.ambiguous_next_commit:
                self.ambiguous_next_commit = False
                raise StoreAmbiguousError("injected ambiguous commit after durability")
            return request.outcome
