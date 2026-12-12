"""Migrate and test Feature 006 only inside a verified temporary schema."""

import os
import secrets
import subprocess
import sys

from dotenv import dotenv_values
from sqlalchemy import create_engine, event, text

from app.auth.service import normalize_database_url


def main() -> int:
    raw = dotenv_values(".env").get("DATABASE_URL")
    if not raw:
        raise RuntimeError("DATABASE_URL is missing")
    schema = f"feature006_test_{secrets.token_hex(8)}"
    engine = create_engine(normalize_database_url(raw), pool_pre_ping=True)
    quoted = engine.dialect.identifier_preparer.quote(schema)
    created = False
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text(f"CREATE SCHEMA {quoted}"))
        created = True
        migration_environment = os.environ.copy()
        migration_environment["DATABASE_URL"] = engine.url.render_as_string(hide_password=False)
        migration_environment["ALEMBIC_SCHEMA"] = schema
        environment = migration_environment.copy()
        environment["DATABASE_URL"] = engine.url.render_as_string(hide_password=False)
        environment["FEATURE006_TEST_DATABASE_URL"] = environment["DATABASE_URL"]
        environment["FEATURE006_TEST_SCHEMA"] = schema
        migrated = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            env=migration_environment,
            check=False,
        )
        if migrated.returncode:
            return migrated.returncode
        with engine.connect() as connection:
            tables = connection.execute(
                text(
                    "select count(table_name) from information_schema.tables "
                    "where table_schema=:schema and table_name='auth_accounts'"
                ),
                {"schema": schema},
            ).scalar_one()
            if tables != 1:
                raise RuntimeError("migrations did not remain inside the isolated schema")
        isolated_engine = create_engine(normalize_database_url(raw), pool_pre_ping=True)

        @event.listens_for(isolated_engine, "checkout")
        def set_search_path(dbapi_connection: object, _: object, __: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            try:
                cursor.execute(f"SET search_path TO {quoted}")
            finally:
                cursor.close()

        with isolated_engine.connect() as connection:
            if connection.execute(text("select current_schema() ")).scalar_one() != schema:
                raise RuntimeError("temporary schema routing could not be verified")
            if connection.execute(text("select to_regclass('auth_accounts')")).scalar_one() is None:
                raise RuntimeError("isolated migrations are not visible through schema routing")
        isolated_engine.dispose()
        targets = sys.argv[1:] or [
            "tests/wallet/test_postgresql_wallet.py",
            "tests/wallet/test_postgresql_lifecycle.py",
        ]
        return subprocess.run(
            [sys.executable, "-m", "pytest", *targets, "-v"],
            env=environment,
            check=False,
        ).returncode
    finally:
        if created:
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                connection.execute(text(f"DROP SCHEMA {quoted} CASCADE"))
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
