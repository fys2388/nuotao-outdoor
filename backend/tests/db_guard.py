"""Fail-closed guard for destructive PostgreSQL test operations.

The B2 verification needed a clean schema per test. An unguarded
``DROP SCHEMA public CASCADE`` is dangerous because a mis-pointed
``TEST_DATABASE_URL`` would delete a real database's ``public`` schema.

Every destructive step therefore goes through :func:`open_test_schema`, which
refuses unless the target can be *proven* disposable:

* ``APP_ENV`` is not production;
* ``ALLOW_SCHEMA_RESET=1`` is set explicitly;
* ``EXPECTED_TEST_DATABASE`` is set and matches the connected database;
* the database name ends with ``_test`` and contains no production token;
* the host is inside ``TEST_DATABASE_HOST_ALLOWLIST`` when that is set.

It also avoids ``DROP SCHEMA public`` entirely: each run works inside its own
``TEST_SCHEMA`` and only that schema is dropped and recreated.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from sqlalchemy import text

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

ALLOW_SCHEMA_RESET = "ALLOW_SCHEMA_RESET"
EXPECTED_TEST_DATABASE = "EXPECTED_TEST_DATABASE"
TEST_DATABASE_HOST_ALLOWLIST = "TEST_DATABASE_HOST_ALLOWLIST"
TEST_SCHEMA = "TEST_SCHEMA"

REQUIRED_SUFFIX = "_test"
FORBIDDEN_TOKENS = ("prod", "production")
FORBIDDEN_SCHEMAS = frozenset({"public", "pg_catalog", "information_schema"})
PRODUCTION_ENVS = frozenset({"production", "prod"})
DEFAULT_TEST_SCHEMA = "oms_test_schema"


class UnsafeTestDatabaseError(RuntimeError):
    """The target database cannot be proven disposable, so the reset is refused."""


@dataclass(frozen=True, slots=True)
class GuardDecision:
    """What the guard verified, for logging and test assertions."""

    dsn: str
    database: str
    schema: str
    host: str | None


def _database_from_dsn(dsn: str) -> str:
    return (urlparse(dsn).path or "").lstrip("/")


def _host_from_dsn(dsn: str) -> str | None:
    return urlparse(dsn).hostname


def assert_reset_allowed() -> None:
    """Check the environment opt-in flags before touching any connection."""
    app_env = (os.environ.get("APP_ENV") or "").strip().lower()
    if app_env in PRODUCTION_ENVS:
        raise UnsafeTestDatabaseError(
            "destructive PostgreSQL tests are refused when APP_ENV is production"
        )
    if os.environ.get(ALLOW_SCHEMA_RESET) != "1":
        raise UnsafeTestDatabaseError(
            f"{ALLOW_SCHEMA_RESET}=1 is required before any destructive "
            "PostgreSQL test; refusing the whole run rather than skipping the reset"
        )


def assert_expected_database(dsn: str) -> str:
    """Compare the DSN database against the declared disposable name."""
    expected = (os.environ.get(EXPECTED_TEST_DATABASE) or "").strip()
    if not expected:
        raise UnsafeTestDatabaseError(
            f"{EXPECTED_TEST_DATABASE} must be set to the disposable database name"
        )

    actual = _database_from_dsn(dsn)
    if actual != expected:
        raise UnsafeTestDatabaseError(
            f"dsn database {actual!r} does not match "
            f"{EXPECTED_TEST_DATABASE}={expected!r}"
        )
    if not actual.endswith(REQUIRED_SUFFIX):
        raise UnsafeTestDatabaseError(
            f"database {actual!r} must end with {REQUIRED_SUFFIX!r}"
        )

    lowered = actual.lower()
    for token in FORBIDDEN_TOKENS:
        if token in lowered:
            raise UnsafeTestDatabaseError(
                f"database {actual!r} contains {token!r} and looks like production"
            )
    return actual


def assert_host_allowed(dsn: str) -> None:
    """Reject hosts outside the declared allowlist."""
    allowlist = os.environ.get(TEST_DATABASE_HOST_ALLOWLIST) or ""
    allowed = {item.strip().lower() for item in allowlist.split(",") if item.strip()}
    if not allowed:
        return
    host = (_host_from_dsn(dsn) or "").lower()
    if host not in allowed:
        raise UnsafeTestDatabaseError(
            f"host {host!r} is not in {TEST_DATABASE_HOST_ALLOWLIST}"
        )


def assert_schema_name(schema: str) -> str:
    """A disposable schema may not be a system or shared schema."""
    if not schema:
        raise UnsafeTestDatabaseError("test schema name must not be empty")
    if schema in FORBIDDEN_SCHEMAS:
        raise UnsafeTestDatabaseError(
            f"refusing to use {schema!r} as a disposable test schema"
        )
    return schema


async def assert_server_database(connection: AsyncConnection, expected: str) -> str:
    """Ask the server which database is actually connected."""
    actual = (await connection.execute(text("SELECT current_database()"))).scalar_one()
    if actual != expected:
        raise UnsafeTestDatabaseError(
            f"server reports database {actual!r}, expected {expected!r}"
        )
    return actual


async def verify_guard(dsn: str, engine: AsyncEngine) -> GuardDecision:
    """Run every check and return what was verified."""
    assert_reset_allowed()
    expected = assert_expected_database(dsn)
    assert_host_allowed(dsn)
    schema = assert_schema_name(
        (os.environ.get(TEST_SCHEMA) or DEFAULT_TEST_SCHEMA).strip()
    )
    async with engine.connect() as connection:
        database = await assert_server_database(connection, expected)
    return GuardDecision(
        dsn=dsn,
        database=database,
        schema=schema,
        host=_host_from_dsn(dsn),
    )


@asynccontextmanager
async def open_test_schema(engine: AsyncEngine, dsn: str) -> AsyncIterator[GuardDecision]:
    """Drop and recreate only the dedicated test schema.

    Nothing outside ``TEST_SCHEMA`` is touched, so even a mistake inside the
    disposable database cannot remove another application's tables. The caller
    is responsible for setting ``search_path`` inside its own transactions,
    because a session-level ``SET`` does not outlive the connection checkout.
    """
    decision = await verify_guard(dsn, engine)
    schema = decision.schema
    async with engine.begin() as connection:
        await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    yield decision
