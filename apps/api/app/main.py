import asyncio
import json
import os
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from time import monotonic
from typing import Literal

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.auth import AuthError, AuthService
from app.auth.api import AuthSettings, create_auth_router
from app.lobby import create_lobby_router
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
    environment = os.getenv("APP_ENV", "development")
    enabled_value = os.getenv("POKER_MULTIPLAYER_ENABLED")
    enabled = (
        enabled_value == "1"
        if enabled_value is not None
        else os.getenv("POKER_LOCAL_MULTIPLAYER_ENABLED", "0") == "1"
    )
    database_url = os.getenv("DATABASE_URL")
    if environment == "production" and (not enabled or not database_url):
        raise RuntimeError("production requires multiplayer and durable PostgreSQL")
    origin_default = (
        "" if environment == "production" else ("http://127.0.0.1:4200,http://localhost:4200")
    )
    origins = tuple(
        item.strip()
        for item in os.getenv(
            "POKER_LOCAL_ALLOWED_ORIGINS",
            origin_default,
        ).split(",")
        if item.strip()
    )
    return MultiplayerSettings(
        enabled=enabled,
        environment=environment,
        allowed_origins=origins,
        database_url=database_url,
        disconnect_grace_seconds=float(os.getenv("POKER_DISCONNECT_GRACE_SECONDS", "120")),
        action_timeout_seconds=float(os.getenv("POKER_ACTION_TIMEOUT_SECONDS", "30")),
    )


def create_app(
    settings: MultiplayerSettings | None = None,
    *,
    deterministic_tests: bool = False,
    auth_settings: AuthSettings | None = None,
) -> FastAPI:
    actual_settings = settings or _settings_from_environment()
    actual_auth = auth_settings
    if actual_auth is None and os.getenv("DATABASE_URL"):
        auth_origin_default = (
            "" if actual_settings.environment == "production" else "http://localhost:4200"
        )
        actual_auth = AuthSettings(
            database_url=os.environ["DATABASE_URL"],
            allowed_origins=tuple(
                value.strip()
                for value in os.getenv("AUTH_ALLOWED_ORIGINS", auth_origin_default).split(",")
                if value.strip()
            ),
            session_ttl_seconds=int(os.getenv("AUTH_SESSION_TTL_SECONDS", "3600")),
            invitation_ttl_seconds=int(os.getenv("AUTH_INVITATION_TTL_SECONDS", "86400")),
            minimum_buy_in=int(os.getenv("POKER_MINIMUM_BUY_IN", "20")),
            maximum_buy_in=int(os.getenv("POKER_MAXIMUM_BUY_IN", "100")),
        )
    if actual_settings.environment == "production" and (
        actual_auth is None
        or not actual_settings.allowed_origins
        or not actual_auth.allowed_origins
    ):
        raise RuntimeError("production requires exact authentication and WebSocket origins")

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        runtime = (
            LocalMultiplayerRuntime.deterministic_for_tests(actual_settings)
            if deterministic_tests
            else LocalMultiplayerRuntime(actual_settings)
        )
        application.state.multiplayer = runtime
        auth = None
        if actual_auth is not None:
            auth = AuthService(
                actual_auth.database_url,
                session_ttl=actual_auth.session_ttl_seconds,
                invite_ttl=actual_auth.invitation_ttl_seconds,
            )
            application.state.auth = auth
            runtime.hub.set_session_validator(auth.session_is_valid)
        await runtime.start()
        try:
            yield
        finally:
            await runtime.close()
            if auth is not None:
                auth.close()

    application = FastAPI(title="Kvartalno Kare API", version="0.1.0", lifespan=lifespan)
    if actual_auth is not None:
        if any(
            not origin.startswith("https://")
            and not origin.startswith("http://localhost")
            and not origin.startswith("http://127.0.0.1")
            for origin in actual_auth.allowed_origins
        ):
            raise RuntimeError("non-loopback authentication origins require HTTPS")
        application.add_middleware(
            CORSMiddleware,
            allow_origins=list(actual_auth.allowed_origins),
            allow_credentials=False,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
        )
        application.include_router(create_auth_router(actual_auth))
        application.include_router(
            create_lobby_router(actual_auth.database_url, actual_settings.demo_table_id)
        )

        @application.middleware("http")
        async def require_secure_auth(
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            client_host = request.client.host if request.client else ""
            forwarded = request.headers.get("x-forwarded-proto", request.url.scheme)
            if (
                request.url.path.startswith("/auth/")
                and client_host not in ("127.0.0.1", "::1", "localhost", "testclient")
                and forwarded != "https"
            ):
                return Response(status_code=400)
            return await call_next(request)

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
        grant = None if ticket is None else await runtime.consume_ticket_grant(table_id, ticket)
        caller = None if grant is None else grant.caller
        if grant is not None and grant.session_id is not None:
            assert caller is not None
            auth: AuthService | None = getattr(websocket.app.state, "auth", None)
            membership = None
            if auth is not None:
                try:
                    identity = auth.identity_for_session(grant.session_id)
                    membership = auth.membership(identity, table_id)
                except AuthError:
                    pass
            if membership is None or membership.player_id != caller.player_id:
                caller = None
        if caller is None or runtime.actor is None:
            await websocket.close(code=4401)
            return

        await websocket.accept()
        connection: LiveConnection = await runtime.hub.register(
            table_id,
            websocket,
            caller,
            None if grant is None else grant.session_id,
        )
        await runtime.player_connected(caller.actor_id)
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
                if grant is not None and grant.session_id is not None:
                    auth_service: AuthService | None = getattr(websocket.app.state, "auth", None)
                    membership = None
                    if auth_service is not None:
                        try:
                            identity = auth_service.identity_for_session(grant.session_id)
                            membership = auth_service.membership(identity, table_id)
                        except AuthError:
                            pass
                    if membership is None or membership.player_id != caller.player_id:
                        await websocket.close(code=4401)
                        return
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
            await runtime.player_disconnected(caller.actor_id)

    return application


app = create_app()
