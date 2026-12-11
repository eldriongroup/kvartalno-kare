from random import Random

import pytest

from app.poker import (
    ActionKind,
    HandId,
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
Command = tuple[HandId, int, PlayerId, PlayerAction]


def initial_for(player_count: int) -> tuple[TableState, int]:
    seats = tuple(sorted((1, 3, 5, 7, 8, 2, 4, 6)[:player_count]))
    dealer = seats[-1]
    stacks = {seat: 40 + seat * 7 for seat in seats}
    if player_count == 2:
        stacks[seats[0]] = 7  # short big blind in heads-up play
    else:
        stacks[seats[0]] = 3  # short small blind
        stacks[seats[1]] = 7  # short big blind
    return (
        TableState(
            tuple(
                SeatedPlayer(PlayerId(f"p{seat}"), seat, stacks[seat]) for seat in seats
            )
        ),
        dealer,
    )


def choose_action(state: TableState, rng: Random) -> tuple[PlayerId, PlayerAction]:
    assert state.active_hand is not None
    hand = state.active_hand
    actor = next(player for player in hand.players if player.seat == hand.current_actor_seat)
    legal = legal_actions(
        state,
        hand_id=hand.hand_id,
        hand_sequence=hand.hand_sequence,
        player_id=actor.player_id,
    )
    choices = [PlayerAction(ActionKind.FOLD)]
    if legal.can_check:
        choices.append(PlayerAction(ActionKind.CHECK))
    if legal.call_amount is not None:
        choices.append(PlayerAction(ActionKind.CALL))
    if legal.can_all_in:
        choices.append(PlayerAction(ActionKind.ALL_IN))
    if legal.min_raise_to is not None:
        choices.append(PlayerAction(ActionKind.RAISE_TO, legal.min_raise_to))
    return actor.player_id, rng.choice(choices)


def record(initial: TableState, dealer: int, seed: int) -> tuple[TableState, tuple[Command, ...]]:
    state = start_hand(
        initial,
        hand_id=HandId(f"replay-{seed}"),
        hand_sequence=1,
        dealer_seat=dealer,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )
    commands: list[Command] = []
    rng = Random(seed)
    initial_total = sum(seat.stack for seat in initial.seats)
    for _ in range(200):
        if state.active_hand is None:
            return state, tuple(commands)
        hand = state.active_hand
        private = tuple(card for player in hand.players for card in player.hole_cards)
        all_cards = (*private, *hand.board, *hand.remaining_deck)
        assert len(all_cards) == len(set(all_cards))
        assert hand.pot == sum(player.total_contribution for player in hand.players)
        assert sum(seat.stack for seat in state.seats) + hand.pot == initial_total
        assert all(seat.stack >= 0 for seat in state.seats)
        assert all(
            player.street_contribution >= 0 and player.total_contribution >= 0
            for player in hand.players
        )
        assert hand.current_actor_seat is not None
        player_id, action = choose_action(state, rng)
        commands.append((hand.hand_id, hand.hand_sequence, player_id, action))
        state = apply_action(
            state,
            hand_id=hand.hand_id,
            hand_sequence=hand.hand_sequence,
            player_id=player_id,
            action=action,
        )
    pytest.fail("generated recording did not terminate")


def replay(
    initial: TableState, dealer: int, commands: tuple[Command, ...], seed: int
) -> TableState:
    state = start_hand(
        initial,
        hand_id=HandId(f"replay-{seed}"),
        hand_sequence=1,
        dealer_seat=dealer,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )
    for hand_id, sequence, player_id, action in commands:
        state = apply_action(
            state,
            hand_id=hand_id,
            hand_sequence=sequence,
            player_id=player_id,
            action=action,
        )
    return state


@pytest.mark.parametrize("player_count", range(2, 9))
@pytest.mark.parametrize("seed", [17, 83, 419])
def test_recorded_generated_commands_replay_identically(
    player_count: int, seed: int
) -> None:
    initial, dealer = initial_for(player_count)
    result, commands = record(initial, dealer, seed + player_count)
    repeated = replay(initial, dealer, commands, seed + player_count)
    assert result == repeated
    assert result.completed_hand is not None
    assert sum(seat.stack for seat in result.seats) == sum(seat.stack for seat in initial.seats)


def test_generated_policy_exercises_multiple_all_ins() -> None:
    initial = TableState(
        tuple(
            SeatedPlayer(PlayerId(f"p{seat}"), seat, stack)
            for seat, stack in zip((1, 2, 3, 4), (30, 40, 50, 60), strict=True)
        )
    )
    state = start_hand(
        initial,
        hand_id=HandId("multiple-all-ins"),
        hand_sequence=1,
        dealer_seat=1,
        small_blind=5,
        big_blind=10,
        ordered_deck=DECK,
    )
    all_ins = 0
    while state.active_hand is not None:
        hand = state.active_hand
        actor = next(player for player in hand.players if player.seat == hand.current_actor_seat)
        legal = legal_actions(
            state,
            hand_id=hand.hand_id,
            hand_sequence=hand.hand_sequence,
            player_id=actor.player_id,
        )
        action = (
            PlayerAction(ActionKind.ALL_IN)
            if legal.can_all_in
            else PlayerAction(ActionKind.CALL if legal.call_amount else ActionKind.CHECK)
        )
        all_ins += action.kind is ActionKind.ALL_IN
        state = apply_action(
            state,
            hand_id=hand.hand_id,
            hand_sequence=hand.hand_sequence,
            player_id=actor.player_id,
            action=action,
        )
    assert all_ins >= 2
    assert state.completed_hand is not None
