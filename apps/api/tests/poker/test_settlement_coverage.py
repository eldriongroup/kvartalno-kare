from app.poker import (
    ActiveHand,
    Card,
    CompletionReason,
    HandId,
    HandPhase,
    HandPlayer,
    PlayerId,
    Rank,
    SeatedPlayer,
    Suit,
    TableState,
)
from app.poker.settlement import settle_hand


def card(token: str) -> Card:
    ranks = {str(value): Rank(str(value)) for value in range(2, 10)}
    ranks.update({"T": Rank.TEN, "J": Rank.JACK, "Q": Rank.QUEEN, "K": Rank.KING, "A": Rank.ACE})
    suits = {"c": Suit.CLUBS, "d": Suit.DIAMONDS, "h": Suit.HEARTS, "s": Suit.SPADES}
    return Card(ranks[token[0]], suits[token[1]])


def cards(specification: str) -> tuple[Card, ...]:
    return tuple(card(token) for token in specification.split())


def fixture(
    board: str,
    holes: tuple[str, ...],
    contributions: tuple[int, ...],
    *,
    seats: tuple[int, ...] | None = None,
    folded: tuple[bool, ...] | None = None,
    dealer: int = 1,
) -> TableState:
    actual_seats = seats or tuple(range(2, len(holes) + 2))
    actual_folded = folded or (False,) * len(holes)
    players = tuple(
        HandPlayer(
            PlayerId(chr(65 + index)),
            actual_seats[index],
            holes,
            total_contribution=contributions[index],
            folded=actual_folded[index],
            all_in=True,
        )
        for index, specification in enumerate(holes)
        for holes in (cards(specification),)
    )
    hand = ActiveHand(
        HandId("coverage"),
        1,
        HandPhase.RIVER,
        players,
        dealer,
        actual_seats[0],
        actual_seats[1],
        actual_seats[0],
        sum(contributions),
        (),
        board=cards(board),
        current_actor_seat=None,
        nominal_big_blind=10,
        last_full_raise_increment=10,
    )
    return TableState(
        tuple(SeatedPlayer(player.player_id, player.seat, 0) for player in players),
        hand,
        hand_sequence=1,
    )


def settled_stacks(table: TableState) -> dict[str, int]:
    result = settle_hand(table, CompletionReason.SHOWDOWN)
    return {seat.player_id: seat.stack for seat in result.seats}


def test_t08_main_side_pot_and_refund_have_independent_expected_values() -> None:
    table = fixture(
        "2c 3d 7h 9s Jc",
        ("As Ad", "Ks Kd", "Qs Qd"),
        (100, 200, 300),
    )
    result = settle_hand(table, CompletionReason.SHOWDOWN)
    assert result.completed_hand is not None
    assert [pot.amount for pot in result.completed_hand.pots] == [300, 200]
    assert [(item.player_id, item.amount) for item in result.completed_hand.payouts] == [
        ("A", 300),
        ("B", 200),
    ]
    assert [(item.player_id, item.amount) for item in result.completed_hand.refunds] == [("C", 100)]
    assert [
        (tier.player_id, tier.amount, tier.lower_bound, tier.upper_bound)
        for tier in result.completed_hand.refund_tiers
    ] == [("C", 100, 200, 300)]
    assert (
        sum(pot.amount for pot in result.completed_hand.pots)
        + sum(tier.amount for tier in result.completed_hand.refund_tiers)
        == 600
    )
    assert {player_id for player_id, _cards in result.completed_hand.showdown_hole_cards} == {
        "A",
        "B",
        "C",
    }
    assert {player_id for player_id, _cards in result.completed_hand.winning_cards} == {
        "A",
        "B",
    }
    assert all(len(value) == 5 for _player_id, value in result.completed_hand.winning_cards)


def test_ties_are_split_independently_across_main_and_side_pots() -> None:
    table = fixture(
        "As Ks Qh Jc Ts",
        ("2c 3d", "4c 5d", "6c 7d", "8c 9d"),
        (100, 200, 200, 200),
        folded=(False, False, False, True),
        dealer=1,
    )
    result = settle_hand(table, CompletionReason.SHOWDOWN)
    assert [pot.amount for pot in result.completed_hand.pots] == [400, 300]  # type: ignore[union-attr]
    assert [len(pot.winner_ids) for pot in result.completed_hand.pots] == [3, 2]  # type: ignore[union-attr]
    assert sum(seat.stack for seat in result.seats) == 700


def test_odd_chip_wraps_clockwise_from_dealer_seat_seven() -> None:
    table = fixture(
        "As Ks Qh Jc Ts",
        ("2c 3d", "4c 5d", "6c 7d"),
        (5, 5, 5),
        seats=(8, 2, 4),
        folded=(False, False, True),
        dealer=7,
    )
    assert settled_stacks(table) == {"A": 8, "B": 7, "C": 0}


def test_folded_contributors_remain_in_multiple_pot_tiers() -> None:
    table = fixture(
        "2c 3d 7h 9s Jc",
        ("As Ad", "Ks Kd", "Qs Qd", "Ts Td"),
        (50, 100, 150, 150),
        folded=(False, False, False, True),
    )
    result = settle_hand(table, CompletionReason.SHOWDOWN)
    assert [pot.amount for pot in result.completed_hand.pots] == [200, 150, 100]  # type: ignore[union-attr]
    assert settled_stacks(table) == {"A": 200, "B": 150, "C": 100, "D": 0}


def test_wheel_drives_actual_payout() -> None:
    table = fixture("As 2d 3h 9c Kc", ("4s 5d", "Ah Ad"), (10, 10))
    assert settled_stacks(table) == {"A": 20, "B": 0}


def test_board_playing_drives_tied_payout() -> None:
    table = fixture("As Ks Qh Jc Ts", ("2c 3d", "4c 5d"), (10, 10))
    assert settled_stacks(table) == {"A": 10, "B": 10}


def test_kicker_drives_actual_payout() -> None:
    table = fixture("As Ad 7h 4c 2s", ("Ks 3d", "Qs Jd"), (10, 10))
    assert settled_stacks(table) == {"A": 20, "B": 0}


def test_full_house_drives_actual_payout() -> None:
    table = fixture("As Ad Kh Kc 2s", ("Ah 3d", "Kd Qd"), (10, 10))
    assert settled_stacks(table) == {"A": 20, "B": 0}
