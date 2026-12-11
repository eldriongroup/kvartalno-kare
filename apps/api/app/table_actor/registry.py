"""Single-process table actor ownership registry."""

import asyncio

from app.poker import TableState

from .actor import TableActor
from .model import TableId
from .store import TableCommandStore


class DuplicateTableOwnerError(RuntimeError):
    pass


class TableActorRegistry:
    def __init__(self, store: TableCommandStore) -> None:
        self._store = store
        self._actors: dict[TableId, TableActor] = {}
        self._lock = asyncio.Lock()

    async def create(
        self, table_id: TableId, initial_state: TableState, **kwargs: object
    ) -> TableActor:
        async with self._lock:
            if table_id in self._actors:
                raise DuplicateTableOwnerError("table already has a live actor")
            actor = await TableActor.create(
                table_id, self._store, initial_state, **kwargs
            )
            await actor.start()
            self._actors[table_id] = actor
            return actor

    async def remove(self, table_id: TableId, *, drain: bool = True) -> None:
        async with self._lock:
            actor = self._actors.pop(table_id, None)
        if actor is not None:
            await actor.stop(drain=drain)

    async def close(self) -> None:
        async with self._lock:
            actors = tuple(self._actors.values())
            self._actors.clear()
        await asyncio.gather(*(actor.stop() for actor in actors))
