"""``users`` must exist after ``alembic upgrade head``, with its MFA columns.

Why this module exists
----------------------
``User`` is the login model, but no revision created ``users``. ``0068`` only adds
MFA columns and skips when the table is absent, so a database built from
migrations alone had no ``users`` at all and ``init_db`` failed with
``relation "users" does not exist``. ``0101_users_table`` fixes that.

Two layers of evidence:

* static checks that need no database — the revision chain, the column list, the
  index name, and the fact that ``users`` is no longer excused by the schema
  parity allow-list. These run everywhere, including the default SQLite CI.
* PostgreSQL checks that run the real migration chain and inspect the result.
  They are skipped unless ``TEST_DATABASE_URL`` points at PostgreSQL, matching
  the convention in ``test_concurrency_approval_postgres.py``.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
VERSIONS = BACKEND / "alembic" / "versions"
MIGRATION = VERSIONS / "0101_users_table.py"
MFA_INDEX = "idx_users_mfa_enabled"
OWNER_MARKER = "nuotao.migration_owner=0101"

EXPECTED_COLUMNS = (
    "id",
    "username",
    "email",
    "full_name",
    "hashed_password",
    "role",
    "is_active",
    "last_login_at",
    "mfa_enabled",
    "mfa_secret",
    "mfa_backup_codes",
    "mfa_enabled_at",
    "created_at",
    "updated_at",
)
MFA_COLUMNS = ("mfa_enabled", "mfa_secret", "mfa_backup_codes", "mfa_enabled_at")


def _load_parity_module():
    spec = importlib.util.spec_from_file_location(
        "check_schema_parity_users", BACKEND / "scripts" / "check_schema_parity.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


parity = _load_parity_module()


def _postgres_url() -> str | None:
    url = os.environ.get("TEST_DATABASE_URL", "")
    if url.startswith(("postgresql+asyncpg://", "postgresql+psycopg://", "postgresql+psycopg2://")):
        return url
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return None


def _dsn_for(db: str) -> str:
    """Build a plain DSN for one database on the test server.

    Derived from TEST_DATABASE_URL rather than hard-coded: the ephemeral server
    allocates its own port, so a fixed number only works on whichever machine
    happened to get it.
    """
    base = _postgres_url()
    assert base, "TEST_DATABASE_URL must point at PostgreSQL for this test"
    for prefix in (
        "postgresql+asyncpg://",
        "postgresql+psycopg://",
        "postgresql+psycopg2://",
    ):
        if base.startswith(prefix):
            base = "postgresql://" + base[len(prefix) :]
            break
    head, _, _ = base.rpartition("/")
    return head + "/" + db


# --------------------------------------------------------------------------- #
# static checks                                                               #
# --------------------------------------------------------------------------- #


def test_migration_0101_exists_and_chains_onto_0100():
    """The new revision must sit directly on top of the current head."""
    assert MIGRATION.exists(), "migration 0101_users_table.py is missing"
    source = MIGRATION.read_text(encoding="utf-8")
    assert re.search(r'^revision\s*=\s*"0101"', source, re.M)
    assert re.search(r'^down_revision\s*=\s*"0100"', source, re.M)


def test_migration_0101_declares_every_model_column():
    """T3, statically: the create-table branch lists all fourteen columns."""
    source = MIGRATION.read_text(encoding="utf-8")
    for column in EXPECTED_COLUMNS:
        assert f'"{column}"' in source, column


def test_model_and_migration_agree_on_the_mfa_index_name():
    """T13: one index, one name — never ``ix_users_mfa_enabled`` as well."""
    import app.models  # noqa: F401
    from app.core.database import Base

    indexes = {i.name for i in Base.metadata.tables["users"].indexes}
    assert MFA_INDEX in indexes
    assert "ix_users_mfa_enabled" not in indexes
    assert MFA_INDEX in MIGRATION.read_text(encoding="utf-8")


def test_users_is_not_excused_by_the_parity_allow_list():
    """T11: the gap is fixed, so it must not appear in either allow-list."""
    assert "users" not in parity.MODEL_ONLY_ALLOWED
    assert "users" not in parity.MIGRATION_ONLY_ALLOWED


def test_system_settings_is_still_a_registered_known_gap():
    """Out of scope for this fix, and still reported rather than hidden."""
    assert "system_settings" in parity.MODEL_ONLY_ALLOWED


def test_0068_no_longer_claims_create_all_builds_the_table():
    """R8: the stale explanation was the reason this gap stayed invisible."""
    source = (VERSIONS / "0068_add_mfa_columns.py").read_text(encoding="utf-8")
    assert "create_all" not in source
    assert "0101" in source


def test_0068_execution_logic_and_chain_are_untouched():
    """Only the docstring may change: the guard and the revision stay as published.

    The assertions are quote-agnostic because ``ruff format`` normalises string
    quoting; the values are what must not change.
    """
    source = (VERSIONS / "0068_add_mfa_columns.py").read_text(encoding="utf-8")
    quoted = "['\"]"
    assert re.search(rf"^revision\s*=\s*{quoted}0068{quoted}", source, re.M)
    assert re.search(rf"^down_revision\s*=\s*{quoted}0067{quoted}", source, re.M)
    assert "if not _has_users_table():" in source
    assert re.search(rf"op\.add_column\(\s*{quoted}users{quoted}", source)


def test_downgrade_never_infers_ownership_from_the_row_count():
    """R5: an empty table is not evidence that this revision created it."""
    source = MIGRATION.read_text(encoding="utf-8")
    assert OWNER_MARKER in source
    assert "obj_description" in source
    # The refusal must come before the drop, and the marker check must exist.
    drop_at = source.index("op.drop_table(TABLE)")
    assert source.index("OWNER_MARKER") < drop_at
    assert source.index("_table_comment(bind)") < drop_at


def test_downgrade_locks_the_table_before_counting_rows():
    """Source review A: no window between the safety checks and the drop.

    ``SELECT count(*)`` only takes ACCESS SHARE, so a concurrent INSERT could
    commit between the count and ``DROP TABLE`` and the account would be deleted
    unseen. The exclusive lock has to come first.
    """
    source = MIGRATION.read_text(encoding="utf-8")
    downgrade_body = source[source.index("def downgrade()") :]
    lock_at = downgrade_body.index("_lock_table_for_drop(bind)")
    count_at = downgrade_body.index("_row_count(bind)")
    drop_at = downgrade_body.index("op.drop_table(TABLE)")
    assert lock_at < count_at < drop_at
    assert "IN ACCESS EXCLUSIVE MODE" in source


def test_owner_marker_is_written_only_when_this_revision_creates_the_table():
    """The marker is durable evidence, so it must not be set on a foreign table."""
    source = MIGRATION.read_text(encoding="utf-8")
    upgrade_body = source[source.index("def upgrade()") : source.index("def _table_comment")]
    # Every _mark_owner() call sits in a branch guarded by "table absent".
    assert upgrade_body.count("_mark_owner()") == 2
    assert upgrade_body.count("if not inspector.has_table(TABLE):") == 1
    assert "is_offline_mode()" in upgrade_body


# --------------------------------------------------------------------------- #
# PostgreSQL checks                                                           #
# --------------------------------------------------------------------------- #

pg = pytest.mark.skipif(_postgres_url() is None, reason="TEST_DATABASE_URL is not PostgreSQL")


def _split_dsn(url: str) -> tuple[str, str]:
    """Return ``(server_url_without_db, database_name)`` for asyncpg."""
    dsn = url
    for prefix in (
        "postgresql+asyncpg://",
        "postgresql+psycopg://",
        "postgresql+psycopg2://",
    ):
        if dsn.startswith(prefix):
            dsn = "postgresql://" + dsn[len(prefix) :]
            break
    head, _, tail = dsn.rpartition("/")
    return head + "/postgres", tail.split("?")[0]


async def _recreate_database(name: str) -> str:
    import asyncpg

    server, _ = _split_dsn(_postgres_url())
    conn = await asyncpg.connect(server)
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}"')
        await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()
    base, _ = _split_dsn(_postgres_url())
    return base.rsplit("/", 1)[0] + "/" + name


def _alembic(db_url: str, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND)
    env["DATABASE_URL"] = "postgresql+asyncpg://" + db_url.split("://", 1)[1]
    env["JWT_SECRET_KEY"] = "test-secret-key-for-unit-tests-only-0123456789abcdef"
    env["APP_ENV"] = "test"
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("TEST_DATABASE_URL", None)
    env.pop("ALLOW_SCHEMA_RESET", None)
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def _fetch(db_url: str, sql: str):
    import asyncpg

    async def go():
        conn = await asyncpg.connect(db_url)
        try:
            return await conn.fetch(sql)
        finally:
            await conn.close()

    return asyncio.run(go())


def _execute(db_url: str, *statements: str) -> None:
    import asyncpg

    async def go():
        conn = await asyncpg.connect(db_url)
        try:
            for statement in statements:
                await conn.execute(statement)
        finally:
            await conn.close()

    asyncio.run(go())


def _scalar(db_url: str, sql: str):
    rows = _fetch(db_url, sql)
    return rows[0][0] if rows else None


@pg
def test_fresh_database_gets_users_with_every_column_and_index(tmp_path):
    """T1/T3/T7: a migration-only database must end up with a usable ``users``."""
    db_url = asyncio.run(_recreate_database("oms_test_users0101_fresh"))
    try:
        first = _alembic(db_url, "upgrade", "head")
        assert first.returncode == 0, (first.stdout or "") + (first.stderr or "")

        columns = [
            r["column_name"]
            for r in _fetch(
                db_url,
                "select column_name from information_schema.columns "
                "where table_schema='public' and table_name='users' "
                "order by ordinal_position",
            )
        ]
        assert tuple(columns) == EXPECTED_COLUMNS

        indexes = {
            r["indexname"]
            for r in _fetch(
                db_url,
                "select indexname from pg_indexes where schemaname='public' and tablename='users'",
            )
        }
        assert {MFA_INDEX, "ix_users_email", "ix_users_username", "users_pkey"} <= indexes

        assert _scalar(db_url, "select version_num from alembic_version") == "0101"

        # T7: running it again must be a no-op, not an error.
        second = _alembic(db_url, "upgrade", "head")
        assert second.returncode == 0, (second.stdout or "") + (second.stderr or "")
        assert _scalar(
            db_url,
            "select count(*) from information_schema.columns where table_schema='public' and table_name='users'",
        ) == len(EXPECTED_COLUMNS)
    finally:
        asyncio.run(_recreate_database("oms_test_users0101_fresh"))


@pg
def test_partial_mfa_columns_are_completed_without_touching_rows(tmp_path):
    """T6/T14: a table at 0100 missing some MFA columns is filled in place."""
    db_url = asyncio.run(_recreate_database("oms_test_users0101_partial"))
    try:
        base = _alembic(db_url, "upgrade", "0100")
        assert base.returncode == 0, (base.stdout or "") + (base.stderr or "")
        _execute(
            db_url,
            "create table users ("
            " id uuid primary key, username varchar(50) not null, email varchar(255),"
            " full_name varchar(100), hashed_password varchar(255) not null,"
            " role varchar(50) not null, is_active boolean not null,"
            " last_login_at timestamptz, created_at timestamptz not null default now(),"
            " updated_at timestamptz not null default now(),"
            " mfa_enabled boolean not null)",
            "insert into users (id, username, hashed_password, role, is_active, mfa_enabled)"
            " values (gen_random_uuid(), 'partial', 'hash', 'admin', true, false)",
        )

        upgraded = _alembic(db_url, "upgrade", "head")
        assert upgraded.returncode == 0, (upgraded.stdout or "") + (upgraded.stderr or "")

        columns = {
            r["column_name"]
            for r in _fetch(
                db_url,
                "select column_name from information_schema.columns where table_schema='public' and table_name='users'",
            )
        }
        assert set(MFA_COLUMNS) <= columns
        assert _scalar(db_url, "select count(*) from users") == 1
        assert _scalar(db_url, "select username from users") == "partial"

        # T14: pretend the revision never completed and run it again.
        _execute(db_url, "update alembic_version set version_num = '0100'")
        rerun = _alembic(db_url, "upgrade", "head")
        assert rerun.returncode == 0, (rerun.stdout or "") + (rerun.stderr or "")
        assert _scalar(db_url, "select count(*) from users") == 1
    finally:
        asyncio.run(_recreate_database("oms_test_users0101_partial"))


@pg
def test_a_create_all_table_keeps_its_rows_and_gains_the_mfa_index():
    """T4: a table built from the model is completed, never rebuilt.

    The database is a real one: upgraded to 0100, given a ``users`` table by
    explicit SQL with one account, then upgraded to head.
    """
    name = "oms_test_users0101_t4"
    db_url = asyncio.run(_recreate_database(name))
    try:
        assert _alembic(db_url, "upgrade", "0100").returncode == 0
        _execute(
            db_url,
            "create table users ("
            " id uuid primary key, username varchar(50) not null, email varchar(255),"
            " full_name varchar(100), hashed_password varchar(255) not null,"
            " role varchar(50) not null, is_active boolean not null,"
            " last_login_at timestamptz, created_at timestamptz not null default now(),"
            " updated_at timestamptz not null default now(),"
            " mfa_enabled boolean not null, mfa_secret varchar(64),"
            " mfa_backup_codes jsonb, mfa_enabled_at timestamptz)",
            "create unique index ix_users_username on users (username)",
            "create unique index ix_users_email on users (email)",
            "insert into users (id, username, email, hashed_password, role, is_active,"
            " mfa_enabled) values (gen_random_uuid(), 'legacy', 'legacy@example.com',"
            " 'hash', 'admin', true, false)",
        )

        upgraded = _alembic(db_url, "upgrade", "head")
        assert upgraded.returncode == 0, (upgraded.stdout or "") + (upgraded.stderr or "")

        assert _scalar(db_url, "select username from users") == "legacy"
        assert _scalar(db_url, "select count(*) from users") == 1
        indexes = {
            r["indexname"]
            for r in _fetch(
                db_url,
                "select indexname from pg_indexes where schemaname='public' and tablename='users'",
            )
        }
        assert MFA_INDEX in indexes
        # A table this revision did not create must not be marked as its own.
        assert _scalar(db_url, "select obj_description('public.users'::regclass, 'pg_class')") is None
    finally:
        asyncio.run(_recreate_database(name))


@pg
def test_a_table_that_predates_0068_does_not_get_duplicate_mfa_columns():
    """T5: 0068 adds the columns, then 0101 must not add them a second time.

    Built from a real database: upgraded to 0067, given a ``users`` table without
    MFA columns, then upgraded through 0068 to head.
    """
    name = "oms_test_users0101_t5"
    db_url = asyncio.run(_recreate_database(name))
    try:
        assert _alembic(db_url, "upgrade", "0067").returncode == 0
        _execute(
            db_url,
            "create table users ("
            " id uuid primary key, username varchar(50) not null, email varchar(255),"
            " full_name varchar(100), hashed_password varchar(255) not null,"
            " role varchar(50) not null, is_active boolean not null,"
            " last_login_at timestamptz, created_at timestamptz not null default now(),"
            " updated_at timestamptz not null default now())",
            "create unique index ix_users_username on users (username)",
            "create unique index ix_users_email on users (email)",
            "insert into users (id, username, email, hashed_password, role, is_active)"
            " values (gen_random_uuid(), 'olduser', 'old@example.com', 'hash', 'admin', true)",
        )

        upgraded = _alembic(db_url, "upgrade", "head")
        assert upgraded.returncode == 0, (upgraded.stdout or "") + (upgraded.stderr or "")

        columns = [
            r["column_name"]
            for r in _fetch(
                db_url,
                "select column_name from information_schema.columns "
                "where table_schema='public' and table_name='users' "
                "order by ordinal_position",
            )
        ]
        assert len(columns) == len(EXPECTED_COLUMNS), columns
        assert tuple(sorted(columns)) == tuple(sorted(EXPECTED_COLUMNS))
        assert _scalar(db_url, "select username from users") == "olduser"
        assert (
            _scalar(
                db_url,
                "select indexdef from pg_indexes where schemaname='public' and indexname='idx_users_mfa_enabled'",
            )
            is not None
        )
    finally:
        asyncio.run(_recreate_database(name))


@pg
def test_downgrade_refuses_while_accounts_exist():
    """T9: credentials are not something a migration deletes."""
    db_url = asyncio.run(_recreate_database("oms_test_users0101_t9"))
    try:
        assert _alembic(db_url, "upgrade", "head").returncode == 0
        _execute(
            db_url,
            "insert into users (id, username, hashed_password, role, is_active, mfa_enabled)"
            " values (gen_random_uuid(), 'someone', 'hash', 'admin', true, false)",
        )
        result = _alembic(db_url, "downgrade", "0100")
        assert result.returncode != 0
        assert "refuses to drop" in ((result.stdout or "") + (result.stderr or ""))
        assert _scalar(db_url, "select to_regclass('public.users')") is not None
        assert _scalar(db_url, "select count(*) from users") == 1
        # A refused downgrade must leave the bookkeeping where it was, or the
        # next upgrade would think 0101 never ran.
        assert _scalar(db_url, "select version_num from alembic_version") == "0101"
    finally:
        asyncio.run(_recreate_database("oms_test_users0101_t9"))


@pg
def test_concurrent_insert_is_not_dropped_unseen():
    """Source review A: the check and the drop must not be separable.

    A transaction holds an uncommitted INSERT on ``users`` while the downgrade
    starts. With the exclusive lock the downgrade waits, then sees the committed
    row and refuses. Without it, the count would read zero, and once the INSERT
    committed the ``DROP TABLE`` would silently take the account with it.
    """
    import asyncpg

    name = "oms_test_users0101_race"
    db_url = asyncio.run(_recreate_database(name))
    dsn = "postgresql://" + db_url.split("://", 1)[1]

    async def scenario() -> tuple[int, bool, int, str]:
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute("BEGIN")
            await conn.execute(
                "insert into users (id, username, hashed_password, role, is_active,"
                " mfa_enabled) values (gen_random_uuid(), 'racing', 'hash', 'admin',"
                " true, false)"
            )
            downgrade = asyncio.create_task(asyncio.to_thread(_alembic, db_url, "downgrade", "0100"))
            # Give the downgrade time to reach the lock and block on it.
            await asyncio.sleep(4)
            assert not downgrade.done(), "downgrade finished while a writer held the table"
            await conn.execute("COMMIT")

            result = await downgrade
            exists = await _scalar_async(dsn, "select to_regclass('public.users')")
            rows = await _scalar_async(dsn, "select count(*) from users") or 0
            revision = await _scalar_async(dsn, "select version_num from alembic_version")
            return result.returncode, exists is not None, rows, revision
        finally:
            await conn.close()

    try:
        assert _alembic(db_url, "upgrade", "head").returncode == 0
        returncode, exists, rows, revision = asyncio.run(scenario())
        assert returncode != 0, "the downgrade must refuse once the row is committed"
        assert exists, "users was dropped even though it held a committed account"
        assert rows == 1
        assert revision == "0101"
    finally:
        asyncio.run(_recreate_database(name))


async def _scalar_async(dsn: str, sql: str):
    import asyncpg

    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval(sql)
    finally:
        await conn.close()


@pg
def test_downgrade_refuses_an_empty_table_it_did_not_create():
    """T8: empty is not the same as ours."""
    db_url = asyncio.run(_recreate_database("oms_test_users0101_t8a"))
    try:
        assert _alembic(db_url, "upgrade", "head").returncode == 0
        _execute(db_url, "comment on table users is null")
        result = _alembic(db_url, "downgrade", "0100")
        assert result.returncode != 0
        assert "refuses to drop" in ((result.stdout or "") + (result.stderr or ""))
        assert _scalar(db_url, "select to_regclass('public.users')") is not None
    finally:
        asyncio.run(_recreate_database("oms_test_users0101_t8a"))


@pg
def test_downgrade_drops_the_empty_table_this_revision_created():
    """T8: the one case that is provably safe."""
    db_url = asyncio.run(_recreate_database("oms_test_users0101_t8b"))
    try:
        assert _alembic(db_url, "upgrade", "head").returncode == 0
        assert _scalar(db_url, "select count(*) from users") == 0
        result = _alembic(db_url, "downgrade", "0100")
        assert result.returncode == 0, (result.stdout or "") + (result.stderr or "")
        assert _scalar(db_url, "select to_regclass('public.users')") is None
        assert _scalar(db_url, "select version_num from alembic_version") == "0100"
    finally:
        asyncio.run(_recreate_database("oms_test_users0101_t8b"))


def test_offline_sql_contains_the_full_table_and_the_owner_marker():
    """T10: offline mode cannot inspect, so it emits the create-table DDL."""
    result = _alembic("postgresql://postgres@127.0.0.1/nonexistent", "upgrade", "0100:0101", "--sql")
    assert result.returncode == 0, (result.stdout or "") + (result.stderr or "")
    sql = result.stdout
    assert "CREATE TABLE users" in sql
    for column in EXPECTED_COLUMNS:
        assert column in sql, column
    assert MFA_INDEX in sql
    assert OWNER_MARKER in sql


@pg
def test_a_partial_mfa_index_is_rejected():
    """Source review: a partial index keeps the column list, so check indexdef.

    ``CREATE INDEX ... ON users (mfa_enabled) WHERE ...`` has the same columns and
    is not unique, so a column-only check would accept it as correct.
    """
    name = "oms_test_users0101_partialidx"
    db_url = asyncio.run(_recreate_database(name))
    try:
        assert _alembic(db_url, "upgrade", "head").returncode == 0
        _execute(
            db_url,
            "drop index idx_users_mfa_enabled",
            "create index idx_users_mfa_enabled on users (mfa_enabled) where mfa_enabled = true",
            "update alembic_version set version_num = '0100'",
        )
        result = _alembic(db_url, "upgrade", "head")
        assert result.returncode != 0
        output = (result.stdout or "") + (result.stderr or "")
        assert "partial index" in output
    finally:
        asyncio.run(_recreate_database(name))


def _load_inspector():
    spec = importlib.util.spec_from_file_location(
        "inspect_staging_users", BACKEND / "scripts" / "inspect_staging_users.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _inspect(db_url: str) -> dict:
    inspector = _load_inspector()
    dsn = "postgresql://" + db_url.split("://", 1)[1]
    return asyncio.run(inspector.inspect(dsn))


_BASE_COLUMNS = (
    " id uuid primary key, username varchar(50) not null, email varchar(255),"
    " full_name varchar(100), hashed_password varchar(255) not null,"
    " role varchar(50) not null, is_active boolean not null, last_login_at timestamptz,"
    " created_at timestamptz not null default now(),"
    " updated_at timestamptz not null default now()"
)
_MFA_COLUMNS_SQL = (
    " mfa_enabled boolean not null, mfa_secret varchar(64), mfa_backup_codes jsonb, mfa_enabled_at timestamptz"
)
_HEAD = (
    "create table alembic_version (version_num varchar(32) not null primary key)",
    "insert into alembic_version values ('0100')",
)
_ROW = (
    "insert into users (id, username, hashed_password, role, is_active)"
    " values (gen_random_uuid(), 'x', 'h', 'admin', true)"
)


def _scratch(name: str):
    """Create an empty database stamped at the baseline the preflight expects.

    Read from the script rather than hard-coded: the preflight decides what
    counts as a valid starting point, and the fixtures must agree with it.
    """
    baseline = _load_inspector().EXPECTED_REVISION
    db_url = asyncio.run(_recreate_database(name))
    assert _alembic(db_url, "upgrade", baseline).returncode == 0
    return db_url


@pg
def test_inspection_script_classifies_every_situation():
    """Every state the pre-flight can meet, and the exit code it implies.

    0101 creates, completes or refuses depending on what it finds, so the
    inspection script is what decides whether a migration window is safe.
    """
    table = f"create table users ({_BASE_COLUMNS}, {_MFA_COLUMNS_SQL})"

    cases = {
        # name: (extra SQL, expected situation, expected blocking code or None)
        "S-A": ([], "S-A", None),
        "S-B": ([table], "S-B", None),
        "S-C": ([f"create table users ({_BASE_COLUMNS})"], "S-C", None),
        "S-D": (
            [table, "alter table users alter column mfa_secret type integer using 1"],
            "S-D",
            "mfa_column_mismatch",
        ),
        "S-E": (
            [
                table,
                "create index idx_users_mfa_enabled on users (mfa_enabled) where mfa_enabled = true",
            ],
            "S-E",
            "mfa_index_mismatch",
        ),
        "S-F": ([f"create table users ({_BASE_COLUMNS})", _ROW], "S-F", "mfa_enabled_not_nullable_on_populated_table"),
        "S-X": (
            ["create view users as select gen_random_uuid() as id"],
            "S-X",
            "not_a_table",
        ),
    }

    for name, (statements, expected, code) in cases.items():
        db = f"oms_test_users0101_{name.lower().replace('-', '')}"
        db_url = _scratch(db)
        try:
            if statements:
                _execute(db_url, *statements)
            report = _inspect(db_url)
            assert report["situation"] == expected, (name, report["situation"])
            codes = [item["code"] for item in report["blocking"]]
            if code is None:
                assert report["blocked"] is False, (name, codes)
                assert codes == []
            else:
                assert report["blocked"] is True, name
                assert code in codes, (name, codes)
        finally:
            asyncio.run(_recreate_database(db))


@pg
def test_a_broken_non_mfa_column_is_only_a_warning():
    """0101 does not manage those columns, so a wrong type must not block."""
    db = "oms_test_users0101_foreign"
    db_url = _scratch(db)
    try:
        _execute(
            db_url,
            f"create table users ({_BASE_COLUMNS}, {_MFA_COLUMNS_SQL})",
            "alter table users alter column role type integer using 1",
        )
        report = _inspect(db_url)
        assert report["situation"] == "S-B"
        assert report["blocked"] is False
        assert report["mfa_column_problems"] == []
        assert any("role" in p for p in report["other_column_problems"])
    finally:
        asyncio.run(_recreate_database(db))


@pg
def test_column_length_is_compared_not_just_the_type_name():
    """varchar(50) and varchar(200) are different columns, even on the same type."""
    db = "oms_test_users0101_length"
    db_url = _scratch(db)
    try:
        _execute(
            db_url,
            f"create table users ({_BASE_COLUMNS}, {_MFA_COLUMNS_SQL})",
            "alter table users alter column mfa_secret type varchar(200)",
        )
        report = _inspect(db_url)
        assert report["blocked"] is True
        assert any("length" in p for p in report["mfa_column_problems"])
    finally:
        asyncio.run(_recreate_database(db))


@pg
def test_a_missing_core_column_blocks_even_though_0101_cannot_fix_it():
    """0101 does not create core columns, but the application still needs them."""
    db = "oms_test_users0101_core"
    db_url = _scratch(db)
    try:
        _execute(
            db_url,
            "create table users (id uuid primary key, username varchar(50) not null,"
            " hashed_password varchar(255) not null, is_active boolean not null,"
            " created_at timestamptz not null default now(),"
            " updated_at timestamptz not null default now(),"
            " mfa_enabled boolean not null, mfa_secret varchar(64),"
            " mfa_backup_codes jsonb, mfa_enabled_at timestamptz)",
        )
        report = _inspect(db_url)
        assert "role" in report["missing_core_columns"]
        assert report["blocked"] is True
        assert "missing_core_column" in [i["code"] for i in report["blocking"]]
    finally:
        asyncio.run(_recreate_database(db))


@pg
def test_an_ambiguous_revision_is_reported():
    """LIMIT 1 would hide a second row; the report must show both."""
    db = "oms_test_users0101_rev"
    db_url = _scratch(db)
    expected = _load_inspector().EXPECTED_REVISION
    extra = "9999" if expected != "9999" else "9998"
    try:
        _execute(
            db_url,
            f"insert into alembic_version values ('{extra}')",
            f"create table users ({_BASE_COLUMNS}, {_MFA_COLUMNS_SQL})",
        )
        report = _inspect(db_url)
        assert sorted(report["alembic_revisions"]) == sorted([expected, extra])
        assert report["blocked"] is True
        assert "ambiguous_revision" in [i["code"] for i in report["blocking"]]
    finally:
        asyncio.run(_recreate_database(db))


@pg
def test_an_owner_marker_that_predates_0101_is_rejected():
    """A durable marker is only trustworthy once the revision has been applied."""
    db = "oms_test_users0101_mark"
    db_url = _scratch(db)
    try:
        _execute(
            db_url,
            f"create table users ({_BASE_COLUMNS}, {_MFA_COLUMNS_SQL})",
            "comment on table users is 'nuotao.migration_owner=0101'",
        )
        report = _inspect(db_url)
        assert report["owner_marker"] == OWNER_MARKER
        assert report["blocked"] is True
        assert "owner_marker_without_revision" in [i["code"] for i in report["blocking"]]
    finally:
        asyncio.run(_recreate_database(db))


@pg
def test_revision_must_be_present_and_be_the_expected_baseline():
    """P1-2: an unknown migration baseline must never read as "all clear".

    The preflight accepts exactly one starting revision — by default 0091, the
    revision production sat at when this validation was planned. Anything else
    means the database is not the one under test.
    """
    table = f"create table users ({_BASE_COLUMNS}, {_MFA_COLUMNS_SQL})"
    expected = _load_inspector().EXPECTED_REVISION
    # A revision that can never equal the accepted baseline, whichever value the
    # default takes.
    wrong = "9999" if expected != "9999" else "9998"
    cases = {
        # name: (extra SQL, expected blocking code)
        "missing": ([table], "missing_revision_table"),
        "zero": (["create table alembic_version (version_num varchar(32) not null primary key)", table], "no_revision"),
        "old": (
            [
                "create table alembic_version (version_num varchar(32) not null primary key)",
                f"insert into alembic_version values ('{wrong}')",
                table,
            ],
            "unexpected_revision",
        ),
    }

    for name, (statements, code) in cases.items():
        db = f"oms_test_users0101_rev_{name}"
        asyncio.run(_recreate_database(db))
        db_url = _dsn_for(db)
        try:
            _execute(db_url, *statements)
            report = _inspect(db_url)
            assert report["blocked"] is True, name
            assert code in [i["code"] for i in report["blocking"]], (
                name,
                report["blocking"],
            )
        finally:
            asyncio.run(_recreate_database(db))

    # And the correct baseline stays clean.
    db = "oms_test_users0101_rev_ok"
    db_url = _scratch(db)
    try:
        _execute(db_url, table)
        report = _inspect(db_url)
        assert report["blocked"] is False
        assert report["alembic_revisions"] == [expected]
    finally:
        asyncio.run(_recreate_database(db))


@pg
def test_search_path_cannot_redirect_the_inspection():
    """P1-1: a same-named table in another schema must not be read instead.

    ``alembic_version`` and ``users`` were read without a schema qualifier, so a
    database whose search_path puts another schema first could be inspected by
    accident. The decoy disagrees with ``public`` on both, so reading it would
    change the verdict.
    """
    db = "oms_test_users0101_shadow"
    asyncio.run(_recreate_database(db))
    dsn = _dsn_for(db)
    expected = _load_inspector().EXPECTED_REVISION
    try:
        _execute(
            dsn,
            "create schema shadow",
            "create table shadow.alembic_version (version_num varchar(32) not null primary key)",
            "insert into shadow.alembic_version values ('0099')",
            "create table shadow.users (id uuid primary key)",
            "create table alembic_version (version_num varchar(32) not null primary key)",
            f"insert into alembic_version values ('{expected}')",
            f"create table users ({_BASE_COLUMNS}, {_MFA_COLUMNS_SQL})",
        )
        report = _inspect(dsn + "?options=-csearch_path%3Dshadow%2Cpublic")
        assert report["blocked"] is False, report["blocking"]
        assert report["alembic_revisions"] == [expected]
        assert report["situation"] == "S-B"
        # Reading the decoy would have reported a stale baseline and a table
        # with only one column.
        assert report["missing_core_columns"] == []
    finally:
        asyncio.run(_recreate_database(db))


def test_no_sql_reads_a_table_without_a_schema():
    """Every statement that names a table must name its schema."""
    source = (BACKEND / "scripts" / "inspect_staging_users.py").read_text(encoding="utf-8")
    lowered = source.lower()
    for unqualified in (
        "from alembic_version",
        "from users",
        "from {table}",
    ):
        assert unqualified not in lowered, unqualified
    assert f"from {{schema}}.alembic_version" in lowered
    assert f"from {{schema}}.{{table}}" in lowered


@pg
def test_json_output_parses_and_agrees_with_the_exit_code(tmp_path):
    """The documented command must produce a file a JSON parser accepts.

    The plan tells the operator to redirect `--json` output and validate it, so
    this runs the script the same way and checks the two signals agree. A
    mismatch between the exit code and `blocked` is treated as a failed
    pre-flight, never as success.
    """
    script = BACKEND / "scripts" / "inspect_staging_users.py"
    table = f"create table users ({_BASE_COLUMNS}, {_MFA_COLUMNS_SQL})"

    scenarios = {
        "clean": ([table], 0, False),
        "blocked": (
            [table, "alter table users alter column mfa_secret type integer using 1"],
            3,
            True,
        ),
    }

    for name, (statements, expected_rc, expected_blocked) in scenarios.items():
        db = f"oms_test_users0101_json_{name}"
        db_url = _scratch(db)
        try:
            _execute(db_url, *statements)
            out_path = tmp_path / f"pre_{name}.json"
            env = dict(os.environ)
            env["PYTHONPATH"] = str(BACKEND)
            env["PYTHONIOENCODING"] = "utf-8"
            env.pop("STAGING_DATABASE_URL", None)
            env.pop("DATABASE_URL", None)
            result = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--database-url",
                    db_url,
                    "--json",
                ],
                cwd=BACKEND,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            out_path.write_text(result.stdout, encoding="utf-8")

            report = json.loads(out_path.read_text(encoding="utf-8"))
            assert result.returncode == expected_rc, (name, result.returncode)
            assert report["blocked"] is expected_blocked, name
            # The two signals must never disagree.
            assert (result.returncode == 3) == report["blocked"], name
        finally:
            asyncio.run(_recreate_database(db))


def test_exit_codes_are_machine_readable():
    """Callers must branch on the exit code, not on the wording of the output."""
    inspector = _load_inspector()
    # No URL at all: nothing to inspect.
    assert inspector.main([]) == 2
    # DATABASE_URL must never be used as a fallback for a staging pre-flight.
    saved = {k: os.environ.pop(k, None) for k in ("STAGING_DATABASE_URL",)}
    os.environ["DATABASE_URL"] = "postgresql://example.invalid/nope"
    try:
        assert inspector.main([]) == 2
    finally:
        os.environ.pop("DATABASE_URL", None)
        for key, value in saved.items():
            if value is not None:
                os.environ[key] = value


def test_inspection_script_reads_no_account_fields():
    """The pre-flight runs against staging, so it must not read account data."""
    source = (BACKEND / "scripts" / "inspect_staging_users.py").read_text(encoding="utf-8")
    assert "select count(*) from {SCHEMA}.{TABLE}" in source
    for column in ("username", "email", "hashed_password"):
        assert f"select {column}" not in source
        assert f'"select {column}"' not in source
    # No DDL or DML of any kind.
    for keyword in ("insert into", "delete from", "drop table", "alter table", "create table"):
        assert keyword not in source.lower(), keyword


@pg
def test_mfa_index_definition_matches_the_model():
    """T13: same name, same column, not unique — on both sides."""
    import app.models  # noqa: F401
    from app.core.database import Base

    model_index = next(i for i in Base.metadata.tables["users"].indexes if i.name == MFA_INDEX)
    assert [c.name for c in model_index.columns] == ["mfa_enabled"]
    assert not model_index.unique

    db_url = asyncio.run(_recreate_database("oms_test_users0101_t13"))
    try:
        assert _alembic(db_url, "upgrade", "head").returncode == 0
        definition = _scalar(
            db_url,
            "select indexdef from pg_indexes where schemaname='public' and indexname='idx_users_mfa_enabled'",
        )
        assert definition is not None
        assert "(mfa_enabled)" in definition
        assert "UNIQUE" not in definition.upper()
    finally:
        asyncio.run(_recreate_database("oms_test_users0101_t13"))
