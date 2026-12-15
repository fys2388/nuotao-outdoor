"""Guard tests for destructive PostgreSQL test operations.

Every refusal path is exercised here so the guard can be trusted before any
schema reset runs. The success path needs a real disposable database and is
skipped when none is configured.
"""

from __future__ import annotations

import pytest

from tests import db_guard


@pytest.fixture(autouse=True)
def _clean_guard_env(monkeypatch):
    """Start every test from an explicit, empty guard configuration."""
    for name in (
        db_guard.ALLOW_SCHEMA_RESET,
        db_guard.EXPECTED_TEST_DATABASE,
        db_guard.TEST_DATABASE_HOST_ALLOWLIST,
        db_guard.TEST_SCHEMA,
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APP_ENV", "test")
    yield


def _allow(monkeypatch, **overrides):
    monkeypatch.setenv(db_guard.ALLOW_SCHEMA_RESET, "1")
    monkeypatch.setenv(db_guard.EXPECTED_TEST_DATABASE, "oms_test")
    for key, value in overrides.items():
        monkeypatch.setenv(key, value)


# --------------------------------------------------------------------------- #
# Refusal paths
# --------------------------------------------------------------------------- #


def test_reset_requires_the_opt_in_flag(monkeypatch):
    """Without ALLOW_SCHEMA_RESET=1 the whole run is refused."""
    monkeypatch.setenv(db_guard.EXPECTED_TEST_DATABASE, "oms_test")
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="ALLOW_SCHEMA_RESET"):
        db_guard.assert_reset_allowed()


def test_reset_is_refused_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    _allow(monkeypatch)
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="production"):
        db_guard.assert_reset_allowed()


def test_database_must_be_declared(monkeypatch):
    monkeypatch.setenv(db_guard.ALLOW_SCHEMA_RESET, "1")
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="EXPECTED_TEST_DATABASE"):
        db_guard.assert_expected_database("postgresql+asyncpg://u:p@h/oms_test")


def test_database_name_must_end_with_test_suffix(monkeypatch):
    _allow(monkeypatch, **{db_guard.EXPECTED_TEST_DATABASE: "oms"})
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="_test"):
        db_guard.assert_expected_database("postgresql+asyncpg://u:p@h/oms")


def test_database_name_rejects_production_tokens(monkeypatch):
    _allow(monkeypatch, **{db_guard.EXPECTED_TEST_DATABASE: "prod_test"})
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="prod"):
        db_guard.assert_expected_database("postgresql+asyncpg://u:p@h/prod_test")


def test_dsn_database_must_match_the_declaration(monkeypatch):
    _allow(monkeypatch)
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="does not match"):
        db_guard.assert_expected_database("postgresql+asyncpg://u:p@h/other_test")


def test_undeclared_host_is_refused(monkeypatch):
    _allow(monkeypatch, **{db_guard.TEST_DATABASE_HOST_ALLOWLIST: "127.0.0.1"})
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="ALLOWLIST"):
        db_guard.assert_host_allowed("postgresql+asyncpg://u:p@evil.example/oms_test")


def test_system_schema_cannot_be_used_as_the_test_schema():
    for schema in ("public", "pg_catalog", "information_schema"):
        with pytest.raises(db_guard.UnsafeTestDatabaseError, match="disposable"):
            db_guard.assert_schema_name(schema)


def test_empty_schema_name_is_refused():
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="must not be empty"):
        db_guard.assert_schema_name("")


def test_default_schema_is_dedicated(monkeypatch):
    _allow(monkeypatch)
    decision = db_guard.assert_schema_name(
        db_guard.os.environ.get(db_guard.TEST_SCHEMA) or db_guard.DEFAULT_TEST_SCHEMA
    )
    assert decision == db_guard.DEFAULT_TEST_SCHEMA
    assert decision != "public"


# --------------------------------------------------------------------------- #
# Success path — needs a disposable PostgreSQL database
# --------------------------------------------------------------------------- #


def _postgres_available() -> bool:
    import os

    return bool(os.environ.get("TEST_DATABASE_URL"))


@pytest.mark.skipif(
    not _postgres_available(),
    reason="needs TEST_DATABASE_URL pointing at a disposable database",
)
def test_guard_passes_for_a_declared_disposable_database():
    import asyncio
    import os

    from sqlalchemy.ext.asyncio import create_async_engine

    dsn = os.environ["TEST_DATABASE_URL"]
    expected = db_guard._database_from_dsn(dsn)

    async def _run():
        engine = create_async_engine(dsn)
        try:
            os.environ[db_guard.ALLOW_SCHEMA_RESET] = "1"
            os.environ[db_guard.EXPECTED_TEST_DATABASE] = expected
            os.environ[db_guard.TEST_SCHEMA] = "oms_guard_probe"
            os.environ.setdefault("APP_ENV", "test")
            try:
                async with db_guard.open_test_schema(engine, dsn) as decision:
                    return decision
            finally:
                os.environ.pop(db_guard.ALLOW_SCHEMA_RESET, None)
                os.environ.pop(db_guard.EXPECTED_TEST_DATABASE, None)
                os.environ.pop(db_guard.TEST_SCHEMA, None)
        finally:
            await engine.dispose()

    decision = asyncio.run(_run())
    assert decision.database == expected
    assert decision.schema == "oms_guard_probe"
