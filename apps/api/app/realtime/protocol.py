"""Strict version-1 JSON transport contract for local multiplayer."""

from dataclasses import asdict
from typing import Annotated, Literal, TypeAlias
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, TypeAdapter, ValidationError

from app.poker import ActionKind, HandId, PlayerAction
from app.table_actor import (
    BetweenHandsCommand,
    CallerContext,
    CommandOutcome,
    PlayerActionCommand,
    StartHandCommand,
    TableSnapshot,
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartPayload(_StrictModel):
    dealer_seat: StrictInt
    small_blind: StrictInt
    big_blind: StrictInt


class ActionPayload(_StrictModel):
    hand_id: str
    hand_sequence: StrictInt
    kind: ActionKind
    amount: StrictInt | None = None


class EmptyPayload(_StrictModel):
    pass


class StartMessage(_StrictModel):
    version: Literal[1]
    type: Literal["table.start_hand"]
    command_id: UUID
    expected_revision: StrictInt
    payload: StartPayload


class ActionMessage(_StrictModel):
    version: Literal[1]
    type: Literal["table.action"]
    command_id: UUID
    expected_revision: StrictInt
    payload: ActionPayload


class AdvanceMessage(_StrictModel):
    version: Literal[1]
    type: Literal["table.advance_hand"]
    command_id: UUID
    expected_revision: StrictInt
    payload: EmptyPayload


class SnapshotRequest(_StrictModel):
    version: Literal[1]
    type: Literal["table.snapshot.request"]
    payload: EmptyPayload


ClientMessage: TypeAlias = Annotated[
    StartMessage | ActionMessage | AdvanceMessage | SnapshotRequest,
    Field(discriminator="type"),
]
_ADAPTER: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


class ProtocolError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def parse_message(data: object) -> ClientMessage:
    try:
        return _ADAPTER.validate_python(data)
    except ValidationError as error:
        errors = error.errors()
        if any(item.get("loc", ())[-1:] == ("version",) for item in errors):
            raise ProtocolError("unsupported_version") from None
        if any("union_tag" in str(item.get("type")) for item in errors):
            raise ProtocolError("unknown_message_type") from None
        raise ProtocolError("invalid_message") from None


def to_command(
    table_id: str, caller: CallerContext, message: ClientMessage
) -> StartHandCommand | PlayerActionCommand | BetweenHandsCommand | None:
    if isinstance(message, SnapshotRequest):
        return None
    if isinstance(message, StartMessage):
        return StartHandCommand(
            table_id,
            message.command_id,
            caller,
            message.expected_revision,
            message.payload.dealer_seat,
            message.payload.small_blind,
            message.payload.big_blind,
        )
    if isinstance(message, AdvanceMessage):
        return BetweenHandsCommand(table_id, message.command_id, caller, message.expected_revision)
    if caller.player_id is None:
        raise ProtocolError("unauthorized")
    return PlayerActionCommand(
        table_id,
        message.command_id,
        caller,
        message.expected_revision,
        caller.player_id,
        HandId(message.payload.hand_id),
        message.payload.hand_sequence,
        PlayerAction(message.payload.kind, message.payload.amount),
    )


def ack_frame(command_id: UUID, outcome: CommandOutcome) -> dict[str, object]:
    return {
        "version": 1,
        "type": "command.ack",
        "command_id": str(command_id),
        "payload": {
            "accepted": outcome.accepted,
            "code": outcome.code.value,
            "revision": outcome.revision,
            "resync_required": outcome.resync_required,
            "message": outcome.message,
        },
    }


def snapshot_frame(snapshot: TableSnapshot, *, can_manage_hands: bool = False) -> dict[str, object]:
    return {
        "version": 1,
        "type": "table.snapshot",
        "payload": {
            "revision": snapshot.revision,
            "action_deadline": (
                None
                if snapshot.deadline is None
                else {
                    "token": str(snapshot.deadline.token),
                    "expires_at": snapshot.deadline.expires_at.isoformat(),
                    "player_id": snapshot.deadline.player_id,
                }
            ),
            "table": asdict(snapshot.projection),
            "capabilities": {
                "can_start_hand": can_manage_hands
                and snapshot.projection.active_hand is None
                and snapshot.projection.completed_hand is None,
                "can_advance_hand": can_manage_hands
                and snapshot.projection.completed_hand is not None,
            },
        },
    }


def error_frame(code: str) -> dict[str, object]:
    return {"version": 1, "type": "protocol.error", "payload": {"code": code}}
