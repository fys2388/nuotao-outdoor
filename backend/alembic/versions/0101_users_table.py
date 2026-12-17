"""0101: create the missing ``users`` table, with the MFA columns it needs.

Why this migration exists
-------------------------
``User`` (``app/models/user.py``) is a core model: login, the admin console and
every permission check read it. No revision creates the table. ``0068`` only
*adds* MFA columns to it, and skips silently when the table is absent, so a
database built by ``alembic upgrade head`` alone ends up with no ``users`` at
all.

That was measured, not assumed. Two databases upgraded to ``0100`` returned
``NULL`` for ``to_regclass('public.users')``, and ``python -m app.scripts.init_db``
on one of them failed outright with ``relation "users" does not exist`` — the
deployment path cannot create its first administrator. See
``docs/oms/phase1-ops/USERS-MIGRATION-REDESIGN.md``.

Why the MFA columns are created here instead of relying on ``0068``
------------------------------------------------------------------
``0068`` runs *before* this revision. On a fresh database it skips, because the
table does not exist yet; a later ``create_table`` would therefore leave the four
MFA columns permanently missing. Creating the complete 14-column table here
severs that chain. ``0068`` itself is untouched: its execution logic, its
``down_revision`` and its column definitions stay exactly as published.

Databases that already have ``users``
-------------------------------------
``Base.metadata.create_all()`` (test fixtures, and any environment initialised
that way) creates ``users`` from the model, including the MFA columns but
without ``idx_users_mfa_enabled``. This revision therefore does **not** decide
"table exists, do nothing". It reconciles column by column and index by index:

* table absent            -> create all 14 columns and all three indexes;
* MFA column absent       -> add it;
* MFA column present      -> verify type and nullability, raise on mismatch;
* MFA index absent        -> create it;
* MFA index present       -> verify columns and uniqueness, raise on mismatch.

Only the four MFA columns and the MFA index are reconciled on a pre-existing
table. The other ten columns belong to whatever created that table, and this
revision has no authority to rewrite them.

Ownership marker and downgrade
------------------------------
``users`` holds account records and authentication credentials, so a downgrade
must not quietly delete them. Creating the table here sets a durable table
comment::

    nuotao.migration_owner=0101

``downgrade()`` refuses unless **all** of the following hold: the table exists,
it carries that exact marker, and it holds zero rows. A pre-existing table has no
marker, so it is never dropped — not even when it happens to be empty. Row count
alone is not evidence of ownership, and neither is the fact that this revision is
currently applied. When the state cannot be inspected (offline mode), the
downgrade refuses as well.

Offline mode
------------
``alembic upgrade head --sql`` has no connection, so it cannot inspect anything.
Following the existing convention in ``0068`` and ``0087``, offline mode emits
the create-table DDL unconditionally, for a schema known to lack ``users``.
Offline mode is **not** idempotent and must not be described as such.

Revision: 0101
Revises: 0100
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import context, op

revision = "0101"
down_revision = "0100"
branch_labels = None
depends_on = None

TABLE = "users"
MFA_INDEX = "idx_users_mfa_enabled"
OWNER_MARKER = "nuotao.migration_owner=0101"

#: The four columns ``0068`` adds. ``AI_JSON`` compiles to ``JSONB`` on
#: PostgreSQL, which is what the model declares for ``mfa_backup_codes``.
MFA_COLUMNS: tuple[tuple[str, sa.types.TypeEngine, bool], ...] = (
    ("mfa_enabled", sa.Boolean(), False),
    ("mfa_secret", sa.String(length=64), True),
    ("mfa_backup_codes", postgresql.JSONB(astext_type=sa.Text()), True),
    ("mfa_enabled_at", sa.DateTime(timezone=True), True),
)

#: Every column of the model, used only when this revision creates the table.
ALL_COLUMNS: tuple[tuple[str, sa.types.TypeEngine, bool], ...] = (
    ("id", sa.Uuid(), False),
    ("username", sa.String(length=50), False),
    ("email", sa.String(length=255), True),
    ("full_name", sa.String(length=100), True),
    ("hashed_password", sa.String(length=255), False),
    ("role", sa.String(length=50), False),
    ("is_active", sa.Boolean(), False),
    ("last_login_at", sa.DateTime(timezone=True), True),
    *MFA_COLUMNS,
    ("created_at", sa.DateTime(timezone=True), False),
    ("updated_at", sa.DateTime(timezone=True), False),
)

#: Columns the model gives a ``server_default``. The three boolean/role columns
#: use Python-side defaults only, exactly as ``create_all`` builds them.
SERVER_DEFAULTED = {"created_at", "updated_at"}


def _type_text(col_type: sa.types.TypeEngine, dialect) -> str:
    """Compile a type for the live dialect so the comparison is apples to apples."""
    try:
        rendered = col_type.compile(dialect=dialect)
    except Exception:  # pragma: no cover - exotic type, fall back to str()
        rendered = str(col_type)
    return " ".join(str(rendered).upper().split())


def _column_mismatch(actual: dict, expected_type: sa.types.TypeEngine, expected_nullable: bool) -> str | None:
    """Return a human-readable reason when an existing column is not what we need."""
    dialect = op.get_bind().dialect
    actual_type = _type_text(actual["type"], dialect)
    expected = _type_text(expected_type, dialect)
    if actual_type != expected:
        return f"type is {actual_type}, expected {expected}"
    if bool(actual.get("nullable", True)) != expected_nullable:
        want = "NULL" if expected_nullable else "NOT NULL"
        have = "NULL" if actual.get("nullable", True) else "NOT NULL"
        return f"nullability is {have}, expected {want}"
    return None


def _assert_column_ok(name: str, expected_type: sa.types.TypeEngine, expected_nullable: bool, actual: dict) -> None:
    reason = _column_mismatch(actual, expected_type, expected_nullable)
    if reason is not None:
        raise RuntimeError(
            f"{TABLE}.{name} already exists with a different definition ({reason}). "
            "This revision will not rewrite an existing account column: reconcile it "
            "by hand after reviewing the data, then re-run the upgrade."
        )


def _assert_index_ok(actual: dict, definition: str | None) -> None:
    columns = [str(c) for c in actual.get("column_names") or []]
    if columns != ["mfa_enabled"]:
        raise RuntimeError(
            f"{MFA_INDEX} exists but covers {columns}, expected ['mfa_enabled']. "
            "Review the index by hand and drop the wrong definition before re-running."
        )
    if actual.get("unique"):
        raise RuntimeError(
            f"{MFA_INDEX} exists but is declared UNIQUE, expected a plain index. "
            "Review the index by hand before re-running."
        )
    # A partial index keeps the same column list, so only the definition shows it.
    if definition and " WHERE " in definition.upper():
        raise RuntimeError(
            f"{MFA_INDEX} exists but is a partial index ({definition}). Expected a plain index over every row."
        )


def _create_full_table() -> None:
    """Build the complete 14-column table, matching the ORM model column for column."""
    columns = []
    for name, col_type, nullable in ALL_COLUMNS:
        kwargs: dict = {"nullable": nullable}
        if name in SERVER_DEFAULTED:
            kwargs["server_default"] = sa.text("now()")
        columns.append(sa.Column(name, col_type, **kwargs))

    op.create_table(TABLE, *columns, sa.PrimaryKeyConstraint("id"))

    # One index per ``index=True`` on the model, plus the MFA index ``0068``
    # would have created on a database where the table already existed.
    op.create_index("ix_users_username", TABLE, ["username"], unique=True)
    op.create_index("ix_users_email", TABLE, ["email"], unique=True)
    op.create_index(MFA_INDEX, TABLE, ["mfa_enabled"])


def _mark_owner() -> None:
    """Record that this revision created the table, so downgrade can prove it."""
    op.execute(f"COMMENT ON TABLE {TABLE} IS '{OWNER_MARKER}'")


def _reconcile_mfa_columns() -> None:
    inspector = sa.inspect(op.get_bind())
    existing = {c["name"]: c for c in inspector.get_columns(TABLE)}
    for name, col_type, nullable in MFA_COLUMNS:
        actual = existing.get(name)
        if actual is None:
            op.add_column(TABLE, sa.Column(name, col_type, nullable=nullable))
            continue
        _assert_column_ok(name, col_type, nullable, actual)


def _index_definition(bind, name: str) -> str | None:
    """Return ``pg_indexes.indexdef``, which is the only place a partial index shows."""
    return bind.execute(
        sa.text("SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() AND indexname = :name"),
        {"name": name},
    ).scalar()


def _reconcile_mfa_index() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {i["name"]: i for i in inspector.get_indexes(TABLE)}
    actual = existing.get(MFA_INDEX)
    if actual is None:
        op.create_index(MFA_INDEX, TABLE, ["mfa_enabled"])
        return
    _assert_index_ok(actual, _index_definition(bind, MFA_INDEX))


def upgrade() -> None:
    if context.is_offline_mode():
        # No connection to inspect. Emit the create-table DDL for a schema known
        # to lack ``users``; this path is deliberately not idempotent.
        _create_full_table()
        _mark_owner()
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLE):
        _create_full_table()
        _mark_owner()
        return

    # The table already exists: reconcile only what this revision owns.
    _reconcile_mfa_columns()
    _reconcile_mfa_index()


def _table_comment(bind) -> str | None:
    return bind.execute(sa.text("SELECT obj_description('users'::regclass, 'pg_class')")).scalar()


def _row_count(bind) -> int:
    return int(bind.execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar() or 0)


def _lock_table_for_drop(bind) -> None:
    """Serialize the safety checks with the drop.

    ``SELECT count(*)`` only takes ACCESS SHARE, so a concurrent transaction can
    still commit an INSERT between the count and ``DROP TABLE`` — the account
    would be dropped without ever being seen. ACCESS EXCLUSIVE blocks every
    reader and writer for the rest of the transaction, so the row count and the
    ownership marker that the drop relies on cannot change after they are read.
    """
    bind.execute(sa.text(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE"))


def downgrade() -> None:
    if context.is_offline_mode():
        raise RuntimeError(
            "0101 refuses to generate an offline downgrade: it cannot verify who "
            "created users, so it cannot prove the table is safe to drop."
        )

    bind = op.get_bind()
    if not sa.inspect(bind).has_table(TABLE):
        return

    _lock_table_for_drop(bind)

    rows = _row_count(bind)
    if rows:
        raise RuntimeError(
            f"0101 refuses to drop {TABLE}: it holds {rows} row(s) of account data. "
            "Removing accounts is not a migration step. Export or migrate the data "
            "deliberately, then drop the table outside Alembic."
        )

    comment = _table_comment(bind)
    if comment != OWNER_MARKER:
        raise RuntimeError(
            f"0101 refuses to drop {TABLE}: it was not created by this revision "
            f"(ownership marker is {comment!r}, expected {OWNER_MARKER!r}). "
            "An empty table is not evidence of ownership."
        )

    op.drop_table(TABLE)
