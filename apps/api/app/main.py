import asyncio
import json
import os
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import monotonic
from typing import Literal

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from app.realtime.hub import LiveConnection
from app.realtime.protocol import (
    ProtocolError,
    SnapshotRequest,
    ack_frame,
    error_frame,
    parse_message,
    snapshot_frame,
    to_command,
)
from app.realtime.runtime import LocalMultiplayerRuntime, MultiplayerSettings


class HealthResponse(BaseModel):
    status: Literal["ok"]


class ConnectionReady(BaseModel):
    version: Literal[1] = 1
    type: Literal["connection.ready"] = "connection.ready"
    payload: dict[str, object] = Field(default_factory=dict)


def _settings_from_environment() -> MultiplayerSettings:
    enabled = os.getenv("POKER_LOCAL_MULTIPLAYER_ENABLED", "0") == "1"
    environment = os.getenv("APP_ENV", "development")
    origins = tuple(
        item.strip()
        for item in os.getenv(
            "POKER_LOCAL_ALLOWED_ORIGINS",
            "http://127.0.0.1:4200,http://localhost:4200",
        ).split(",")
        if item.strip()
    )
    return MultiplayerSettings(enabled=enabled, environment=environment, allowed_origins=origins)


def create_app(
    settings: MultiplayerSettings | None = None,
    *,
    deterministic_tests: bool = False,
) -> FastAPI:
    actual_settings = settings or _settings_from_environment()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        runtime = (
            LocalMultiplayerRuntime.deterministic_for_tests(actual_settings)
            if deterministic_tests
            else LocalMultiplayerRuntime(actual_settings)
        )
        application.state.multiplayer = runtime
        await runtime.start()
        try:
            yield
        finally:
            await runtime.close()

    application = FastAPI(title="Kvartalno Kare API", version="0.1.0", lifespan=lifespan)

    @application.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(status="ok")

    @application.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_json(ConnectionReady().model_dump())
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            return

    @application.websocket("/ws/tables/{table_id}")
    async def gameplay_websocket(websocket: WebSocket, table_id: str) -> None:
        runtime: LocalMultiplayerRuntime = websocket.app.state.multiplayer
        if not runtime.settings.enabled:
            await websocket.close(code=4404)
            return
        origin = websocket.headers.get("origin")
        if origin not in runtime.settings.allowed_origins:
            await websocket.close(code=4403)
            return
        ticket = websocket.query_params.get("ticket")
        caller = None if ticket is None else await runtime.consume_ticket(table_id, ticket)
        if caller is None or runtime.actor is None:
            await websocket.close(code=4401)
            return

        await websocket.accept()
        connection: LiveConnection = await runtime.hub.register(table_id, websocket, caller)
        initial = await runtime.actor.snapshot(viewer_id=caller.player_id)
        runtime.hub.enqueue_snapshot(
            connection,
            initial.revision,
            snapshot_frame(initial, can_manage_hands=caller.is_admin),
        )
        recent_commands: deque[float] = deque()
        try:
            while True:
                raw = await websocket.receive_text()
                if len(raw.encode("utf-8")) > runtime.settings.max_message_bytes:
                    runtime.hub.enqueue(connection, error_frame("message_too_large"))
                    try:
                        await asyncio.wait_for(connection.queue.join(), timeout=0.25)
                    except TimeoutError:
                        pass
                    await websocket.close(code=1009)
                    return
                now = monotonic()
                while recent_commands and recent_commands[0] <= now - 1:
                    recent_commands.popleft()
                if len(recent_commands) >= runtime.settings.commands_per_second:
                    runtime.hub.enqueue(connection, error_frame("rate_limited"))
                    continue
                recent_commands.append(now)
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    runtime.hub.enqueue(connection, error_frame("malformed_json"))
                    continue
                try:
                    message = parse_message(data)
                    if isinstance(message, SnapshotRequest):
                        snapshot = await runtime.actor.snapshot(viewer_id=caller.player_id)
                        runtime.hub.enqueue(
                            connection,
                            snapshot_frame(snapshot, can_manage_hands=caller.is_admin),
                        )
                        continue
                    command = to_command(table_id, caller, message)
                except ProtocolError as error:
                    runtime.hub.enqueue(connection, error_frame(error.code))
                    continue
                assert command is not None
                outcome = await runtime.actor.submit(command)
                if not runtime.hub.enqueue(connection, ack_frame(command.command_id, outcome)):
                    await websocket.close(code=1013)
                    return
        except WebSocketDisconnect:
            return
        finally:
            await runtime.hub.unregister(table_id, connection)

    return application


app = create_app()
