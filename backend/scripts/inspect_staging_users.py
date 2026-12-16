"""Read-only inspection of a database's ``users`` table, before applying 0101.

Why this exists
---------------
``0101_users_table`` behaves differently depending on what it finds: it creates
the table, completes missing MFA columns, or refuses when an existing column or
index does not match. Before anyone runs it against staging, the current state
must be known — otherwise an S-D/S-E database would fail halfway through a
deployment window.

This script answers that question and nothing else. It only runs ``SELECT``
against ``information_schema`` and the ``pg_*`` catalogs. It contains no DDL and
no DML, so running it cannot change the database.

It never selects a column from ``users``: only ``count(*)`` is read, so no
account data, e-mail address or password hash leaves the database.

Usage
-----
    python scripts/inspect_staging_users.py --database-url postgresql://...
    python scripts/inspect_staging_users.py --database-url ... --json > pre.json

Exit codes
----------
    0  inspected successfully (regardless of which situation the database is in)
    2  could not run (no URL, connection failure)

The situation is reported in the output as one of S-A .. S-E, matching
``docs/oms/phase1-ops/USERS-MIGRATION-STAGING-VALIDATION-PLAN.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

#: The 14 columns the model declares, with the type text PostgreSQL reports and
#: whether the column is nullable.
EXPECTED_COLUMNS: tuple[tuple[str, str, bool], ...] = (
    ("id", "uuid", False),
    ("username", "character varying", False),
    ("email", "character varying", True),
    ("full_name", "character varying", True),
    ("hashed_password", "character varying", False),
    ("role", "character varying", False),
    ("is_active", "boolean", False),
    ("last_login_at", "timestamp with time zone", True),
    ("mfa_enabled", "boolean", False),
    ("mfa_secret", "character varying", True),
    ("mfa_backup_codes", "jsonb", True),
    ("mfa_enabled_at", "timestamp with time zone", True),
    ("created_at", "timestamp with time zone", False),
    ("updated_at", "timestamp with time zone", False),
)
MFA_COLUMNS = ("mfa_enabled", "mfa_secret", "mfa_backup_codes", "mfa_enabled_at")
MFA_INDEX = "idx_users_mfa_enabled"
OWNER_MARKER = "nuotao.migration_owner=0101"


def _plain_dsn(url: str) -> str:
    for prefix in (
        "postgresql+asyncpg://",
        "postgresql+psycopg://",
        "postgresql+psycopg2://",
    ):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix) :]
    return url


async def inspect(dsn: str) -> dict:
    import asyncpg

    report: dict = {"owner_marker_expected_when_0101_creates_table": OWNER_MARKER}
    conn = await asyncpg.connect(dsn)
    try:
        report["server_version"] = await conn.fetchval("select version()")

        has_bookkeeping = await conn.fetchval("select to_regclass('public.alembic_version')")
        report["alembic_revision"] = (
            await conn.fetchval("select version_num from alembic_version limit 1") if has_bookkeeping else None
        )

        has_users = await conn.fetchval("select to_regclass('public.users')")
        report["users_exists"] = has_users is not None
        if has_users is None:
            report["situation"] = "S-A"
            report["columns"] = []
            report["indexes"] = []
            report["constraints"] = []
            report["owner_marker"] = None
            report["row_count"] = None
            report["column_problems"] = []
            report["other_column_problems"] = []
            report["mfa_columns_missing"] = list(MFA_COLUMNS)
            report["mfa_index"] = None
            return report

        columns = await conn.fetch(
            """
            select column_name, data_type, is_nullable, column_default, ordinal_position
            from information_schema.columns
            where table_schema = 'public' and table_name = 'users'
            order by ordinal_position
            """
        )
        report["columns"] = [
            {
                "name": c["column_name"],
                "type": c["data_type"],
                "nullable": c["is_nullable"] == "YES",
                "default": c["column_default"],
            }
            for c in columns
        ]
        actual = {c["name"]: c for c in report["columns"]}

        # 0101 only reconciles the four MFA columns on a pre-existing table. It
        # never looks at the other ten, so a mismatch there is information, not a
        # reason for the migration to refuse.
        mfa_problems: list[str] = []
        other_problems: list[str] = []
        for name, expected_type, expected_nullable in EXPECTED_COLUMNS:
            found = actual.get(name)
            if found is None:
                continue  # reported separately as a missing MFA column
            bucket = mfa_problems if name in MFA_COLUMNS else other_problems
            if found["type"] != expected_type:
                bucket.append(f"{name}: type is {found['type']}, expected {expected_type}")
            if found["nullable"] != expected_nullable:
                bucket.append(f"{name}: nullable is {found['nullable']}, expected {expected_nullable}")
        report["column_problems"] = mfa_problems
        report["other_column_problems"] = other_problems
        report["mfa_columns_missing"] = [c for c in MFA_COLUMNS if c not in actual]
        report["extra_columns"] = [
            c["name"] for c in report["columns"] if c["name"] not in {n for n, _, _ in EXPECTED_COLUMNS}
        ]

        report["indexes"] = [
            {"name": r["indexname"], "definition": r["indexdef"]}
            for r in await conn.fetch(
                """
                select indexname, indexdef from pg_indexes
                where schemaname = 'public' and tablename = 'users'
                order by indexname
                """
            )
        ]
        mfa = next((i for i in report["indexes"] if i["name"] == MFA_INDEX), None)
        report["mfa_index"] = mfa
        report["mfa_index_problems"] = []
        if mfa is not None:
            definition = mfa["definition"].upper()
            if "(MFA_ENABLED)" not in definition:
                report["mfa_index_problems"].append("does not cover (mfa_enabled)")
            if "UNIQUE" in definition:
                report["mfa_index_problems"].append("is UNIQUE, expected a plain index")
            if " WHERE " in definition:
                report["mfa_index_problems"].append("is a partial index")

        report["constraints"] = [
            {"name": r["conname"], "type": r["contype"]}
            for r in await conn.fetch(
                """
                select conname, contype from pg_constraint
                where conrelid = 'public.users'::regclass
                order by conname
                """
            )
        ]
        report["owner_marker"] = await conn.fetchval("select obj_description('public.users'::regclass, 'pg_class')")
        report["row_count"] = await conn.fetchval("select count(*) from users")

        # Which of the five situations the database is in.
        if mfa_problems or report["mfa_index_problems"]:
            report["situation"] = "S-D" if mfa_problems else "S-E"
        elif report["mfa_columns_missing"]:
            report["situation"] = "S-C"
        else:
            report["situation"] = "S-B"
        return report
    finally:
        await conn.close()


SITUATION_NOTES = {
    "S-A": "no users table: 0101 creates it and writes the owner marker",
    "S-B": "users is complete: 0101 only adds the MFA index, no owner marker",
    "S-C": "users is missing MFA columns: 0101 adds them",
    "S-D": "an existing column does not match the model: 0101 will refuse",
    "S-E": "the MFA index exists with a wrong definition: 0101 will refuse",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.getenv("STAGING_DATABASE_URL") or os.getenv("DATABASE_URL"),
        help="read-only connection URL; defaults to STAGING_DATABASE_URL",
    )
    parser.add_argument("--json", action="store_true", help="emit the raw report")
    args = parser.parse_args(argv)

    if not args.database_url:
        print(
            "SKIP: no --database-url / STAGING_DATABASE_URL / DATABASE_URL",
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
        return 0

    situation = report["situation"]
    print(f"server        : {report['server_version']}")
    print(f"alembic       : {report['alembic_revision']}")
    print(f"users exists  : {report['users_exists']}")
    print(f"situation     : {situation}  ({SITUATION_NOTES[situation]})")
    print(f"row_count     : {report['row_count']}")
    print(f"owner_marker  : {report['owner_marker']!r}")
    if report["columns"]:
        print(f"columns       : {len(report['columns'])}")
        for column in report["columns"]:
            print(
                f"  {column['name']:<20} {column['type']:<28} "
                f"null={column['nullable']!s:<5} default={column['default']}"
            )
    if report["mfa_columns_missing"]:
        print(f"mfa missing   : {report['mfa_columns_missing']}")
    if report.get("extra_columns"):
        print(f"extra columns : {report['extra_columns']}")
    for problem in report["column_problems"]:
        print(f"MFA COLUMN PROBLEM: {problem}")
    for problem in report.get("other_column_problems", []):
        print(f"WARNING (0101 does not check this column): {problem}")
    for problem in report.get("mfa_index_problems", []):
        print(f"INDEX PROBLEM : {problem}")
    if report["indexes"]:
        print("indexes:")
        for index in report["indexes"]:
            print(f"  {index['name']}: {index['definition']}")

    if situation in ("S-D", "S-E"):
        print(
            "\nSTOP: 0101 would refuse this database. Reconcile the difference by hand before any migration window.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
