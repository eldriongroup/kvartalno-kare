from app.poker import (
    ActionKind,
    CompletionReason,
    HandId,
    HandPhase,
    PlayerAction,
    PlayerId,
    SeatedPlayer,
    TableState,
    apply_action,
    legal_actions,
    standard_deck,
    start_hand,
    to_between_hands,
)

DECK = standard_deck()


def begin(stacks: dict[int, int], dealer: int, hand_id: str = "hand") -> TableState:
    return start_hand(
        TableState(
            tuple(SeatedPlayer(PlayerId(f"p{seat}"), seat, stack) for seat, stack in stacks.items())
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
    hand = state.active_hand
    actor = next(player for player in hand.players if player.seat == hand.current_actor_seat)
    return apply_action(
        state,
        hand_id=hand.hand_id,
        hand_sequence=hand.hand_sequence,
        player_id=actor.player_id,
        action=PlayerAction(kind, amount),
    )


def test_t01_heads_up_complete_hand_has_exact_board_and_final_stacks() -> None:
    state = begin({1: 100, 5: 100}, dealer=1)
    state = act(state, ActionKind.CALL)
    state = act(state, ActionKind.CHECK)
    assert state.active_hand is not None
    assert state.active_hand.phase is HandPhase.FLOP
    assert state.active_hand.current_actor_seat == 5
    for _ in range(6):
        state = act(state, ActionKind.CHECK)
    assert state.completed_hand is not None
    assert state.completed_hand.board == (DECK[5], DECK[6], DECK[7], DECK[9], DECK[11])
    assert {seat.player_id: seat.stack for seat in state.seats} == {"p1": 100, "p5": 100}


def test_t03_folds_settle_immediately_without_board_or_private_result() -> None:
    state = begin({1: 100, 2: 100, 3: 100}, dealer=1)
    state = act(state, ActionKind.FOLD)
    state = act(state, ActionKind.FOLD)
    assert state.completed_hand is not None
    assert state.completed_hand.reason is CompletionReason.FOLD
    assert state.completed_hand.board == ()
    assert {seat.player_id: seat.stack for seat in state.seats} == {
        "p1": 100,
        "p2": 95,
        "p3": 105,
    }


def test_t07_short_big_blind_keeps_nominal_bring_in_and_pot_23() -> None:
    state = begin({1: 100, 2: 100, 3: 3}, dealer=1)
    assert state.active_hand is not None and state.active_hand.current_bet == 10
    state = act(state, ActionKind.CALL)
    state = act(state, ActionKind.CALL)
    assert state.active_hand is not None
    assert state.active_hand.phase is HandPhase.FLOP
    assert state.active_hand.pot == 23


def test_t11_pending_call_precedes_runout_and_fold_avoids_board() -> None:
    opened = act(begin({1: 100, 5: 100}, dealer=1), ActionKind.ALL_IN)
    assert opened.active_hand is not None and opened.active_hand.board == ()
    folded = act(opened, ActionKind.FOLD)
    assert folded.completed_hand is not None and folded.completed_hand.board == ()
    called = act(opened, ActionKind.CALL)
    assert called.completed_hand is not None
    assert len(called.completed_hand.board) == 5


def test_t19_only_funded_player_runs_out_unless_a_contested_call_is_owed() -> None:
    no_call = begin({1: 100, 5: 3}, dealer=1)
    assert no_call.completed_hand is not None and len(no_call.completed_hand.board) == 5
    owes = begin({1: 100, 5: 7}, dealer=1, hand_id="owes")
    assert owes.active_hand is not None
    actor = next(player for player in owes.active_hand.players if player.seat == 1)
    legal = legal_actions(
        owes, hand_id=HandId("owes"), hand_sequence=1, player_id=actor.player_id
    )
    assert legal.call_amount == 2


def test_consecutive_hand_clears_state_and_enforces_next_dealer() -> None:
    completed = act(begin({1: 100, 3: 100, 7: 100}, dealer=3), ActionKind.FOLD)
    completed = act(completed, ActionKind.FOLD)
    assert completed.next_dealer_seat == 7
    between = to_between_hands(completed)
    next_hand = start_hand(
        between,
        hand_id=HandId("second"),
        hand_sequence=2,
        dealer_seat=7,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )
    assert next_hand.active_hand is not None
    assert next_hand.active_hand.board == ()
    assert next_hand.hand_sequence == 2


def test_complete_legal_all_in_hand_builds_side_pots_and_refund() -> None:
    state = begin({1: 50, 2: 100, 3: 150, 4: 150}, dealer=1, hand_id="side")
    state = act(state, ActionKind.CALL)
    state = act(state, ActionKind.ALL_IN)
    state = act(state, ActionKind.ALL_IN)
    state = act(state, ActionKind.ALL_IN)
    state = act(state, ActionKind.FOLD)
    assert state.completed_hand is not None
    assert [pot.amount for pot in state.completed_hand.pots] == [40, 120, 100]
    assert [(item.player_id, item.amount) for item in state.completed_hand.refunds] == [
        ("p3", 50)
    ]
    assert sum(seat.stack for seat in state.seats) == 450
