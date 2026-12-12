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
