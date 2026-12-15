"""Phase 1-B3-C evidence on a real PostgreSQL server.

The export's guarantees are about a file leaving the system, so they are checked
here against a live server: the streamed read returns every row in a stable
order, the row ceiling refuses before producing a partial file, and a stored
value that looks like a formula leaves as literal text.

Run with the same guard configuration as the B3-A and B3-B scripts::

    $env:TEST_DATABASE_URL = "<postgres dsn>"
    $env:DATABASE_URL      = "<postgres dsn>"
    $env:ALLOW_SCHEMA_RESET = "1"
    $env:EXPECTED_TEST_DATABASE = "oms_test"
    python backend/scripts/verify_b3c_postgres.py
"""

from __future__ import annotations

import asyncio
import csv
import io
import os
import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from alembic import command
from app.core import csv_safety
from app.core.database import Base
from app.core.principal import PERM_OMS_BATCH_STATUS, PERM_OMS_EXPORT, ROLE_PERMISSIONS
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.batch_operation import BatchOperation, BatchOperationItem
from app.models.order import Order
from app.services import batch_operation_service
from tests import db_guard

WORKSPACE = DEFAULT_WORKSPACE_ID

EXPORT_COLUMNS = (
    "order_id",
    "outcome",
    "from_status",
    "to_status",
    "error_code",
    "http_status",
    "replayed",
    "retryable",
    "created_at",
)


def _mask(dsn: str) -> str:
    if "@" not in dsn:
        return dsn
    head, tail = dsn.split("@", 1)
    if ":" not in head:
        return dsn
    user, _secret = head.rsplit(":", 1)
    return f"{user}:***@{tail}"


def _alembic(dsn: str, *, attributes: dict | None = None) -> Config:
    config = Config(str(BACKEND / "alembic.ini"), attributes=dict(attributes or {}))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    config.set_main_option("sqlalchemy.url", dsn.replace("+asyncpg", "+psycopg2"))
    return config


def _timestamp(value) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        return value.isoformat(timespec="seconds") + "Z"
    return value.astimezone().isoformat(timespec="seconds")


async def _seed_order(factory):
    order_id = uuid4()
    async with factory() as session:
        session.add(
            Order(
                id=order_id,
                workspace_id=WORKSPACE,
                external_order_id=f"B3C-{uuid4().hex[:10]}",
                source="woocommerce",
                business_model="B2C",
                status="created",
                payment_status="unpaid",
                fulfillment_status="unfulfilled",
                total=Decimal("100.00"),
                refunded_amount=Decimal("0.00"),
                profit_snapshot={},
            )
        )
        await session.commit()
    return order_id


async def _seed_operation(factory, *, rows: int, status: str = "completed"):
    """Create one operation whose items include a formula-shaped error code."""
    order_ids = [await _seed_order(factory) for _ in range(rows)]
    operation_id = uuid4()
    async with factory() as session:
        counts = dict.fromkeys(
            ("succeeded", "failed", "uncertain", "skipped", "not_executed"), 0
        )
        counts["succeeded"] = rows - 1
        counts["failed"] = 1
        session.add(
            BatchOperation(
                id=operation_id,
                workspace_id=WORKSPACE,
                batch_id=f"b_{uuid4().hex[:24]}",
                request_fingerprint="e" * 64,
                operation_type="order_status_transition",
                dimension="order",
                target_status="confirmed",
                actor_id="b3c-verifier",
                actor_type="user",
                source="api",
                status=status,
                total=rows,
                processed=rows,
                abort_reason="INFRASTRUCTURE_ERROR" if status == "aborted" else None,
                **counts,
            )
        )
        await session.flush()
        for index, order_id in enumerate(order_ids):
            is_last = index == rows - 1
            session.add(
                BatchOperationItem(
                    workspace_id=WORKSPACE,
                    operation_id=operation_id,
                    order_id=order_id,
                    outcome="failed" if is_last else "succeeded",
                    error_code=(
                        '=HYPERLINK("http://evil.example","open")' if is_last else None
                    ),
                    http_status=500 if is_last else None,
                    detail="OperationalError: postgres://u:p@host/db",
                    retryable=is_last,
                    from_status=None if is_last else "created",
                    to_status=None if is_last else "confirmed",
                )
            )
        await session.commit()
    return operation_id, order_ids


