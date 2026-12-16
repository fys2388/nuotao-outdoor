"""Compare the ORM model tables with what migrations actually create.

Why this exists
---------------
Two schema descriptions live in this repository: ``Base.metadata`` (models) and
``alembic/versions`` (migrations). Tests and the B3 verification scripts build
tables from models; deployments build them from migrations. When the two sets
disagree, a database that is perfectly healthy in tests can be missing tables in
a fresh environment — which is exactly what happened with ``operation_logs``
(see ``docs/oms/phase1-ops/TD002-FRESH-PG-MIGRATION-VERIFY.md``).

Usage
-----
    python scripts/check_schema_parity.py --database-url postgresql://...

Exit codes
----------
    0  no unexplained differences
    1  at least one difference that is not on the allow-list
    2  could not run (no database, import failure)

The allow-list is deliberately explicit and per-table: every entry is a table
that exists on only one side and has been investigated. Adding an entry is a
review decision, not a way to silence the check.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

#: Tables that only migrations create, investigated and accepted as historical.
#: Each was created by a real revision and is intentionally not mapped in ORM
#: models (the application does not read them through SQLAlchemy).
MIGRATION_ONLY_ALLOWED: dict[str, str] = {
    "b2b_lead_quotes": "created by 0086; not mapped as an ORM model",
    "opportunities": "created by 0077; not mapped as an ORM model",
    "opportunity_candidates": "created by 0077; not mapped as an ORM model",
    "product_mappings": "created by 0070; not mapped as an ORM model",
}

#: Tables that only models declare. Anything here is a missing migration.
#: Every entry is a KNOWN GAP that still needs a migration; they are listed so
#: the check reports them once, clearly, instead of failing on a condition that
#: is already documented. Removing an entry is how a fix gets verified.
MODEL_ONLY_ALLOWED: dict[str, str] = {
    # 0068 documents that the table may not exist, and a fresh migration-only
    # database does not have it. Login depends on this table.
    "users": "KNOWN GAP: no migration creates users (0068 skips when absent)",
    # No revision mentions this table at all.
    "system_settings": "KNOWN GAP: no migration creates system_settings",
}

#: Alembic's own bookkeeping, never an ORM model.
BOOKKEEPING = {"alembic_version"}


def model_tables() -> set[str]:
    """Register the models and return their table names.

    ``app.main`` is the real entry point, but importing it pulls in the web
    stack; when that fails (an environment with an incompatible optional
    dependency) fall back to the model package, which registers the same models
    for schema purposes.
    """
    try:
        import app.main  # noqa: F401
    except Exception as exc:  # pragma: no cover - depends on the environment
        print(f"note: app.main could not be imported ({type(exc).__name__}); "
              "using app.models instead", file=sys.stderr)
        import app.models  # noqa: F401

    from app.core.database import Base

    return set(Base.metadata.tables)


def migration_tables(database_url: str) -> set[str]:
    import asyncio

    import asyncpg

    dsn = database_url
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg://", "postgresql+psycopg2://"):
        if dsn.startswith(prefix):
            dsn = "postgresql://" + dsn[len(prefix):]
            break

    async def fetch() -> set[str]:
        conn = await asyncpg.connect(dsn)
        try:
            rows = await conn.fetch(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            )
            return {row["tablename"] for row in rows}
        finally:
            await conn.close()

    return asyncio.run(fetch())


def compute_drift(
    models: set[str], actual: set[str]
) -> tuple[list[str], list[str], list[str], list[str]]:
    """Split the two differences into known and unexplained.

    Returns ``(known_model_only, unexplained_model_only, known_migration_only,
    unexplained_migration_only)``. Pure, so the negative test can feed it a
    fabricated pair of table sets without a database.
    """
    actual = actual - BOOKKEEPING
    only_model = sorted(models - actual)
    only_migration = sorted(actual - models)

    known_model = [t for t in only_model if t in MODEL_ONLY_ALLOWED]
    unknown_model = [t for t in only_model if t not in MODEL_ONLY_ALLOWED]
    known_migration = [t for t in only_migration if t in MIGRATION_ONLY_ALLOWED]
    unknown_migration = [t for t in only_migration if t not in MIGRATION_ONLY_ALLOWED]
    return known_model, unknown_model, known_migration, unknown_migration


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.getenv("SCHEMA_PARITY_DATABASE_URL") or os.getenv("TEST_DATABASE_URL"),
        help="PostgreSQL URL of a database that has been migrated to head",
    )
    args = parser.parse_args(argv)

    if not args.database_url:
        print(
            "SKIP: no --database-url / SCHEMA_PARITY_DATABASE_URL / TEST_DATABASE_URL",
            file=sys.stderr,
        )
        return 2

    models = model_tables()
    actual = migration_tables(args.database_url)

    (
        known_model,
        unexplained_model,
        known_migration,
        unexplained_migration,
    ) = compute_drift(models, actual)
    only_model = sorted(known_model + unexplained_model)
    only_migration = sorted(known_migration + unexplained_migration)

    print(f"model_tables={len(models)} migration_tables={len(actual)}")
    print(f"D_model={len(only_model)} D_migration={len(only_migration)}")

    for table in only_model:
        reason = MODEL_ONLY_ALLOWED.get(table)
        marker = "known" if reason else "UNEXPLAINED"
        print(f"  D_model   {table}  [{marker}]{': ' + reason if reason else ''}")
    for table in only_migration:
        reason = MIGRATION_ONLY_ALLOWED.get(table)
        marker = "known" if reason else "UNEXPLAINED"
        print(f"  D_migration {table}  [{marker}]{': ' + reason if reason else ''}")

    if unexplained_model or unexplained_migration:
        print(
            "FAIL: unexplained schema drift: "
            f"{unexplained_model + unexplained_migration}",
            file=sys.stderr,
        )
        return 1

    print("OK: every difference is on the investigated allow-list")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
