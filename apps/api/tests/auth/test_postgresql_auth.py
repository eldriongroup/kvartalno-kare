import os
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import event, text

from app.auth.models import Base
from app.auth.service import AuthError, AuthService

DATABASE_URL = os.getenv("AUTH_TEST_DATABASE_URL")
TEST_SCHEMA = os.getenv("AUTH_TEST_SCHEMA")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL
    or not TEST_SCHEMA
    or re.fullmatch(r"feature005_test_[0-9a-f]{16}", TEST_SCHEMA) is None,
    reason="an isolated Feature 005 PostgreSQL test schema is required",
)


def test_postgresql_concurrent_invitation_redemption_is_atomic() -> None:
    assert DATABASE_URL is not None
    assert TEST_SCHEMA is not None
    service = AuthService(DATABASE_URL)
    quoted_schema = f'"{TEST_SCHEMA}"'

    @event.listens_for(service.engine, "checkout")
    def set_isolated_search_path(dbapi_connection: object, _: object, __: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        try:
            cursor.execute(f"SET search_path TO {quoted_schema}")
        finally:
            cursor.close()

    service.engine.dispose()
    with service.engine.connect() as connection:
        assert connection.execute(text("select current_schema()")).scalar_one() == TEST_SCHEMA
    Base.metadata.drop_all(service.engine)
    Base.metadata.create_all(service.engine)
    try:
        service.bootstrap_admin("admin", "correct horse battery")
        _, admin = service.login("admin", "correct horse battery")
        token = service.create_invitation(admin)

        def redeem(username: str) -> bool:
            try:
                service.redeem_signup(token, username, "another safe passphrase", None)
                return True
            except AuthError:
                return False

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(redeem, ("player_one", "player_two")))
        assert sorted(outcomes) == [False, True]
    finally:
        Base.metadata.drop_all(service.engine)
        service.close()
