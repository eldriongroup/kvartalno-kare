"""Bounded per-connection WebSocket writers and viewer-specific snapshot fanout."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import WebSocket

from app.table_actor import CallerContext, TableActor

from .protocol import snapshot_frame


@dataclass(slots=True, eq=False)
class LiveConnection:
    websocket: WebSocket
    caller: CallerContext
    queue: asyncio.Queue[dict[str, object]]
    writer: asyncio.Task[None]
    latest_snapshot_revision: int = -1
    session_id: str | None = None


class ConnectionHub:
    def __init__(
        self,
        *,
        outbound_size: int = 32,
        send_timeout: float = 1.0,
        session_validator: Callable[[str], bool] | None = None,
    ) -> None:
        self._connections: dict[str, set[LiveConnection]] = {}
        self._outbound_size = outbound_size
        self._send_timeout = send_timeout
        self._session_validator = session_validator

    def set_session_validator(self, validator: Callable[[str], bool]) -> None:
        self._session_validator = validator

    async def register(
        self,
        table_id: str,
        websocket: WebSocket,
        caller: CallerContext,
        session_id: str | None = None,
    ) -> LiveConnection:
        queue: asyncio.Queue[dict[str, object]] = asyncio.Queue(self._outbound_size)
        placeholder = asyncio.current_task()
        assert placeholder is not None
        connection = LiveConnection(websocket, caller, queue, placeholder, session_id=session_id)
        connection.writer = asyncio.create_task(
            self._writer(table_id, connection), name=f"ws-writer:{table_id}:{caller.actor_id}"
        )
        self._connections.setdefault(table_id, set()).add(connection)
        return connection

    async def unregister(self, table_id: str, connection: LiveConnection) -> None:
        connections = self._connections.get(table_id)
        if connections is not None:
            connections.discard(connection)
            if not connections:
                self._connections.pop(table_id, None)
        if connection.writer is not asyncio.current_task():
            connection.writer.cancel()
            await asyncio.gather(connection.writer, return_exceptions=True)

    def enqueue(self, connection: LiveConnection, frame: dict[str, object]) -> bool:
        try:
            connection.queue.put_nowait(frame)
            return True
        except asyncio.QueueFull:
            connection.writer.cancel()
            return False

    def enqueue_snapshot(
        self, connection: LiveConnection, revision: int, frame: dict[str, object]
    ) -> bool:
        if revision <= connection.latest_snapshot_revision:
            return True
        connection.latest_snapshot_revision = revision
        return self.enqueue(connection, frame)

    async def broadcast_latest(self, table_id: str, actor: TableActor) -> None:
        for connection in tuple(self._connections.get(table_id, ())):
            if (
                connection.session_id is not None
                and self._session_validator is not None
                and not self._session_validator(connection.session_id)
            ):
                await self.unregister(table_id, connection)
                continue
            snapshot = await actor.snapshot(viewer_id=connection.caller.player_id)
            self.enqueue_snapshot(
                connection,
                snapshot.revision,
                snapshot_frame(snapshot, can_manage_hands=connection.caller.is_admin),
            )

    async def close(self) -> None:
        entries = [
            (table_id, connection)
            for table_id, connections in self._connections.items()
            for connection in tuple(connections)
        ]
        await asyncio.gather(
            *(self.unregister(table_id, connection) for table_id, connection in entries)
        )

    async def disconnect_actor(self, actor_id: str) -> None:
        entries = [
            (table_id, connection)
            for table_id, connections in self._connections.items()
            for connection in tuple(connections)
            if connection.caller.actor_id == actor_id
        ]
        await asyncio.gather(
            *(self.unregister(table_id, connection) for table_id, connection in entries)
        )

    def has_actor(self, table_id: str, actor_id: str) -> bool:
        return any(
            connection.caller.actor_id == actor_id
            for connection in self._connections.get(table_id, ())
        )

    async def _writer(self, table_id: str, connection: LiveConnection) -> None:
        try:
            while True:
                frame = await connection.queue.get()
                try:
                    await asyncio.wait_for(
                        connection.websocket.send_json(frame), self._send_timeout
                    )
                finally:
                    connection.queue.task_done()
        except Exception:
            return
        finally:
            connections = self._connections.get(table_id)
            if connections is not None:
                connections.discard(connection)
            try:
                await connection.websocket.close(code=1013)
            except Exception:
                pass
