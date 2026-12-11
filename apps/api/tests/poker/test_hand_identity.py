from dataclasses import replace

import pytest

from app.poker import (
    ActionKind,
    HandId,
    HandMismatchError,
    InvalidHandIdError,
    InvalidHandSequenceError,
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


def initial() -> TableState:
    return TableState(
        (SeatedPlayer(PlayerId("A"), 1, 100), SeatedPlayer(PlayerId("B"), 5, 100))
    )


def start(table: TableState, hand_id: str, sequence: object) -> TableState:
    return start_hand(
        table,
        hand_id=HandId(hand_id),
        hand_sequence=sequence,  # type: ignore[arg-type]
        dealer_seat=table.next_dealer_seat or 1,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )


def fold_hand(table: TableState) -> TableState:
    assert table.active_hand is not None
    actor = next(
        player
        for player in table.active_hand.players
        if player.seat == table.active_hand.current_actor_seat
    )
    return apply_action(
        table,
        hand_id=table.active_hand.hand_id,
        hand_sequence=table.active_hand.hand_sequence,
        player_id=actor.player_id,
        action=PlayerAction(ActionKind.FOLD),
    )


def test_first_hand_uses_sequence_one_and_preserves_it_through_completion() -> None:
    table = initial()
    assert table.hand_sequence == 0
    started = start(table, "A", 1)
    assert started.hand_sequence == 1
    assert started.active_hand is not None and started.active_hand.hand_sequence == 1
    completed = fold_hand(started)
    assert completed.hand_sequence == 1
    assert to_between_hands(completed).hand_sequence == 1


@pytest.mark.parametrize("sequence", [0, -1, True, 1.0, "1", None])
def test_invalid_first_hand_sequences_are_rejected_without_mutation(sequence: object) -> None:
    table = initial()
    with pytest.raises(InvalidHandSequenceError):
        start(table, "A", sequence)
    assert table == initial()


@pytest.mark.parametrize("sequence", [1, 0, 3])
def test_duplicate_decreasing_and_skipped_sequences_are_rejected(sequence: int) -> None:
    completed = fold_hand(start(initial(), "A", 1))
    between = to_between_hands(completed)
    with pytest.raises(InvalidHandSequenceError):
        start(between, "B", sequence)
    assert between.hand_sequence == 1
    assert between.active_hand is None


def test_immediate_opaque_id_reuse_is_rejected() -> None:
    between = to_between_hands(fold_hand(start(initial(), "A", 1)))
    with pytest.raises(InvalidHandIdError):
        start(between, "A", 2)


def test_a_b_a_reuse_is_safe_because_stale_sequences_are_rejected() -> None:
    first = start(initial(), "A", 1)
    stale_player = PlayerId("A")
    second = start(to_between_hands(fold_hand(first)), "B", 2)
    third = start(to_between_hands(fold_hand(second)), "A", 3)
    snapshot = third
    with pytest.raises(HandMismatchError):
        apply_action(
            third,
            hand_id=HandId("A"),
            hand_sequence=1,
            player_id=stale_player,
            action=PlayerAction(ActionKind.FOLD),
        )
    assert third == snapshot


def test_correct_id_wrong_sequence_and_correct_sequence_wrong_id_are_rejected() -> None:
    table = start(initial(), "current", 1)
    assert table.active_hand is not None
    actor = next(
        player
        for player in table.active_hand.players
        if player.seat == table.active_hand.current_actor_seat
    )
    for hand_id, sequence in (("current", 99), ("other", 1)):
        with pytest.raises(HandMismatchError):
            legal_actions(
                table,
                hand_id=HandId(hand_id),
                hand_sequence=sequence,
                player_id=actor.player_id,
            )


def test_identity_replay_across_consecutive_hands_is_deterministic() -> None:
    def replay() -> TableState:
        one = fold_hand(start(initial(), "A", 1))
        two = fold_hand(start(to_between_hands(one), "B", 2))
        return two

    assert replay() == replay()


def test_rejected_start_does_not_advance_sequence() -> None:
    table = replace(initial(), hand_sequence=4)
    with pytest.raises(InvalidHandSequenceError):
        start(table, "X", 6)
    assert table.hand_sequence == 4
