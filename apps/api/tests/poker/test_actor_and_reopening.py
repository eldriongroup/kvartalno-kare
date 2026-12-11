from collections.abc import Iterable

import pytest

from app.poker import (
    ActionKind,
    HandId,
    HandPhase,
    IllegalActionError,
    InvalidActionAmountError,
    PlayerAction,
    PlayerId,
    SeatedPlayer,
    TableState,
    UnknownPlayerError,
    apply_action,
    legal_actions,
    standard_deck,
    start_hand,
)

DECK = standard_deck()


def begin(stacks: dict[int, int], dealer: int, hand_id: str = "hand") -> TableState:
    return start_hand(
        TableState(
            tuple(
                SeatedPlayer(PlayerId(chr(64 + seat)), seat, stack)
                for seat, stack in stacks.items()
            )
        ),
        hand_id=HandId(hand_id),
        hand_sequence=1,
        dealer_seat=dealer,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )


def act(state: TableState, kind: ActionKind, amount: int | None = None) -> TableState:
    assert state.active_hand is not None
    actor = next(
        player
        for player in state.active_hand.players
        if player.seat == state.active_hand.current_actor_seat
    )
    return apply_action(
        state,
        hand_id=state.active_hand.hand_id,
        hand_sequence=state.active_hand.hand_sequence,
        player_id=actor.player_id,
        action=PlayerAction(kind, amount),
    )


def limp_to_flop(state: TableState) -> TableState:
    while state.active_hand is not None and state.active_hand.phase is HandPhase.PREFLOP:
        hand = state.active_hand
        actor = next(player for player in hand.players if player.seat == hand.current_actor_seat)
        legal = legal_actions(
            state,
            hand_id=hand.hand_id,
            hand_sequence=hand.hand_sequence,
            player_id=actor.player_id,
        )
        state = act(state, ActionKind.CALL if legal.call_amount is not None else ActionKind.CHECK)
    return state


@pytest.mark.parametrize(
    ("seats", "dealer", "preflop_actor", "postflop_actor"),
    [
        ((1, 5), 1, 1, 5),
        ((2, 4, 8), 8, 8, 2),
        ((1, 3, 6, 8), 8, 6, 1),
        ((1, 2, 4, 6, 8), 8, 4, 1),
        ((1, 2, 3, 5, 7, 8), 8, 3, 1),
        ((1, 2, 3, 4, 6, 7, 8), 8, 3, 1),
        ((1, 2, 3, 4, 5, 6, 7, 8), 8, 3, 1),
    ],
)
def test_actor_order_for_two_through_eight_sparse_players(
    seats: Iterable[int], dealer: int, preflop_actor: int, postflop_actor: int
) -> None:
    state = begin({seat: 100 for seat in seats}, dealer)
    assert state.active_hand is not None
    assert state.active_hand.current_actor_seat == preflop_actor
    state = limp_to_flop(state)
    assert state.active_hand is not None
    assert state.active_hand.phase is HandPhase.FLOP
    assert state.active_hand.current_actor_seat == postflop_actor


def _t05_after_short_all_in() -> TableState:
    state = limp_to_flop(begin({1: 1000, 2: 1000, 3: 1000, 4: 310}, dealer=4))
    state = act(state, ActionKind.RAISE_TO, 100)
    state = act(state, ActionKind.RAISE_TO, 250)
    state = act(state, ActionKind.CALL)
    return act(state, ActionKind.ALL_IN)


def test_t05_queries_a_b_and_c_at_their_actual_turns() -> None:
    state = _t05_after_short_all_in()
    assert state.active_hand is not None
    assert state.active_hand.current_actor_seat == 1
    legal_a = legal_actions(
        state, hand_id=HandId("hand"), hand_sequence=1, player_id=PlayerId("A")
    )
    assert legal_a.call_amount == 200 and legal_a.min_raise_to == 450
    state = act(state, ActionKind.CALL)
    legal_b = legal_actions(
        state, hand_id=HandId("hand"), hand_sequence=1, player_id=PlayerId("B")
    )
    assert legal_b.call_amount == 50 and legal_b.min_raise_to is None
    with pytest.raises(IllegalActionError):
        act(state, ActionKind.ALL_IN)
    state = act(state, ActionKind.CALL)
    legal_c = legal_actions(
        state, hand_id=HandId("hand"), hand_sequence=1, player_id=PlayerId("C")
    )
    assert legal_c.call_amount == 50 and legal_c.min_raise_to is None


@pytest.mark.parametrize(("d_stack", "expected_min"), [(210, 300), (209, None)])
def test_t06_queries_both_a_and_b_after_cumulative_short_all_ins(
    d_stack: int, expected_min: int | None
) -> None:
    state = limp_to_flop(begin({1: 1000, 2: 1000, 3: 150, 4: d_stack}, dealer=4))
    state = act(state, ActionKind.RAISE_TO, 100)
    state = act(state, ActionKind.CALL)
    state = act(state, ActionKind.ALL_IN)
    state = act(state, ActionKind.ALL_IN)
    legal_a = legal_actions(
        state, hand_id=HandId("hand"), hand_sequence=1, player_id=PlayerId("A")
    )
    assert legal_a.min_raise_to == expected_min
    state = act(state, ActionKind.CALL)
    legal_b = legal_actions(
        state, hand_id=HandId("hand"), hand_sequence=1, player_id=PlayerId("B")
    )
    assert legal_b.min_raise_to == expected_min


def test_unknown_player_and_over_stack_raise_are_typed_and_immutable() -> None:
    state = begin({1: 100, 2: 100, 3: 100}, dealer=1)
    snapshot = state
    with pytest.raises(UnknownPlayerError):
        legal_actions(
            state, hand_id=HandId("hand"), hand_sequence=1, player_id=PlayerId("missing")
        )
    with pytest.raises(InvalidActionAmountError):
        act(state, ActionKind.RAISE_TO, 101)
    assert state == snapshot


@pytest.mark.parametrize(("caller_stack", "expected_call"), [(30, 20), (100, 90)])
def test_all_in_short_call_and_exact_call(caller_stack: int, expected_call: int) -> None:
    state = begin({1: 100, 5: caller_stack}, dealer=1)
    state = act(state, ActionKind.ALL_IN)
    assert state.active_hand is not None
    actor = next(player for player in state.active_hand.players if player.seat == 5)
    legal = legal_actions(
        state, hand_id=HandId("hand"), hand_sequence=1, player_id=actor.player_id
    )
    assert legal.call_amount == expected_call
    assert legal.can_all_in
    completed = act(state, ActionKind.ALL_IN)
    assert completed.completed_hand is not None
