"""Visibility-aware serializable projections of trusted authoritative poker state.

``TableState`` is trusted-server-only recovery state and must never be serialized for a
client.  Callers serialize a projection produced here instead.  The remaining deck is
never projected; active hole cards are included only for their owning viewer.
"""

from dataclasses import dataclass

from .model import Card, HandId, HandPhase, HandResult, PlayerId, TableState


@dataclass(frozen=True, slots=True)
class PublicPlayerState:
    player_id: PlayerId
    seat: int
    stack: int
    street_contribution: int
    total_contribution: int
    folded: bool
    all_in: bool
    hole_cards: tuple[Card, Card] | None = None


@dataclass(frozen=True, slots=True)
class PublicHandState:
    hand_id: HandId
    hand_sequence: int
    phase: HandPhase
    board: tuple[Card, ...]
    dealer_seat: int
    current_actor_seat: int | None
    current_bet: int
    pot: int
    players: tuple[PublicPlayerState, ...]


@dataclass(frozen=True, slots=True)
class PublicTableState:
    hand_sequence: int
    active_hand: PublicHandState | None
    completed_hand: HandResult | None


def project_table(
    table: TableState, *, viewer_id: PlayerId | None = None
) -> PublicTableState:
    """Project authoritative state for a spectator or one authenticated player."""

    hand = table.active_hand
    if hand is None:
        return PublicTableState(table.hand_sequence, None, table.completed_hand)
    stack_by_id = {seat.player_id: seat.stack for seat in table.seats}
    players = tuple(
        PublicPlayerState(
            player_id=player.player_id,
            seat=player.seat,
            stack=stack_by_id[player.player_id],
            street_contribution=player.street_contribution,
            total_contribution=player.total_contribution,
            folded=player.folded,
            all_in=player.all_in,
            hole_cards=player.hole_cards if viewer_id == player.player_id else None,
        )
        for player in hand.players
    )
    return PublicTableState(
        hand_sequence=table.hand_sequence,
        active_hand=PublicHandState(
            hand_id=hand.hand_id,
            hand_sequence=hand.hand_sequence,
            phase=hand.phase,
            board=hand.board,
            dealer_seat=hand.dealer_seat,
            current_actor_seat=hand.current_actor_seat,
            current_bet=hand.current_bet,
            pot=hand.pot,
            players=players,
        ),
        completed_hand=table.completed_hand,
    )
