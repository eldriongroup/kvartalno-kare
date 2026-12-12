"""Deterministic loopback-only Feature 004 browser-test server."""

from pathlib import Path

import uvicorn

from app.auth.api import AuthSettings
from app.auth.models import Base
from app.auth.service import AuthService
from app.main import create_app
from app.realtime.runtime import MultiplayerSettings

TICKET_FILE = Path(__file__).parents[2] / "web-e2e" / ".local-tickets.json"
AUTH_DATABASE = Path(__file__).parents[2] / "web-e2e" / ".auth-e2e.db"
AUTH_DATABASE.unlink(missing_ok=True)
database_url = f"sqlite:///{AUTH_DATABASE}"
setup = AuthService(database_url)
Base.metadata.create_all(setup.engine)
setup.bootstrap_admin("admin", "admin test passphrase")
_, admin = setup.login("admin", "admin test passphrase")
invitation = setup.create_invitation(admin)
setup.redeem_signup(invitation, "player", "player test passphrase", None)
setup.seat_account("admin", "demo", "player-a", 1)
setup.seat_account("player", "demo", "player-b", 5)
_, player = setup.login("player", "player test passphrase")
setup.admin_credit(
    admin,
    account_id=admin.account_id,
    amount=200,
    reason="E2E fixture",
    operation_id="00000000-0000-0000-0000-000000000001",
)
setup.admin_credit(
    admin,
    account_id=player.account_id,
    amount=200,
    reason="E2E fixture",
    operation_id="00000000-0000-0000-0000-000000000002",
)
setup.buy_in(
    admin,
    table_id="demo",
    amount=100,
    operation_id="00000000-0000-0000-0000-000000000003",
    minimum=20,
    maximum=100,
    between_hands=True,
)
setup.buy_in(
    player,
    table_id="demo",
    amount=100,
    operation_id="00000000-0000-0000-0000-000000000004",
    minimum=20,
    maximum=100,
    between_hands=True,
)
setup.close()

app = create_app(
    MultiplayerSettings(
        enabled=True,
        allowed_origins=("http://localhost:4200",),
        ticket_file=str(TICKET_FILE),
        local_funding_database_url=database_url,
    ),
    deterministic_tests=True,
    auth_settings=AuthSettings(database_url, ("http://localhost:4200",)),
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
