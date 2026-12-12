from pathlib import Path

import pytest
from sqlalchemy import select

from app.auth.models import AccessSession, Base, Invitation
from app.auth.service import AuthError, AuthService


@pytest.fixture
def service(tmp_path: Path) -> AuthService:
    value = AuthService(f"sqlite:///{tmp_path / 'auth.db'}")
    Base.metadata.create_all(value.engine)
    yield value
    value.close()


def test_invitation_login_recovery_and_digests(service: AuthService) -> None:
    admin = service.bootstrap_admin("Admin", "correct horse battery")
    assert service.bootstrap_admin("admin", "ignored passphrase").id == admin.id
    admin_token, admin_identity = service.login("ADMIN", "correct horse battery")
    invite = service.create_invitation(admin_identity)
    player = service.redeem_signup(invite, "Player_One", "another safe passphrase", "clubs")
    with pytest.raises(AuthError, match="invalid_token"):
        service.redeem_signup(invite, "other", "another safe passphrase", None)
    player_token, player_identity = service.login("player_one", "another safe passphrase")
    recovery = service.create_invitation(admin_identity, recovery_username="player_one")
    with pytest.raises(AuthError, match="invalid_session"):
        service.authenticate(player_token)
    service.redeem_recovery(recovery, "replacement passphrase")
    with pytest.raises(AuthError, match="invalid_credentials"):
        service.login("player_one", "another safe passphrase")
    assert service.login("player_one", "replacement passphrase")[1].account_id == player.id
    with service._sessions() as db:  # noqa: SLF001 - persistence security assertion
        assert all(
            item.token_digest not in (invite, recovery) for item in db.scalars(select(Invitation))
        )
        assert all(
            item.token_digest not in (admin_token, player_token)
            for item in db.scalars(select(AccessSession))
        )
    assert player_identity.account_id == player.id


def test_player_cannot_issue_invitation_and_membership_is_server_owned(
    service: AuthService,
) -> None:
    service.bootstrap_admin("admin", "correct horse battery")
    _, admin_identity = service.login("admin", "correct horse battery")
    invite = service.create_invitation(admin_identity)
    service.redeem_signup(invite, "player", "another safe passphrase", None)
    _, player = service.login("player", "another safe passphrase")
    with pytest.raises(AuthError, match="forbidden"):
        service.create_invitation(player)
    with pytest.raises(AuthError, match="not_seated"):
        service.membership(player, "demo")
    service.seat_account("player", "demo", "player-b", 5)
    assert service.membership(player, "demo").player_id == "player-b"


def test_admin_wallet_credit_is_audited_and_idempotent(service: AuthService) -> None:
    service.bootstrap_admin("admin", "correct horse battery")
    _, admin = service.login("admin", "correct horse battery")
    invite = service.create_invitation(admin)
    account = service.redeem_signup(invite, "player", "another safe passphrase", None)
    _, player = service.login("player", "another safe passphrase")
    operation_id = "11111111-1111-1111-1111-111111111111"
    result = service.admin_credit(
        admin, account_id=account.id, amount=200, reason="MVP chips", operation_id=operation_id
    )
    assert result.balance == service.wallet_balance(player) == 200
    replay = service.admin_credit(
        admin, account_id=account.id, amount=200, reason="MVP chips", operation_id=operation_id
    )
    assert replay.replayed is True
    assert service.wallet_balance(player) == 200
    with pytest.raises(AuthError, match="operation_id_reused"):
        service.admin_credit(
            admin, account_id=account.id, amount=201, reason="MVP chips", operation_id=operation_id
        )
    with pytest.raises(AuthError, match="forbidden"):
        service.admin_credit(
            player,
            account_id=account.id,
            amount=1,
            reason="not allowed",
            operation_id="22222222-2222-2222-2222-222222222222",
        )


def test_buy_in_top_up_and_cash_out_conserve_wallet_chips(service: AuthService) -> None:
    service.bootstrap_admin("admin", "correct horse battery")
    _, admin = service.login("admin", "correct horse battery")
    account = service.redeem_signup(
        service.create_invitation(admin), "player", "another safe passphrase", None
    )
    _, player = service.login("player", "another safe passphrase")
    service.seat_account("player", "demo", "player-b", 5)
    service.admin_credit(
        admin,
        account_id=account.id,
        amount=200,
        reason="MVP chips",
        operation_id="credit",
    )
    bought = service.buy_in(
        player,
        table_id="demo",
        amount=20,
        operation_id="buy",
        minimum=20,
        maximum=100,
        between_hands=True,
    )
    assert (bought.wallet_balance, bought.stack) == (180, 20)
    topped = service.top_up(
        player,
        table_id="demo",
        amount=30,
        operation_id="top",
        maximum=100,
        between_hands=True,
    )
    assert (topped.wallet_balance, topped.stack) == (150, 50)
    cashed = service.cash_out(player, table_id="demo", operation_id="leave", between_hands=True)
    assert (cashed.wallet_balance, cashed.stack) == (200, 0)
    assert service.cash_out(
        player, table_id="demo", operation_id="leave", between_hands=True
    ).replayed