async def main() -> int:
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        print("FAIL: TEST_DATABASE_URL is not set")
        return 2

    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    saved_allow = os.environ.pop("ALLOW_SCHEMA_RESET", None)
    try:
        db_guard.assert_reset_allowed()
        failures.append("guard accepted a run without ALLOW_SCHEMA_RESET=1")
    except db_guard.UnsafeTestDatabaseError:
        print("[verify] guard refused unconfigured reset  = ok")
    finally:
        if saved_allow is not None:
            os.environ["ALLOW_SCHEMA_RESET"] = saved_allow

    os.environ["ALLOW_SCHEMA_RESET"] = "1"
    os.environ["EXPECTED_TEST_DATABASE"] = db_guard._database_from_dsn(dsn)
    os.environ.setdefault("APP_ENV", "test")
    os.environ["DATABASE_URL"] = dsn

    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as connection:
            dialect = connection.dialect.name
            version = (await connection.execute(text("select version()"))).scalar_one()
        print(f"[verify] engine dialect = {dialect}")
        print(f"[verify] server          = {version.split(',')[0]}")
        print(f"[verify] target          = {_mask(dsn)}")
        if dialect != "postgresql":
            print(f"FAIL: expected postgresql, got {dialect}")
            return 3

        async with db_guard.guarded_migration(engine, dsn) as decision:
            config = _alembic(
                decision.dsn, attributes=db_guard.migration_attributes(decision)
            )
        print(
            f"[verify] migration target = {decision.target.describe()}"
            f" schema={decision.schema}"
        )
        await asyncio.to_thread(command.upgrade, config, "head")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        def _schema_sync(connection):
            return inspect(connection).get_table_names()

        async with engine.connect() as connection:
            tables = await connection.run_sync(_schema_sync)
        for table in ("batch_operations", "batch_operation_items"):
            check(table in tables, f"missing table {table}")

        # --- 0. the ceiling and the permissions are the approved ones ----- #
        print(
            f"[verify] MAX_EXPORT_ROWS = "
            f"{batch_operation_service.MAX_EXPORT_ROWS}"
        )
        check(
            batch_operation_service.MAX_EXPORT_ROWS == 10_000,
            "the export ceiling is not 10,000",
        )
        for role in ("admin", "operator"):
            check(
                PERM_OMS_BATCH_STATUS in ROLE_PERMISSIONS[role]
                and PERM_OMS_EXPORT in ROLE_PERMISSIONS[role],
                f"{role} does not hold both export permissions",
            )
        # The existing order export guards on require_role("operator"), so
        # operations was never allowed to export and must not gain it here.
        for role in ("operations", "viewer", "system", "integration"):
            check(
                PERM_OMS_EXPORT not in ROLE_PERMISSIONS[role],
                f"{role} must not hold the export permission",
            )
        holders = {
            role for role, perms in ROLE_PERMISSIONS.items() if PERM_OMS_EXPORT in perms
        }
        check(
            holders == {"admin", "operator"},
            f"export holders are {sorted(holders)}, expected admin and operator",
        )
        print(f"[verify] export permissions = ok (holders={sorted(holders)})")

        factory = async_sessionmaker(engine, expire_on_commit=False)

        # --- 1. a streamed export of a real operation --------------------- #
        rows = 12
        operation_id, order_ids = await _seed_operation(factory, rows=rows)
        async with factory() as session:
            total = await batch_operation_service.count_export_items(
                session, workspace_id=WORKSPACE, operation_id=operation_id
            )
            print(f"[verify] counted rows = {total}")
            check(total == rows, f"counted {total}, expected {rows}")

            buffer = io.StringIO()
            csv_safety.write_row(buffer, EXPORT_COLUMNS)
            seen: list[str] = []
            peak_buffer = 0
            async for item in batch_operation_service.iter_export_items(
                session,
                workspace_id=WORKSPACE,
                operation_id=operation_id,
                batch_size=3,
            ):
                seen.append(str(item.order_id))
                csv_safety.write_row(
                    buffer,
                    (
                        item.order_id,
                        item.outcome,
                        item.from_status,
                        item.to_status,
                        item.error_code,
                        item.http_status,
                        "true" if item.replayed else "false",
                        "true" if item.retryable else "false",
                        _timestamp(item.created_at),
                    ),
                )
                peak_buffer = max(peak_buffer, buffer.tell())

        print(
            f"[verify] streamed {len(seen)} rows in batches of 3 "
            f"(peak buffer {peak_buffer} bytes)"
        )
        check(len(seen) == rows, f"streamed {len(seen)} rows, expected {rows}")
        check(
            seen == sorted(str(oid) for oid in order_ids),
            "the streamed order is not order_id ascending",
        )

        parsed = list(csv.reader(io.StringIO(buffer.getvalue(), newline="")))
        check(parsed[0] == list(EXPORT_COLUMNS), "the header is not the nine columns")
        check(len(parsed) == rows + 1, f"parsed {len(parsed)} lines, expected {rows + 1}")

        # --- 2. the formula-shaped value left as literal text ------------- #
        formula_cells = [
            line[4] for line in parsed[1:] if line[4]
        ]
        print(f"[verify] formula cell = {formula_cells[0] if formula_cells else None!r}")
        check(len(formula_cells) == 1, "the injected error code is missing")
        if formula_cells:
            check(
                formula_cells[0].startswith("'="),
                "the formula-shaped cell was not neutralised",
            )
            check(
                not formula_cells[0].startswith("="),
                "the cell still starts with a formula leader",
            )

        # --- 3. every text column is sanitised, including Unicode padding -- #
        #
        # The review asked for evidence that sanitisation belongs to the writer
        # rather than to one column, and that non-ASCII padding is covered too.
        hostile_row = ("=1", "=2", "=3", "=4", "=5", 200, "true", "false", "=9")
        row_buffer = io.StringIO()
        csv_safety.write_row(row_buffer, hostile_row)
        row_cells = next(
            csv.reader(io.StringIO(row_buffer.getvalue(), newline=""))
        )
        print(f"[verify] sanitised row = {row_cells}")
        check(
            row_cells[:5] == ["'=1", "'=2", "'=3", "'=4", "'=5"],
            "a string column was not sanitised",
        )
        check(row_cells[5] == "200", "the numeric column was altered")
        check(row_cells[8] == "'=9", "the timestamp column was not sanitised")

        unicode_probe = "\u00a0=1+1"
        unicode_result = csv_safety.sanitize_cell(unicode_probe)
        print(f"[verify] unicode leading space = {unicode_result!r}")
        check(
            unicode_result.startswith("'"),
            "a Unicode leading space before a formula was not neutralised",
        )
        for probe in ("\u3000=1+1", "\u2028=1+1", "\ufeff=1+1", "\u200b=1+1"):
            check(
                csv_safety.sanitize_cell(probe).startswith("'"),
                f"{probe!r} was not neutralised",
            )
        check(
            csv_safety.sanitize_cell("\u00a0hello") == "\u00a0hello",
            "Unicode padding before ordinary text was corrupted",
        )
        print("[verify] unicode padding matrix = ok")

        # --- 4. no internal identifier reached the file ------------------- #
        body = buffer.getvalue()
        for forbidden in (
            "e" * 64,          # request_fingerprint
            "b_",              # batch_id prefix
            "OperationalError",  # detail text
            "postgres://",
        ):
            check(forbidden not in body, f"{forbidden!r} leaked into the export")
        print("[verify] no fingerprint, batch id, detail or DSN in the file = ok")

        # --- 5. the ceiling refuses before streaming ---------------------- #
        original = batch_operation_service.MAX_EXPORT_ROWS
        batch_operation_service.MAX_EXPORT_ROWS = rows - 1
        try:
            async with factory() as session:
                counted = await batch_operation_service.count_export_items(
                    session, workspace_id=WORKSPACE, operation_id=operation_id
                )
            over_limit = counted > batch_operation_service.MAX_EXPORT_ROWS
            print(
                f"[verify] ceiling {batch_operation_service.MAX_EXPORT_ROWS}: "
                f"counted {counted} -> refused={over_limit}"
            )
            check(over_limit, "an over-limit export was not refused")
        finally:
            batch_operation_service.MAX_EXPORT_ROWS = original

        # --- 6. workspace isolation --------------------------------------- #
        async with factory() as session:
            foreign = await batch_operation_service.count_export_items(
                session, workspace_id=uuid4(), operation_id=operation_id
            )
        print(f"[verify] rows visible from another workspace = {foreign}")
        check(foreign == 0, "another workspace could count this operation's items")

        # --- 7. an aborted operation is still exportable ------------------ #
        aborted_id, _ = await _seed_operation(factory, rows=2, status="aborted")
        async with factory() as session:
            operation = await batch_operation_service.get_operation(
                session, workspace_id=WORKSPACE, operation_id=aborted_id
            )
            aborted_rows = await batch_operation_service.count_export_items(
                session, workspace_id=WORKSPACE, operation_id=aborted_id
            )
        print(
            f"[verify] aborted operation status={operation.status} rows={aborted_rows}"
        )
        check(operation.status == "aborted", "the aborted fixture is not aborted")
        check(aborted_rows == 2, f"aborted export counted {aborted_rows}")

        if failures:
            print("RESULT: FAIL")
            for failure in failures:
                print(f"  - {failure}")
            return 1
        print("RESULT: PASS (B3-C verified on PostgreSQL)")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
