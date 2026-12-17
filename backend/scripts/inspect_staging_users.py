"""Read-only inspection of a database's ``users`` table, before applying 0101.

Why this exists
---------------
``0101_users_table`` creates the table, completes missing MFA columns, or refuses,
depending on what it finds. Nobody should discover which case staging is in during
a deployment window, so this script answers that question first.

It only runs ``SELECT`` against ``information_schema`` and the ``pg_*`` catalogs.
There is no DDL and no DML, so running it cannot change the database. It never
selects a column from ``users`` — only ``count(*)`` — so no address or password
hash leaves the database. (That is still a read of the business table; it does not
"never touch business data".)

Exit codes
----------
    0  inspected, nothing blocking
    2  could not run (no URL, connection failure)
    3  inspected, at least one blocking problem

Callers must branch on the exit code or on ``blocked`` in the JSON, not on the
wording of the human-readable output.

Usage
-----
    STAGING_DATABASE_URL=postgresql://... python scripts/inspect_staging_users.py
    python scripts/inspect_staging_users.py --database-url ... --json > pre.json

The URL is deliberately **not** defaulted from ``DATABASE_URL``: this script is
aimed at staging, and silently picking up a generic variable is how the wrong
environment gets inspected.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

SCHEMA = "public"
TABLE = "users"
MFA_INDEX = "idx_users_mfa_enabled"
OWNER_MARKER = "nuotao.migration_owner=0101"
#: The revision that introduces the ownership marker. A marker on a database
#: behind this revision cannot have been written by 0101.
OWNER_REVISION = "0101"
#: The revision the database under test must be at before 0101 is applied.
#: Production was at 0091 when this validation was planned, so 0091 is the
#: default. It is overridable because a rehearsal database carried over from a
#: different revision is still a legitimate subject; an unexpected value is
#: what the check is there to catch, not a hard-coded 0091.
EXPECTED_REVISION = os.getenv("EXPECTED_REVISION", "0091")

#: name, PostgreSQL ``data_type``, ``character_maximum_length`` (None if n/a),
#: nullable
EXPECTED_COLUMNS: tuple[tuple[str, str, int | None, bool], ...] = (
    ("id", "uuid", None, False),
    ("username", "character varying", 50, False),
    ("email", "character varying", 255, True),
    ("full_name", "character varying", 100, True),
    ("hashed_password", "character varying", 255, False),
    ("role", "character varying", 50, False),
    ("is_active", "boolean", None, False),
    ("last_login_at", "timestamp with time zone", None, True),
    ("mfa_enabled", "boolean", None, False),
    ("mfa_secret", "character varying", 64, True),
    ("mfa_backup_codes", "jsonb", None, True),
    ("mfa_enabled_at", "timestamp with time zone", None, True),
    ("created_at", "timestamp with time zone", None, False),
    ("updated_at", "timestamp with time zone", None, False),
)
MFA_COLUMNS = ("mfa_enabled", "mfa_secret", "mfa_backup_codes", "mfa_enabled_at")
CORE_COLUMNS = tuple(name for name, _, _, _ in EXPECTED_COLUMNS if name not in MFA_COLUMNS)

#: ``pg_class.relkind`` values that are acceptable for ``users``.
RELOKIND_TABLE = "r"
RELOKIND_NAMES = {
    "r": "ordinary table",
    "v": "view",
    "m": "materialized view",
    "f": "foreign table",
    "p": "partitioned table",
    "i": "index",
    "S": "sequence",
    "c": "composite type",
}


def _as_text(value):
    """asyncpg returns PostgreSQL "char" columns as bytes."""
    return value.decode() if isinstance(value, bytes) else value


def _plain_dsn(url: str) -> str:
    for prefix in (
        "postgresql+asyncpg://",
        "postgresql+psycopg://",
        "postgresql+psycopg2://",
    ):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix) :]
    return url


def _blank_report() -> dict:
    return {
        "blocked": False,
        "situation": None,
        "blocking": [],
        "warnings": [],
        "server_version": None,
        "alembic_revisions": [],
        "users_exists": False,
        "users_relkind": None,
        "row_count": None,
        "owner_marker": None,
        "columns": [],
        "missing_core_columns": [],
        "mfa_columns_missing": [],
        "extra_columns": [],
        "mfa_column_problems": [],
        "other_column_problems": [],
        "indexes": [],
        "mfa_index_problems": [],
        "constraints": [],
    }


def _block(report: dict, code: str, detail: str) -> None:
    report["blocking"].append({"code": code, "detail": detail})
    report["blocked"] = True


def _warn(report: dict, code: str, detail: str) -> None:
    report["warnings"].append({"code": code, "detail": detail})


async def _read_revisions(conn, report: dict) -> None:
    """Read every row, and refuse to continue without a known baseline.

    ``LIMIT 1`` would hide a second row. The schema is named explicitly because
    ``alembic_version`` is also subject to ``search_path``: a schema holding its
    own copy would otherwise be read instead of the real one.
    """
    has = await conn.fetchval("select to_regclass($1)", f"{SCHEMA}.alembic_version")
    if has is None:
        # Without a revision there is no way to prove the database is at the
        # expected pre-migration baseline, so this cannot be a warning.
        _block(
            report,
            "missing_revision_table",
            f"{SCHEMA}.alembic_version is absent; the migration baseline is unknown.",
        )
        return

    rows = await conn.fetch(f"select version_num from {SCHEMA}.alembic_version order by version_num")
    revisions = [r["version_num"] for r in rows]
    report["alembic_revisions"] = revisions

    if not revisions:
        _block(report, "no_revision", f"{SCHEMA}.alembic_version holds no row.")
    elif len(revisions) > 1:
        _block(
            report,
            "ambiguous_revision",
            f"alembic_version holds {len(revisions)} rows: {revisions}. A single head is expected.",
        )
    elif revisions[0] != EXPECTED_REVISION:
        # Staging validates 0100 -> 0101. Any other starting point means this is
        # not the database the plan describes.
        _block(
            report,
            "unexpected_revision",
            f"alembic is at {revisions[0]!r}, expected {EXPECTED_REVISION!r} "
            "(the baseline this migration is validated from).",
        )


async def _read_relation(conn, report: dict) -> bool:
    """Check that ``users`` is an ordinary table, not a view or a foreign table."""
    row = await conn.fetchrow(
        """
        select c.relkind, c.relname, n.nspname
        from pg_class c
        join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = $1 and c.relname = $2
        """,
        SCHEMA,
        TABLE,
    )
    if row is None:
        report["users_exists"] = False
        return False
    report["users_exists"] = True
    # asyncpg hands back "char" columns as bytes, so normalise before comparing.
    relkind = _as_text(row["relkind"])
    report["users_relkind"] = relkind
    if relkind != RELOKIND_TABLE:
        kind = RELOKIND_NAMES.get(relkind) or repr(relkind)
        _block(
            report,
            "not_a_table",
            f"{SCHEMA}.{TABLE} is a {kind}, not an ordinary table.",
        )
    return True


async def _read_columns(conn, report: dict) -> dict:
    rows = await conn.fetch(
        """
        select column_name, data_type, is_nullable, column_default,
               character_maximum_length, ordinal_position
        from information_schema.columns
        where table_schema = $1 and table_name = $2
        order by ordinal_position
        """,
        SCHEMA,
        TABLE,
    )
    report["columns"] = [
        {
            "name": r["column_name"],
            "type": r["data_type"],
            "max_length": r["character_maximum_length"],
            "nullable": r["is_nullable"] == "YES",
            "default": r["column_default"],
        }
        for r in rows
    ]
    return {c["name"]: c for c in report["columns"]}


async def _read_indexes(conn, report: dict) -> None:
    rows = await conn.fetch(
        """
        select i.relname as index_name,
               pg_get_indexdef(ix.indexrelid) as definition,
               ix.indisvalid, ix.indisready, ix.indisunique,
               ix.indpred is not null as is_partial
        from pg_index ix
        join pg_class i on i.oid = ix.indexrelid
        join pg_class t on t.oid = ix.indrelid
        join pg_namespace n on n.oid = t.relnamespace
        where n.nspname = $1 and t.relname = $2
        order by i.relname
        """,
        SCHEMA,
        TABLE,
    )
    report["indexes"] = [
        {
            "name": r["index_name"],
            "definition": r["definition"],
            "valid": r["indisvalid"],
            "ready": r["indisready"],
            "unique": r["indisunique"],
            "partial": r["is_partial"],
        }
        for r in rows
    ]
    for index in report["indexes"]:
        if not index["valid"] or not index["ready"]:
            _block(
                report,
                "invalid_index",
                f"index {index['name']} is not valid/ready (valid={index['valid']}, ready={index['ready']}).",
            )


async def _read_constraints(conn, report: dict) -> None:
    rows = await conn.fetch(
        """
        select con.conname, con.contype, pg_get_constraintdef(con.oid) as definition
        from pg_constraint con
        join pg_class t on t.oid = con.conrelid
        join pg_namespace n on n.oid = t.relnamespace
        where n.nspname = $1 and t.relname = $2
        order by con.conname
        """,
        SCHEMA,
        TABLE,
    )
    report["constraints"] = [
        {
            "name": r["conname"],
            "type": _as_text(r["contype"]),
            "definition": r["definition"],
        }
        for r in rows
    ]


def _check_mfa_index(report: dict) -> None:
    index = next((i for i in report["indexes"] if i["name"] == MFA_INDEX), None)
    if index is None:
        return
    if "(mfa_enabled)" not in index["definition"].replace(" ", ""):
        report["mfa_index_problems"].append("does not cover (mfa_enabled)")
    if index["unique"]:
        report["mfa_index_problems"].append("is UNIQUE, expected a plain index")
    if index["partial"]:
        report["mfa_index_problems"].append("is a partial index")


def _check_columns(report: dict, actual: dict, rows: int | None) -> None:
    report["missing_core_columns"] = [c for c in CORE_COLUMNS if c not in actual]
    report["mfa_columns_missing"] = [c for c in MFA_COLUMNS if c not in actual]
    expected_names = {name for name, _, _, _ in EXPECTED_COLUMNS}
    report["extra_columns"] = [c["name"] for c in report["columns"] if c["name"] not in expected_names]

    # 0101 only reconciles the MFA columns on a pre-existing table, so a mismatch
    # elsewhere is information, not a reason for the migration to refuse.
    for name, expected_type, expected_len, expected_nullable in EXPECTED_COLUMNS:
        found = actual.get(name)
        if found is None:
            continue
        bucket = report["mfa_column_problems"] if name in MFA_COLUMNS else report["other_column_problems"]
        if found["type"] != expected_type:
            bucket.append(f"{name}: type is {found['type']}, expected {expected_type}")
        elif expected_len is not None and found["max_length"] != expected_len:
            bucket.append(f"{name}: length is {found['max_length']}, expected {expected_len}")
        if found["nullable"] != expected_nullable:
            bucket.append(f"{name}: nullable is {found['nullable']}, expected {expected_nullable}")

    # A core column 0101 does not create cannot be fixed by the migration, but a
    # missing one means the application cannot work against this database.
    for name in report["missing_core_columns"]:
        _block(
            report,
            "missing_core_column",
            f"{name} is missing. 0101 does not create it, and the model requires it.",
        )

    # Adding mfa_enabled as NOT NULL without a default fails on a non-empty table.
    if "mfa_enabled" in report["mfa_columns_missing"] and (rows or 0) > 0:
        _block(
            report,
            "mfa_enabled_not_nullable_on_populated_table",
            f"users holds {rows} row(s) and mfa_enabled is missing. "
            "0101 adds it as NOT NULL without a default, which PostgreSQL rejects "
            "on a non-empty table.",
        )


def _check_owner_marker(report: dict) -> None:
    marker = report["owner_marker"]
    revisions = report["alembic_revisions"]
    if marker is None:
        return
    if marker != OWNER_MARKER:
        _block(
            report,
            "unexpected_owner_marker",
            f"table comment is {marker!r}, expected {OWNER_MARKER!r}.",
        )
        return
    # A marker can only be genuine once 0101 is applied.
    if revisions and all(r < OWNER_REVISION for r in revisions):
        _block(
            report,
            "owner_marker_without_revision",
            f"table carries {OWNER_MARKER!r} while alembic is at {revisions}; "
            "this migration never ran here, so the marker did not come from it.",
        )


def _decide_situation(report: dict, rows: int | None) -> None:
    if not report["users_exists"]:
        report["situation"] = "S-A"
        return
    if report["users_relkind"] != RELOKIND_TABLE:
        report["situation"] = "S-X"
        return
    if report["mfa_column_problems"]:
        report["situation"] = "S-D"
    elif report["mfa_index_problems"]:
        report["situation"] = "S-E"
    elif "mfa_enabled" in report["mfa_columns_missing"] and (rows or 0) > 0:
        report["situation"] = "S-F"
    elif report["mfa_columns_missing"]:
        report["situation"] = "S-C"
    else:
        report["situation"] = "S-B"

    if report["mfa_column_problems"]:
        _block(
            report,
            "mfa_column_mismatch",
            "; ".join(report["mfa_column_problems"]),
        )
    if report["mfa_index_problems"]:
        _block(
            report,
            "mfa_index_mismatch",
            f"{MFA_INDEX}: " + "; ".join(report["mfa_index_problems"]),
        )


async def inspect(dsn: str) -> dict:
    import asyncpg

    report = _blank_report()
    conn = await asyncpg.connect(dsn)
    try:
        report["server_version"] = await conn.fetchval("select version()")
        await _read_revisions(conn, report)

        if not await _read_relation(conn, report):
            report["situation"] = "S-A"
            report["mfa_columns_missing"] = list(MFA_COLUMNS)
            report["missing_core_columns"] = list(CORE_COLUMNS)
            return report

        # A view, foreign table or partitioned table is not something 0101 can
        # manage. Reporting every column as "missing" on top of that would bury
        # the one fact that matters.
        if report["users_relkind"] != RELOKIND_TABLE:
            report["situation"] = "S-X"
            return report

        actual = await _read_columns(conn, report)
        report["owner_marker"] = await conn.fetchval(
            "select obj_description(to_regclass($1), 'pg_class')",
            f"{SCHEMA}.{TABLE}",
        )
        # Only count rows when the object really is a table.
        if report["users_relkind"] == RELOKIND_TABLE:
            report["row_count"] = await conn.fetchval(f"select count(*) from {SCHEMA}.{TABLE}")
        rows = report["row_count"]

        await _read_indexes(conn, report)
        await _read_constraints(conn, report)
        _check_mfa_index(report)
        _check_columns(report, actual, rows)
        _check_owner_marker(report)
        _decide_situation(report, rows)
        return report
    finally:
        await conn.close()


SITUATION_NOTES = {
    "S-A": "no users table: 0101 creates it and writes the owner marker",
    "S-B": "users is complete: 0101 only adds the MFA index, no owner marker",
    "S-C": "users is empty or has data but every MFA column except mfa_enabled exists: 0101 adds the missing ones",
    "S-D": "an MFA column does not match the model: 0101 will refuse",
    "S-E": "the MFA index exists with a wrong definition: 0101 will refuse",
    "S-F": "mfa_enabled is missing on a populated table: 0101 would fail adding it",
    "S-X": "the object named users is not an ordinary table: 0101 cannot manage it",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.getenv("STAGING_DATABASE_URL"),
        help="read-only staging connection URL; defaults to STAGING_DATABASE_URL only "
        "(never DATABASE_URL, to avoid inspecting the wrong environment)",
    )
    parser.add_argument("--json", action="store_true", help="emit the raw report")
    args = parser.parse_args(argv)

    if not args.database_url:
        print(
            "SKIP: no --database-url and STAGING_DATABASE_URL is unset. DATABASE_URL is deliberately not used.",
            file=sys.stderr,
        )
        return 2

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    try:
        report = asyncio.run(inspect(_plain_dsn(args.database_url)))
    except Exception as exc:  # a connection problem is a result, not a crash
        print(f"FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 3 if report["blocked"] else 0

    situation = report["situation"]
    print(f"server        : {report['server_version']}")
    print(f"alembic       : {report['alembic_revisions']}")
    print(f"users exists  : {report['users_exists']} (relkind={report['users_relkind']})")
    print(f"situation     : {situation}  ({SITUATION_NOTES.get(situation, '')})")
    print(f"row_count     : {report['row_count']}")
    print(f"owner_marker  : {report['owner_marker']!r}")
    print(f"blocked       : {report['blocked']}")
    if report["columns"]:
        print(f"columns       : {len(report['columns'])}")
        for column in report["columns"]:
            length = f"({column['max_length']})" if column["max_length"] else ""
            print(
                f"  {column['name']:<20} {column['type']}{length:<12} "
                f"null={column['nullable']!s:<5} default={column['default']}"
            )
    if report["mfa_columns_missing"]:
        print(f"mfa missing   : {report['mfa_columns_missing']}")
    if report["missing_core_columns"]:
        print(f"core missing  : {report['missing_core_columns']}")
    if report["extra_columns"]:
        print(f"extra columns : {report['extra_columns']}")
    if report["indexes"]:
        print("indexes:")
        for index in report["indexes"]:
            print(f"  {index['name']}: {index['definition']} [valid={index['valid']}]")
    if report["constraints"]:
        print("constraints:")
        for constraint in report["constraints"]:
            print(f"  {constraint['name']} ({constraint['type']}): {constraint['definition']}")

    for problem in report["mfa_column_problems"]:
        print(f"MFA COLUMN PROBLEM: {problem}")
    for problem in report["other_column_problems"]:
        print(f"WARNING (0101 does not check this column): {problem}")

    # Every blocking problem is printed, not just the one that named the situation.
    for item in report["blocking"]:
        print(f"BLOCKING [{item['code']}]: {item['detail']}", file=sys.stderr)
    for item in report["warnings"]:
        print(f"WARNING [{item['code']}]: {item['detail']}", file=sys.stderr)

    if report["blocked"]:
        print(
            "\nSTOP: this database would fail the migration or is already "
            "inconsistent. Reconcile it by hand before any migration window.",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
