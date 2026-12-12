from pathlib import Path

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.auth.api import AuthSettings
from app.auth.models import Base
from app.auth.service import AuthService
from app.main import create_app
from app.realtime.runtime import MultiplayerSettings


def test_authenticated_ticket_and_logout_close_active_socket(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'api.db'}"
    setup = AuthService(database_url)
    Base.metadata.create_all(setup.engine)
    account = setup.bootstrap_admin("admin", "correct horse battery")
    _, admin = setup.login("admin", "correct horse battery")
    setup.seat_account("admin", "demo", "player-a", 1)
    setup.admin_credit(
        admin,
        account_id=account.id,
        amount=20,
        reason="test funding",
        operation_id="credit",
    )
    setup.buy_in(
        admin,
        table_id="demo",
        amount=20,
        operation_id="buy-in",
        minimum=20,
        maximum=100,
        between_hands=True,
    )
    setup.close()
    app = create_app(
        MultiplayerSettings(enabled=True, allowed_origins=("http://localhost:4200",)),
        deterministic_tests=True,
        auth_settings=AuthSettings(database_url, ("http://localhost:4200",)),
    )
    with TestClient(app) as client:
        login = client.post(
            "/auth/login", json={"username": "admin", "password": "correct horse battery"}
        )
        assert login.status_code == 200
        access = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {access}"}
        ticket = client.post("/auth/gameplay-ticket", json={"table_id": "demo"}, headers=headers)
        assert ticket.status_code == 200
        with client.websocket_connect(
            f"/ws/tables/demo?ticket={ticket.json()['ticket']}",
            headers={"origin": "http://localhost:4200"},
        ) as websocket:
            assert websocket.receive_json()["type"] == "table.snapshot"
            assert client.post("/auth/logout", headers=headers).status_code == 204
            try:
                websocket.receive_json()
            except WebSocketDisconnect:
                pass
        assert (
            client.post(
                "/auth/gameplay-ticket", json={"table_id": "demo"}, headers=headers
            ).status_code
            == 401
        )
