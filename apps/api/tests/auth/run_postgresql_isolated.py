"""Run destructive auth concurrency tests only in a verified temporary schema."""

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
    schema = f"feature005_test_{secrets.token_hex(8)}"
    engine = create_engine(normalize_database_url(raw), pool_pre_ping=True)
    quoted = engine.dialect.identifier_preparer.quote(schema)
    created = False
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text(f"CREATE SCHEMA {quoted}"))
        created = True
        test_url = engine.url.render_as_string(hide_password=False)
        print({"isolated_schema": True, "schema_prefix": "feature005_test_"})
        environment = os.environ.copy()
        environment["AUTH_TEST_DATABASE_URL"] = test_url
        environment["AUTH_TEST_SCHEMA"] = schema
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/auth/test_postgresql_auth.py", "-v"],
            env=environment,
            check=False,
        )
        return result.returncode
    finally:
        if created:
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                connection.execute(text(f"DROP SCHEMA {quoted} CASCADE"))
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
