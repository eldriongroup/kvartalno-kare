from app.poker import HandId, PlayerId, SeatedPlayer, TableState, standard_deck, start_hand
from app.table_actor.codec import decode_table, encode


def test_private_authoritative_state_round_trips_without_projection() -> None:
    state = start_hand(
        TableState(
            (
                SeatedPlayer(PlayerId("a"), 1, 100),
                SeatedPlayer(PlayerId("b"), 2, 100),
            )
        ),
        hand_id=HandId("private-hand"),
        hand_sequence=1,
        dealer_seat=1,
        small_blind=1,
        big_blind=2,
        ordered_deck=standard_deck(),
    )
    restored = decode_table(encode(state))
    assert restored == state
    assert restored.active_hand is not None
    assert restored.active_hand.remaining_deck == state.active_hand.remaining_deck
    assert restored.active_hand.players[0].hole_cards == state.active_hand.players[0].hole_cards
