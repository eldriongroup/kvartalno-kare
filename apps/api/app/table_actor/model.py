"""Typed command and safe outcome values for table command processing."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import TypeAlias
from uuid import UUID

from app.poker import HandId, PlayerAction, PlayerId, PublicTableState, SeatedPlayer, TableState

TableId = str
ActorId = str


@dataclass(frozen=True, slots=True)
class CallerContext:
    actor_id: ActorId
    player_id: PlayerId | None = None
    is_admin: bool = False


@dataclass(frozen=True, slots=True)
class StartHandCommand:
    table_id: TableId
    command_id: UUID
    caller: CallerContext
    expected_revision: int
    dealer_seat: int
    small_blind: int
    big_blind: int


@dataclass(frozen=True, slots=True)
class PlayerActionCommand:
    table_id: TableId
    command_id: UUID
    caller: CallerContext
    expected_revision: int
    player_id: PlayerId
    hand_id: HandId
    hand_sequence: int
    action: PlayerAction


@dataclass(frozen=True, slots=True)
class ActionDeadline:
    token: UUID
    expires_at: datetime
    hand_id: HandId
    hand_sequence: int
    player_id: PlayerId


@dataclass(frozen=True, slots=True)
class TimeoutCommand:
    table_id: TableId
    command_id: UUID
    caller: CallerContext
    expected_revision: int
    deadline: ActionDeadline


@dataclass(frozen=True, slots=True)
class BetweenHandsCommand:
    table_id: TableId
    command_id: UUID
    caller: CallerContext
    expected_revision: int


@dataclass(frozen=True, slots=True)
class SeatSyncCommand:
    table_id: TableId
    command_id: UUID
    caller: CallerContext
    expected_revision: int
    seats: tuple[SeatedPlayer, ...]


class FundingKind(str, Enum):
    BUY_IN = "buy_in"
    TOP_UP = "top_up"
    CASH_OUT = "cash_out"


@dataclass(frozen=True, slots=True)
class FundingCommand:
    table_id: TableId
    command_id: UUID
    caller: CallerContext
    expected_revision: int
    kind: FundingKind
    account_id: str
    player_id: PlayerId
    seat: int
    amount: int | None
    minimum_buy_in: int
    maximum_buy_in: int
    claim_seat: bool = False


class LobbyKind(str, Enum):
    OPEN = "open"
    CLOSE = "close"
    SIT_OUT = "sit_out"
    RETURN = "return"


@dataclass(frozen=True, slots=True)
class LobbyCommand:
    table_id: TableId
    command_id: UUID
    caller: CallerContext
    expected_revision: int
    kind: LobbyKind
    account_id: str | None = None
    small_blind: int | None = None
    big_blind: int | None = None
    minimum_buy_in: int | None = None
    maximum_buy_in: int | None = None
    capacity: int | None = None


TableCommand: TypeAlias = (
    StartHandCommand
    | PlayerActionCommand
    | TimeoutCommand
    | BetweenHandsCommand
    | SeatSyncCommand
    | FundingCommand
    | LobbyCommand
)


class OutcomeCode(str, Enum):
    ACCEPTED = "accepted"
    STALE_REVISION = "stale_revision"
    WRONG_TABLE = "wrong_table"
    UNAUTHORIZED = "unauthorized"
    COMMAND_ID_REUSED = "command_id_reused"
    DOMAIN_REJECTED = "domain_rejected"
    INVALID_COMMAND = "invalid_command"
    QUEUE_FULL = "queue_full"
    ACTOR_UNAVAILABLE = "actor_unavailable"
    STORE_UNAVAILABLE = "store_unavailable"


@dataclass(frozen=True, slots=True)
class CommandOutcome:
    accepted: bool
    code: OutcomeCode
    revision: int
    resync_required: bool = False
    message: str | None = None
    submission_sequence: int | None = None
    wallet_balance: int | None = None
    stack: int | None = None


@dataclass(frozen=True, slots=True)
class TableSnapshot:
    revision: int
    projection: PublicTableState
    deadline: ActionDeadline | None = None


@dataclass(frozen=True, slots=True)
class CommittedEvent:
    table_id: TableId
    revision: int
    command_id: UUID
    command_type: str
    projection: PublicTableState


@dataclass(frozen=True, slots=True)
class StoredTable:
    state: TableState
    revision: int
    deadline: ActionDeadline | None = None


IdempotencyKey: TypeAlias = tuple[ActorId, UUID]


@dataclass(frozen=True, slots=True)
class StoredCommand:
    key: IdempotencyKey
    fingerprint: str
    outcome: CommandOutcome


@dataclass(frozen=True, slots=True)
class CommitRequest:
    table_id: TableId
    key: IdempotencyKey
    fingerprint: str
    outcome: CommandOutcome
    base_revision: int
    new_revision: int
    state: TableState
    event_type: str | None
    funding: FundingCommand | None = None
    lobby: LobbyCommand | None = None
    deadline: ActionDeadline | None = None
