"""Immutable, infrastructure-free values for the Hold'em domain foundation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import NewType

PlayerId = NewType("PlayerId", str)
HandId = NewType("HandId", str)

# Product documentation specifies eight players but not seat labels. Human-facing
# seats are therefore numbered 1 through 8; these values are domain seat numbers,
# never positions in a Python sequence.
MIN_SEAT = 1
MAX_SEAT = 8


class Suit(str, Enum):
    CLUBS = "clubs"
    DIAMONDS = "diamonds"
    HEARTS = "hearts"
    SPADES = "spades"


class Rank(str, Enum):
    TWO = "2"
    THREE = "3"
    FOUR = "4"
    FIVE = "5"
    SIX = "6"
    SEVEN = "7"
    EIGHT = "8"
    NINE = "9"
    TEN = "10"
    JACK = "jack"
    QUEEN = "queen"
    KING = "king"
    ACE = "ace"


@dataclass(frozen=True, slots=True)
class Card:
    rank: Rank
    suit: Suit


def standard_deck() -> tuple[Card, ...]:
    """Return the complete deck in stable enum declaration order."""

    return tuple(Card(rank, suit) for suit in Suit for rank in Rank)


@dataclass(frozen=True, slots=True)
class SeatedPlayer:
    player_id: PlayerId
    seat: int
    stack: int


@dataclass(frozen=True, slots=True)
class HandPlayer:
    player_id: PlayerId
    seat: int
    # Hole cards are explicitly private material and are omitted from repr/debug text.
    hole_cards: tuple[Card, Card] = field(repr=False)
    street_contribution: int = 0
    total_contribution: int = 0
    folded: bool = False
    all_in: bool = False
    has_acted: bool = False
    last_faced_bet: int = 0
    last_action: ActionKind | None = None
    last_action_amount: int | None = None
    last_action_was_opening_bet: bool = False

    @property
    def contribution(self) -> int:
        """Compatibility alias for the original total-contribution field."""

        return self.total_contribution


class HandPhase(str, Enum):
    PREFLOP = "preflop"
    FLOP = "flop"
    TURN = "turn"
    RIVER = "river"


class ActionKind(str, Enum):
    FOLD = "fold"
    CHECK = "check"
    CALL = "call"
    RAISE_TO = "raise_to"
    ALL_IN = "all_in"


@dataclass(frozen=True, slots=True)
class PlayerAction:
    kind: ActionKind
    amount: int | None = None


@dataclass(frozen=True, slots=True)
class LegalActions:
    can_fold: bool
    can_check: bool
    call_amount: int | None
    min_raise_to: int | None
    max_raise_to: int | None
    can_all_in: bool


class CompletionReason(str, Enum):
    FOLD = "fold"
    SHOWDOWN = "showdown"


@dataclass(frozen=True, slots=True)
class PlayerAmount:
    player_id: PlayerId
    amount: int


@dataclass(frozen=True, slots=True)
class PotResult:
    amount: int
    eligible_player_ids: tuple[PlayerId, ...]
    winner_ids: tuple[PlayerId, ...]
    payouts: tuple[PlayerAmount, ...]
    refunds: tuple[PlayerAmount, ...] = ()


@dataclass(frozen=True, slots=True)
class RefundTier:
    player_id: PlayerId
    amount: int
    lower_bound: int
    upper_bound: int


@dataclass(frozen=True, slots=True)
class HandResult:
    hand_id: HandId
    hand_sequence: int
    reason: CompletionReason
    board: tuple[Card, ...]
    pots: tuple[PotResult, ...]
    payouts: tuple[PlayerAmount, ...]
    refunds: tuple[PlayerAmount, ...]
    refund_tiers: tuple[RefundTier, ...]
    final_stacks: tuple[PlayerAmount, ...]
    showdown_ranks: tuple[tuple[PlayerId, int, tuple[int, ...]], ...]
    showdown_hole_cards: tuple[tuple[PlayerId, tuple[Card, Card]], ...] = field(
        default=(), repr=False
    )
    winning_cards: tuple[tuple[PlayerId, tuple[Card, ...]], ...] = ()


@dataclass(frozen=True, slots=True)
class ActiveHand:
    hand_id: HandId
    hand_sequence: int
    phase: HandPhase
    players: tuple[HandPlayer, ...]
    dealer_seat: int
    small_blind_seat: int
    big_blind_seat: int
    first_to_act_seat: int
    pot: int
    # Deck continuation is protected recovery material, not public state/debug text.
    remaining_deck: tuple[Card, ...] = field(repr=False)
    board: tuple[Card, ...] = ()
    current_actor_seat: int | None = None
    current_bet: int = 0
    last_full_raise_increment: int = 0
    nominal_big_blind: int = 0


@dataclass(frozen=True, slots=True)
class TableState:
    seats: tuple[SeatedPlayer, ...]
    active_hand: ActiveHand | None = None
    completed_hand: HandResult | None = None
    next_dealer_seat: int | None = None
    hand_sequence: int = 0
    last_completed_hand_id: HandId | None = None
