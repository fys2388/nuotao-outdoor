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
        db_guard.TEST_DATABASE_PORT_ALLOWLIST,
        db_guard.TEST_SCHEMA,
        "DATABASE_URL",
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


def test_undeclared_port_is_refused(monkeypatch):
    """An allowlisted host is not proof that the port is disposable."""
    _allow(monkeypatch, **{db_guard.TEST_DATABASE_PORT_ALLOWLIST: "5432"})
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="PORT_ALLOWLIST"):
        db_guard.assert_port_allowed("postgresql+asyncpg://u:p@127.0.0.1:6543/oms_test")


def test_port_allowlist_must_contain_integers(monkeypatch):
    _allow(monkeypatch, **{db_guard.TEST_DATABASE_PORT_ALLOWLIST: "5432,abc"})
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="integers"):
        db_guard.assert_port_allowed("postgresql+asyncpg://u:p@127.0.0.1:5432/oms_test")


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
# B3-A R2 — the migration must target the database the guard verified
#
# These run without a database: every check happens before Alembic connects,
# which is exactly the property under test.
# --------------------------------------------------------------------------- #

_VERIFIED = "postgresql+asyncpg://u:p@127.0.0.1:5432/oms_test"


def test_migration_target_accepts_the_same_dsn(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", _VERIFIED)
    target = db_guard.assert_migration_target(_VERIFIED)
    assert target.database == "oms_test"
    assert target.host == "127.0.0.1"
    assert target.port == 5432


def test_migration_target_ignores_credentials_and_query(monkeypatch):
    """A rotated password is not a different database."""
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql://other:secret@127.0.0.1:5432/oms_test?ssl=true"
    )
    assert db_guard.assert_migration_target(_VERIFIED).database == "oms_test"


def test_migration_target_refuses_another_database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:5432/nuotao")
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="database differ"):
        db_guard.assert_migration_target(_VERIFIED)


def test_migration_target_refuses_another_host(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db.prod.example:5432/oms_test")
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="host differ"):
        db_guard.assert_migration_target(_VERIFIED)


def test_migration_target_refuses_another_port(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:6543/oms_test")
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="port differ"):
        db_guard.assert_migration_target(_VERIFIED)


def test_migration_target_refuses_an_undeclared_database(monkeypatch):
    """EXPECTED_TEST_DATABASE still has to match the verified DSN."""
    _allow(monkeypatch, **{db_guard.EXPECTED_TEST_DATABASE: "other_test"})
    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="does not match"):
        db_guard.assert_expected_database(_VERIFIED)


def test_unauthorised_guard_stops_before_alembic_starts(monkeypatch):
    """No opt-in flag means no migration, not a migration with a warning."""
    monkeypatch.setenv(db_guard.EXPECTED_TEST_DATABASE, "oms_test")
    started = False

    async def _attempt():
        nonlocal started
        async with db_guard.guarded_migration(object(), _VERIFIED):
            started = True

    import asyncio

    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="ALLOW_SCHEMA_RESET"):
        asyncio.run(_attempt())
    assert started is False


def test_mismatched_database_stops_before_alembic_starts(monkeypatch):
    _allow(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:5432/nuotao")
    started = False

    async def _attempt():
        nonlocal started
        async with db_guard.guarded_migration(object(), _VERIFIED):
            started = True

    import asyncio

    with pytest.raises(db_guard.UnsafeTestDatabaseError, match="DATABASE_URL"):
        asyncio.run(_attempt())
    assert started is False


def test_migration_attributes_carry_the_verified_dsn():
    decision = db_guard.GuardDecision(
        dsn=_VERIFIED,
        database="oms_test",
        schema="oms_test_schema",
        host="127.0.0.1",
        port=5432,
    )
    attributes = db_guard.migration_attributes(decision)
    assert attributes[db_guard.GUARD_VERIFIED_DSN] == _VERIFIED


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
