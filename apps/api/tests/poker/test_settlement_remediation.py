from dataclasses import replace

import pytest

from app.poker import (
    ActionKind,
    ActiveHand,
    CompletionReason,
    HandId,
    HandPhase,
    HandPlayer,
    InvalidHandStateError,
    PlayerAction,
    PlayerId,
    SeatedPlayer,
    TableState,
    apply_action,
    standard_deck,
    start_hand,
)
from app.poker.settlement import settle_hand

DECK = standard_deck()


def test_fold_settlement_separates_twenty_pot_from_ninety_refund() -> None:
    state = start_hand(
        TableState(
            (SeatedPlayer(PlayerId("A"), 1, 100), SeatedPlayer(PlayerId("B"), 5, 100))
        ),
        hand_id=HandId("fold-refund"),
        hand_sequence=1,
        dealer_seat=1,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )
    state = apply_action(
        state,
        hand_id=HandId("fold-refund"),
        hand_sequence=1,
        player_id=PlayerId("A"),
        action=PlayerAction(ActionKind.RAISE_TO, 100),
    )
    state = apply_action(
        state,
        hand_id=HandId("fold-refund"),
        hand_sequence=1,
        player_id=PlayerId("B"),
        action=PlayerAction(ActionKind.FOLD),
    )
    assert state.completed_hand is not None
    assert [pot.amount for pot in state.completed_hand.pots] == [20]
    assert [(item.player_id, item.amount) for item in state.completed_hand.payouts] == [("A", 20)]
    assert [(item.player_id, item.amount) for item in state.completed_hand.refunds] == [("A", 90)]
    tiers = [
        (tier.player_id, tier.amount, tier.lower_bound, tier.upper_bound)
        for tier in state.completed_hand.refund_tiers
    ]
    assert tiers == [("A", 90, 10, 100)]
    assert [(seat.player_id, seat.stack) for seat in state.seats] == [("A", 110), ("B", 90)]


def test_folded_singleton_refund_tier_is_rejected() -> None:
    players = (
        HandPlayer(PlayerId("A"), 1, (DECK[5], DECK[6]), total_contribution=100, all_in=True),
        HandPlayer(PlayerId("B"), 2, (DECK[7], DECK[8]), total_contribution=100, all_in=True),
        HandPlayer(
            PlayerId("F"),
            3,
            (DECK[9], DECK[10]),
            total_contribution=200,
            folded=True,
        ),
    )
    hand = ActiveHand(
        HandId("invalid"),
        1,
        HandPhase.RIVER,
        players,
        1,
        2,
        3,
        1,
        400,
        (),
        board=DECK[:5],
        current_actor_seat=None,
        nominal_big_blind=10,
        last_full_raise_increment=10,
    )
    table = TableState(
        tuple(SeatedPlayer(player.player_id, player.seat, 0) for player in players),
        hand,
        hand_sequence=1,
    )
    with pytest.raises(InvalidHandStateError):
        settle_hand(table, CompletionReason.SHOWDOWN)


def test_repeated_direct_settlement_rejects_without_changing_stacks() -> None:
    # Complete a minimal fold hand, then prove the internal settlement boundary is one-shot.
    state = start_hand(
        TableState(
            (SeatedPlayer(PlayerId("A"), 1, 100), SeatedPlayer(PlayerId("B"), 2, 100))
        ),
        hand_id=HandId("once"),
        hand_sequence=1,
        dealer_seat=1,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )
    completed = apply_action(
        state,
        hand_id=HandId("once"),
        hand_sequence=1,
        player_id=PlayerId("A"),
        action=PlayerAction(ActionKind.FOLD),
    )
    snapshot = replace(completed)
    with pytest.raises(InvalidHandStateError):
        settle_hand(completed, CompletionReason.FOLD)
    assert completed == snapshot
