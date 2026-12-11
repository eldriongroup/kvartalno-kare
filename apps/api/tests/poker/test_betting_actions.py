from typing import Any, cast

import pytest

from app.poker import (
    ActionKind,
    HandId,
    HandPhase,
    InvalidActionAmountError,
    PlayerAction,
    PlayerId,
    SeatedPlayer,
    TableState,
    apply_action,
    legal_actions,
    standard_deck,
    start_hand,
)

DECK = standard_deck()


def act(state: TableState, kind: ActionKind, amount: int | None = None) -> TableState:
    assert state.active_hand is not None
    hand = state.active_hand
    actor = next(player for player in hand.players if player.seat == hand.current_actor_seat)
    return apply_action(
        state,
        hand_id=hand.hand_id,
        hand_sequence=hand.hand_sequence,
        player_id=actor.player_id,
        action=PlayerAction(kind, amount),
    )


def incomplete_opening(second_stack: int = 100) -> TableState:
    state = start_hand(
        TableState(
            (
                SeatedPlayer(PlayerId("A"), 1, 14),
                SeatedPlayer(PlayerId("B"), 2, second_stack),
                SeatedPlayer(PlayerId("D"), 4, 100),
            )
        ),
        hand_id=HandId("t18"),
        hand_sequence=1,
        dealer_seat=4,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )
    state = act(state, ActionKind.CALL)
    state = act(state, ActionKind.CALL)
    state = act(state, ActionKind.CHECK)
    assert state.active_hand is not None and state.active_hand.phase is HandPhase.FLOP
    return act(state, ActionKind.ALL_IN)


def test_t18_wsop_incomplete_opening_boundaries() -> None:
    opened = incomplete_opening()
    assert opened.active_hand is not None
    legal = legal_actions(
        opened, hand_id=HandId("t18"), hand_sequence=1, player_id=PlayerId("B")
    )
    assert legal.call_amount == 4 and legal.min_raise_to == 14
    for target in (10, 13):
        with pytest.raises(InvalidActionAmountError):
            act(opened, ActionKind.RAISE_TO, target)
    raised = act(opened, ActionKind.RAISE_TO, 14)
    assert raised.active_hand is not None
    legal_d = legal_actions(
        raised, hand_id=HandId("t18"), hand_sequence=1, player_id=PlayerId("D")
    )
    assert legal_d.min_raise_to == 24


def test_t18_exact_short_all_in_does_not_reduce_increment() -> None:
    state = act(incomplete_opening(second_stack=22), ActionKind.ALL_IN)
    assert state.active_hand is not None
    assert state.active_hand.current_bet == 12
    assert state.active_hand.last_full_raise_increment == 10


@pytest.mark.parametrize("invalid", [-1, 1.5, True])
def test_raise_amount_rejects_negative_fractional_and_boolean_values(invalid: object) -> None:
    state = start_hand(
        TableState(
            (SeatedPlayer(PlayerId("A"), 1, 100), SeatedPlayer(PlayerId("B"), 2, 100))
        ),
        hand_id=HandId("amount"),
        hand_sequence=1,
        dealer_seat=1,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )
    with pytest.raises(InvalidActionAmountError):
        act(state, ActionKind.RAISE_TO, cast(Any, invalid))


def test_legal_query_and_transition_agree_for_every_advertised_action() -> None:
    state = start_hand(
        TableState(
            tuple(SeatedPlayer(PlayerId(f"p{seat}"), seat, 100) for seat in (1, 2, 3))
        ),
        hand_id=HandId("contract"),
        hand_sequence=1,
        dealer_seat=1,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )
    legal = legal_actions(
        state, hand_id=HandId("contract"), hand_sequence=1, player_id=PlayerId("p1")
    )
    assert legal.min_raise_to is not None and legal.max_raise_to is not None
    actions = (
        PlayerAction(ActionKind.FOLD),
        PlayerAction(ActionKind.CALL),
        PlayerAction(ActionKind.ALL_IN),
        PlayerAction(ActionKind.RAISE_TO, legal.min_raise_to),
        PlayerAction(ActionKind.RAISE_TO, legal.max_raise_to),
    )
    for action in actions:
        apply_action(
            state,
            hand_id=HandId("contract"),
            hand_sequence=1,
            player_id=PlayerId("p1"),
            action=action,
        )
