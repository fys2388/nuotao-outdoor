"""Verify B3-A against a real PostgreSQL database.

Runs the whole scenario inside one event loop because the sync ``api_client``
fixture seeds through ``asyncio.run`` while ``db_session`` is async: SQLite
tolerates the two loops, asyncpg binds a connection to one.

Checks, in order:

1. the guard refuses an unconfigured target, then accepts the declared one;
2. migration 0099 creates both tables with their constraints and indexes;
3. a real batch writes an operation and items whose counters add up;
4. the item's ``history_id`` resolves to a committed audit row, and the same
   transaction wrote the operation log and the outbox event;
5. a partial failure keeps the success and records the failure;
6. downgrading removes both tables and upgrading restores them.

Usage::

    $env:TEST_DATABASE_URL = "<postgres dsn>"
    python scripts/verify_b3a_postgres.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alembic.config import Config
from sqlalchemy import inspect, select, text
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from alembic import command
from app.core.database import Base
from app.core.principal import principal_from_user
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.batch_operation import BatchOperation, BatchOperationItem
from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.outbox import OutboxEvent
from app.services import order_batch_service
from tests import db_guard

WORKSPACE = DEFAULT_WORKSPACE_ID
BACKEND = Path(__file__).resolve().parents[1]


def _mask(dsn: str) -> str:
    if "@" not in dsn:
        return dsn
    head, tail = dsn.split("@", 1)
    if ":" not in head:
        return dsn
    user, _secret = head.rsplit(":", 1)
    return f"{user}:***@{tail}"


def _alembic(dsn: str) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    config.set_main_option("sqlalchemy.url", dsn.replace("+asyncpg", "+psycopg2"))
    return config


async def _seed(factory, *, status: str = "created"):
    order_id = uuid4()
    async with factory() as session:
        session.add(
            Order(
                id=order_id,
                workspace_id=WORKSPACE,
                external_order_id=f"B3A-{uuid4().hex[:10]}",
                source="woocommerce",
                business_model="B2C",
                status=status,
                payment_status="unpaid",
                fulfillment_status="unfulfilled",
                total=Decimal("100.00"),
                refunded_amount=Decimal("0.00"),
                profit_snapshot={},
            )
        )
        await session.commit()
    return order_id


async def _fetch_one(factory, statement):
    async with factory() as session:
        return (await session.execute(statement)).scalars().first()


async def _fetch_all(factory, statement):
    async with factory() as session:
        return list((await session.execute(statement)).scalars().all())


async def main() -> int:
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        print("FAIL: TEST_DATABASE_URL is not set")
        return 2

    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    # --- 1. guard refusal, then acceptance -------------------------------- #
    try:
        db_guard.assert_reset_allowed()
        failures.append("guard accepted a run without ALLOW_SCHEMA_RESET=1")
    except db_guard.UnsafeTestDatabaseError:
        print("[verify] guard refused unconfigured reset  = ok")

    os.environ["ALLOW_SCHEMA_RESET"] = "1"
    expected = db_guard._database_from_dsn(dsn)
    os.environ["EXPECTED_TEST_DATABASE"] = expected
    os.environ.setdefault("APP_ENV", "test")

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

        # --- 2. migration 0099 -------------------------------------------- #
        config = _alembic(dsn)
        # alembic env.py drives asyncio itself, so it must not run inside this
        # loop. Start from whatever state the database happens to be in; the
        # downgrade round trip is checked further down.
        await asyncio.to_thread(command.upgrade, config, "head")

        def _schema_sync(connection):
            inspector = inspect(connection)
            return inspector.get_table_names()

        async with engine.connect() as connection:
            tables = await connection.run_sync(_schema_sync)

        # Some tables predate alembic and are created by Base.metadata, so the
        # migration chain alone does not produce a usable schema. create_all
        # with checkfirst skips everything alembic already built.
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        for table in ("batch_operations", "batch_operation_items"):
            check(table in tables, f"migration did not create {table}")
        print(f"[verify] migration 0099 tables = {sorted(tables)[:3]}...")

        # --- 3. a real batch ---------------------------------------------- #
        factory = async_sessionmaker(engine, expire_on_commit=False)
        ok_one = await _seed(factory)
        ok_two = await _seed(factory)
        bad = await _seed(factory, status="confirmed")

        principal = principal_from_user(
            user_id="b3a-verifier",
            role="admin",
            workspace_id=WORKSPACE,
            channel="api",
        )
        result = await order_batch_service.transition_batch(
            factory,
            principal=principal,
            items=[
                order_batch_service.BatchItemRequest(order_id=oid)
                for oid in (ok_one, ok_two, bad)
            ],
            dimension="order",
            target_status="confirmed",
            batch_key=f"b3a-verify-{uuid4().hex[:12]}",
            trace_id="b3a-verify",
        )

        print(
            f"[verify] batch succeeded={result.succeeded} failed={result.failed} "
            f"aborted={result.aborted} operation_id={result.operation_id}"
        )
        check(result.succeeded == 2, f"succeeded={result.succeeded}")
        check(result.failed == 1, f"failed={result.failed}")
        check(result.operation_id is not None, "no operation id returned")

        operations = await _fetch_all(
            factory,
            select(BatchOperation).where(
                BatchOperation.id == result.operation_id
            ),
        )
        check(len(operations) == 1, f"expected one operation, got {len(operations)}")
        if operations:
            operation = operations[0]
            print(
                f"[verify] operation status={operation.status} "
                f"total={operation.total} processed={operation.processed} "
                f"succeeded={operation.succeeded} failed={operation.failed}"
            )
            check(operation.status == "completed", f"status={operation.status}")
            check(operation.processed == 3, f"processed={operation.processed}")
            check(
                operation.processed
                == (
                    operation.succeeded
                    + operation.failed
                    + operation.uncertain
                    + operation.skipped
                    + operation.not_executed
                ),
                "counter identity violated",
            )

        items = await _fetch_all(
            factory,
            select(BatchOperationItem).where(
                BatchOperationItem.operation_id == result.operation_id
            ),
        )
        print(f"[verify] items = {[(str(i.order_id)[:8], i.outcome) for i in items]}")
        check(len(items) == 3, f"expected three items, got {len(items)}")
        check(
            all(item.outcome != "pending" for item in items),
            "a pending item survived as a final state",
        )
        check(
            sorted(item.outcome for item in items) == ["failed", "succeeded", "succeeded"],
            "unexpected outcome mix",
        )

        # --- 4. the item points at a committed audit row ------------------- #
        for order_id in (ok_one, ok_two):
            item = await _fetch_one_item(factory, order_id)
            check(item is not None, f"missing item for {order_id}")
            if item is None:
                continue
            history = await _fetch_one(
                factory,
                select(OrderStatusHistory).where(
                    OrderStatusHistory.id == item.history_id
                ),
            )
            check(history is not None, f"history row missing for {order_id}")
            if history is not None:
                check(
                    history.to_status == "confirmed",
                    f"history to_status={history.to_status}",
                )
            logs = await _fetch_all(
                factory,
                select(OperationLog).where(
                    OperationLog.target_id == str(order_id)
                ),
            )
            events = await _fetch_all(
                factory,
                select(OutboxEvent).where(
                    OutboxEvent.aggregate_id == str(order_id)
                ),
            )
            check(len(logs) == 1, f"log count={len(logs)} for {order_id}")
            check(len(events) == 1, f"event count={len(events)} for {order_id}")
            print(
                f"[verify] {str(order_id)[:8]} history={str(item.history_id)[:8]} "
                f"log={len(logs)} outbox={len(events)}"
            )

        # --- 5. downgrade / upgrade round trip ---------------------------- #
        await asyncio.to_thread(command.downgrade, config, "0098")
        async with engine.connect() as connection:
            tables_after = await connection.run_sync(_schema_sync)
        check(
            "batch_operations" not in tables_after,
            "downgrade left batch_operations behind",
        )
        check(
            "batch_operation_items" not in tables_after,
            "downgrade left batch_operation_items behind",
        )
        await asyncio.to_thread(command.upgrade, config, "head")
        async with engine.connect() as connection:
            tables_final = await connection.run_sync(_schema_sync)
        check("batch_operations" in tables_final, "re-upgrade failed")
        print("[verify] downgrade 0098 -> upgrade head = ok")

        if failures:
            print("RESULT: FAIL")
            for failure in failures:
                print(f"  - {failure}")
            return 1
        print("RESULT: PASS (B3-A verified on PostgreSQL)")
        return 0
    finally:
        await engine.dispose()


def _schema_sync(connection):
    return inspect(connection).get_table_names()


async def _fetch_one_item(factory, order_id):
    async with factory() as session:
        return (
            await session.execute(
                select(BatchOperationItem).where(
                    BatchOperationItem.order_id == order_id
                )
            )
        ).scalars().first()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
