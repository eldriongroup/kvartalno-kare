from functools import partial
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from app.poker import PlayerId
from app.realtime.runtime import MultiplayerSettings

ORIGIN = "http://localhost:4200"


def enabled_app(*, max_message_bytes: int = 16_384):
    return create_app(
        MultiplayerSettings(
            enabled=True,
            allowed_origins=(ORIGIN,),
            max_message_bytes=max_message_bytes,
        ),
        deterministic_tests=True,
    )


def issue(client: TestClient, player: str, *, admin: bool = False, ttl: float = 30) -> str:
    runtime = client.app.state.multiplayer
    return client.portal.call(
        partial(
            runtime.issue_demo_ticket,
            PlayerId(player),
            is_admin=admin,
            ttl_seconds=ttl,
        )
    )


def connect(client: TestClient, ticket: str, table: str = "demo"):
    return client.websocket_connect(
        f"/ws/tables/{table}?ticket={ticket}", headers={"origin": ORIGIN}
    )


def receive_initial(websocket: Any) -> dict[str, Any]:
    frame = websocket.receive_json()
    assert frame["type"] == "table.snapshot"
    return frame


def command_frames(
    sender: Any,
    other: Any,
    message: dict[str, Any],
    expected_revision: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    sender.send_json(message)
    ack: dict[str, Any] | None = None
    sender_snapshot: dict[str, Any] | None = None
    while ack is None or sender_snapshot is None:
        frame = sender.receive_json()
        if frame["type"] == "command.ack":
            ack = frame
        elif (
            frame["type"] == "table.snapshot" and frame["payload"]["revision"] >= expected_revision
        ):
            sender_snapshot = frame
    other_snapshot = other.receive_json()
    while (
        other_snapshot["type"] != "table.snapshot"
        or other_snapshot["payload"]["revision"] < expected_revision
    ):
        other_snapshot = other.receive_json()
    return ack, sender_snapshot, other_snapshot


def start_message(command_id: str, revision: int, dealer: int = 1) -> dict[str, Any]:
    return {
        "version": 1,
        "type": "table.start_hand",
        "command_id": command_id,
        "expected_revision": revision,
        "payload": {"dealer_seat": dealer, "small_blind": 5, "big_blind": 10},
    }


def action_message(
    command_id: str, revision: int, snapshot: dict[str, Any], kind: str
) -> dict[str, Any]:
    hand = snapshot["payload"]["table"]["active_hand"]
    return {
        "version": 1,
        "type": "table.action",
        "command_id": command_id,
        "expected_revision": revision,
        "payload": {
            "hand_id": hand["hand_id"],
            "hand_sequence": hand["hand_sequence"],
            "kind": kind,
            "amount": None,
        },
    }


def test_gameplay_disabled_by_default() -> None:
    with TestClient(create_app()) as client:
        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect(
                "/ws/tables/demo?ticket=anything", headers={"origin": ORIGIN}
            ):
                pass
        assert error.value.code == 4404


def test_two_clients_complete_hand_advance_and_start_second_hand() -> None:
    with TestClient(enabled_app()) as client:
        ticket_a = issue(client, "player-a", admin=True)
        ticket_b = issue(client, "player-b")
        with connect(client, ticket_a) as player_a, connect(client, ticket_b) as player_b:
            initial_a = receive_initial(player_a)
            initial_b = receive_initial(player_b)
            assert initial_a["payload"]["revision"] == 0
            assert initial_b["payload"]["revision"] == 0
            assert initial_a["payload"]["capabilities"]["can_start_hand"] is True
            assert initial_b["payload"]["capabilities"]["can_start_hand"] is False
            ack, snapshot_a, snapshot_b = command_frames(
                player_a, player_b, start_message(str(uuid4()), 0), 1
            )
            assert ack["payload"]["accepted"] is True
            players_a = {
                p["player_id"]: p["hole_cards"]
                for p in snapshot_a["payload"]["table"]["active_hand"]["players"]
            }
            players_b = {
                p["player_id"]: p["hole_cards"]
                for p in snapshot_b["payload"]["table"]["active_hand"]["players"]
            }
            assert players_a["player-a"] is not None and players_a["player-b"] is None
            assert players_b["player-b"] is not None and players_b["player-a"] is None
            assert snapshot_a["payload"]["table"]["viewer_player_id"] == "player-a"
            assert snapshot_b["payload"]["table"]["viewer_player_id"] == "player-b"
            assert (
                sum(
                    frame["payload"]["table"]["viewer_legal_actions"] is not None
                    for frame in (snapshot_a, snapshot_b)
                )
                == 1
            )
            assert "remaining_deck" not in repr(snapshot_a)

            snapshots = {"player-a": snapshot_a, "player-b": snapshot_b}
            revision = 1
            for kind in ("call", "check", *("check" for _ in range(6))):
                current = snapshots["player-a"]
                hand = current["payload"]["table"]["active_hand"]
                actor = next(
                    p["player_id"]
                    for p in hand["players"]
                    if p["seat"] == hand["current_actor_seat"]
                )
                sender, other = (
                    (player_a, player_b) if actor == "player-a" else (player_b, player_a)
                )
                revision += 1
                action_ack, own_snapshot, other_snapshot = command_frames(
                    sender,
                    other,
                    action_message(str(uuid4()), revision - 1, current, kind),
                    revision,
                )
                assert action_ack["payload"]["accepted"] is True
                snapshots[actor] = own_snapshot
                snapshots["player-b" if actor == "player-a" else "player-a"] = other_snapshot

            result = snapshots["player-a"]["payload"]["table"]["completed_hand"]
            assert revision == 9
            assert {item["player_id"]: item["amount"] for item in result["final_stacks"]} == {
                "player-a": 100,
                "player-b": 100,
            }
            advance = {
                "version": 1,
                "type": "table.advance_hand",
                "command_id": str(uuid4()),
                "expected_revision": 9,
                "payload": {},
            }
            _, advanced_a, advanced_b = command_frames(player_a, player_b, advance, 10)
            second_ack, second_a, second_b = command_frames(
                player_a, player_b, start_message(str(uuid4()), 10, dealer=5), 11
            )
            assert second_ack["payload"]["accepted"] is True
            assert second_a["payload"]["table"]["active_hand"]["hand_sequence"] == 2
            assert second_b["payload"]["table"]["active_hand"]["hand_id"] == "hand-2"
            assert advanced_a["payload"]["revision"] == advanced_b["payload"]["revision"] == 10


def test_ticket_origin_expiry_and_single_use() -> None:
    with TestClient(enabled_app()) as client:
        valid = issue(client, "player-a")
        with pytest.raises(WebSocketDisconnect) as invalid_origin:
            with client.websocket_connect(
                f"/ws/tables/demo?ticket={valid}", headers={"origin": "https://evil.test"}
            ):
                pass
        assert invalid_origin.value.code == 4403
        wrong_table = issue(client, "player-a")
        with pytest.raises(WebSocketDisconnect) as wrong:
            with connect(client, wrong_table, table="other"):
                pass
        assert wrong.value.code == 4401
        expired = issue(client, "player-a", ttl=-1)
        with pytest.raises(WebSocketDisconnect) as expired_error:
            with connect(client, expired):
                pass
        assert expired_error.value.code == 4401
        single_use = issue(client, "player-a")
        with connect(client, single_use) as websocket:
            receive_initial(websocket)
        with pytest.raises(WebSocketDisconnect) as reused:
            with connect(client, single_use):
                pass
        assert reused.value.code == 4401


def test_protocol_validation_retry_and_commit_failure() -> None:
    with TestClient(enabled_app(max_message_bytes=512)) as client:
        ticket = issue(client, "player-a", admin=True)
        with connect(client, ticket) as websocket:
            receive_initial(websocket)
            websocket.send_text("not-json")
            assert websocket.receive_json()["payload"]["code"] == "malformed_json"
            websocket.send_json({"version": 2, "type": "table.snapshot.request", "payload": {}})
            assert websocket.receive_json()["payload"]["code"] == "unsupported_version"
            websocket.send_json({"version": 1, "type": "unknown", "payload": {}})
            assert websocket.receive_json()["payload"]["code"] == "unknown_message_type"
            websocket.send_json(
                {
                    "version": 1,
                    "type": "table.action",
                    "command_id": str(uuid4()),
                    "expected_revision": 0,
                    "payload": {
                        "hand_id": "x",
                        "hand_sequence": 1,
                        "kind": "call",
                        "amount": None,
                        "player_id": "player-b",
                    },
                }
            )
            assert websocket.receive_json()["payload"]["code"] == "invalid_message"
            command_id = str(uuid4())
            message = start_message(command_id, 0)
            websocket.send_json(message)
            frames = [websocket.receive_json(), websocket.receive_json()]
            ack = next(frame for frame in frames if frame["type"] == "command.ack")
            assert ack["payload"]["revision"] == 1
            websocket.send_json(message)
            assert websocket.receive_json()["payload"]["revision"] == 1
            changed = start_message(command_id, 0)
            changed["payload"]["big_blind"] = 20
            websocket.send_json(changed)
            assert websocket.receive_json()["payload"]["code"] == "command_id_reused"

        failure_ticket = issue(client, "player-b", admin=True)
        client.app.state.multiplayer.store.fail_next_commit = True
        with connect(client, failure_ticket) as failed:
            assert receive_initial(failed)["payload"]["revision"] == 1
            failed.send_json(
                {
                    "version": 1,
                    "type": "table.action",
                    "command_id": str(uuid4()),
                    "expected_revision": 1,
                    "payload": {
                        "hand_id": "hand-1",
                        "hand_sequence": 1,
                        "kind": "fold",
                        "amount": None,
                    },
                }
            )
            failure_ack = failed.receive_json()
            assert failure_ack["type"] == "command.ack"
            assert failure_ack["payload"]["code"] == "store_unavailable"


def test_reconnect_with_fresh_ticket_and_explicit_snapshot_request() -> None:
    with TestClient(enabled_app()) as client:
        first_ticket = issue(client, "player-a", admin=True)
        with connect(client, first_ticket) as first:
            receive_initial(first)
            first.send_json(start_message(str(uuid4()), 0))
            frames = [first.receive_json(), first.receive_json()]
            assert any(
                frame["type"] == "table.snapshot" and frame["payload"]["revision"] == 1
                for frame in frames
            )
        fresh = issue(client, "player-a", admin=True)
        with connect(client, fresh) as reconnected:
            assert reconnected.receive_json()["payload"]["revision"] == 1
            reconnected.send_json({"version": 1, "type": "table.snapshot.request", "payload": {}})
            explicit = reconnected.receive_json()
            assert explicit["type"] == "table.snapshot"
            assert explicit["payload"]["revision"] == 1


def test_same_revision_commands_have_one_winner_and_admin_is_trusted() -> None:
    with TestClient(enabled_app()) as client:
        ticket_a = issue(client, "player-a", admin=True)
        ticket_b = issue(client, "player-b", admin=True)
        with connect(client, ticket_a) as player_a, connect(client, ticket_b) as player_b:
            receive_initial(player_a)
            receive_initial(player_b)
            player_a.send_json(start_message(str(uuid4()), 0))
            player_b.send_json(start_message(str(uuid4()), 0, dealer=5))

            def receive_ack(websocket: Any) -> dict[str, Any]:
                while True:
                    frame = websocket.receive_json()
                    if frame["type"] == "command.ack":
                        return frame

            ack_a = receive_ack(player_a)
            ack_b = receive_ack(player_b)
            assert sorted((ack_a["payload"]["accepted"], ack_b["payload"]["accepted"])) == [
                False,
                True,
            ]
            rejected = ack_a if not ack_a["payload"]["accepted"] else ack_b
            assert rejected["payload"]["code"] == "stale_revision"
            assert rejected["payload"]["revision"] == 1

        player_ticket = issue(client, "player-b")
        with connect(client, player_ticket) as player:
            assert receive_initial(player)["payload"]["revision"] == 1
            player.send_json(
                {
                    "version": 1,
                    "type": "table.advance_hand",
                    "command_id": str(uuid4()),
                    "expected_revision": 1,
                    "payload": {},
                }
            )
            denied = player.receive_json()
            assert denied["type"] == "command.ack"
            assert denied["payload"]["accepted"] is False
            assert denied["payload"]["code"] == "unauthorized"
            assert denied["payload"]["revision"] == 1


def test_missing_ticket_and_oversized_message_fail_safely() -> None:
    with TestClient(enabled_app(max_message_bytes=64)) as client:
        with pytest.raises(WebSocketDisconnect) as missing:
            with client.websocket_connect("/ws/tables/demo", headers={"origin": ORIGIN}):
                pass
        assert missing.value.code == 4401
        ticket = issue(client, "player-a")
        with connect(client, ticket) as websocket:
            receive_initial(websocket)
            websocket.send_text("x" * 65)
            error = websocket.receive_json()
            assert error["type"] == "protocol.error"
            assert error["payload"]["code"] == "message_too_large"
            with pytest.raises(WebSocketDisconnect) as closed:
                websocket.receive_json()
            assert closed.value.code == 1009
