"""Migrate and test Feature 006 only inside a verified temporary schema."""

import os
import secrets
import subprocess
import sys

from dotenv import dotenv_values
from sqlalchemy import create_engine, text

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
        environment = os.environ.copy()
        environment["DATABASE_URL"] = engine.url.render_as_string(hide_password=False)
        environment["ALEMBIC_SCHEMA"] = schema
        environment["FEATURE006_TEST_DATABASE_URL"] = environment["DATABASE_URL"]
        environment["FEATURE006_TEST_SCHEMA"] = schema
        migrated = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            env=environment,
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
        return subprocess.run(
            [sys.executable, "-m", "pytest", "tests/wallet/test_postgresql_wallet.py", "-v"],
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
