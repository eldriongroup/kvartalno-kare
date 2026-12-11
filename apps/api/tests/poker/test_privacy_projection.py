from dataclasses import asdict

from app.poker import (
    ActionKind,
    HandId,
    PlayerAction,
    PlayerId,
    SeatedPlayer,
    TableState,
    apply_action,
    project_table,
    standard_deck,
    start_hand,
)


def _started() -> TableState:
    return start_hand(
        TableState((SeatedPlayer(PlayerId("A"), 1, 100), SeatedPlayer(PlayerId("B"), 5, 100))),
        hand_id=HandId("privacy"),
        hand_sequence=1,
        dealer_seat=1,
        small_blind=5,
        big_blind=10,
        ordered_deck=standard_deck(),
    )


def test_spectator_projection_serialization_has_no_private_material() -> None:
    public = asdict(project_table(_started()))
    text = repr(public)
    assert "remaining_deck" not in text
    assert all(player["hole_cards"] is None for player in public["active_hand"]["players"])


def test_player_projection_contains_only_the_viewers_hole_cards() -> None:
    public = asdict(project_table(_started(), viewer_id=PlayerId("A")))
    players = {player["player_id"]: player for player in public["active_hand"]["players"]}
    assert players["A"]["hole_cards"] is not None
    assert players["B"]["hole_cards"] is None
    assert "remaining_deck" not in repr(public)
    assert public["viewer_player_id"] == "A"
    assert public["viewer_legal_actions"] is not None
    assert public["active_hand"]["small_blind_seat"] == 1
    assert public["active_hand"]["big_blind_seat"] == 5
    assert len(public["seats"]) == 2


def test_authoritative_state_is_explicitly_trusted_server_only() -> None:
    state = _started()
    assert state.active_hand is not None
    assert "hole_cards" not in repr(state)
    assert "remaining_deck" not in repr(state)


def test_projection_reports_only_server_confirmed_latest_action() -> None:
    state = _started()
    acted = apply_action(
        state,
        hand_id=HandId("privacy"),
        hand_sequence=1,
        player_id=PlayerId("A"),
        action=PlayerAction(ActionKind.CALL),
    )
    public = asdict(project_table(acted, viewer_id=PlayerId("B")))
    players = {player["player_id"]: player for player in public["active_hand"]["players"]}
    assert players["A"]["last_action"] == "call"
    assert players["A"]["last_action_amount"] == 5
