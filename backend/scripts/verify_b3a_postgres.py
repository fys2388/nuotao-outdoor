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
from app.core.db_target import resolve_target
from app.core.principal import principal_from_user
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.batch_operation import BatchOperation, BatchOperationItem
from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.outbox import OutboxEvent
from app.services import batch_operation_service, order_batch_service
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


def _alembic(dsn: str, *, attributes: dict | None = None) -> Config:
    """Alembic config pinned to the DSN the guard verified.

    ``alembic/env.py`` prefers ``attributes[GUARD_VERIFIED_DSN]`` over the
    settings object, so the migration target is the verified database rather
    than whatever ``DATABASE_URL`` happens to contain.
    """
    config = Config(
        str(BACKEND / "alembic.ini"),
        attributes=dict(attributes or {}),
    )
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
    #
    # The operator's shell may already export the opt-in flag, so it is removed
    # for this one check: the point is that an *unconfigured* run is refused,
    # and inheriting the flag would make the check pass by accident.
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
    expected = db_guard._database_from_dsn(dsn)
    os.environ["EXPECTED_TEST_DATABASE"] = expected
    os.environ.setdefault("APP_ENV", "test")
    # R2: the migration must target the database the guard verified, so make
    # both variables agree before anything runs. A mismatch is refused by
    # db_guard.assert_migration_target below, not papered over here.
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

        # --- 2. migration 0099 -------------------------------------------- #
        # Verify first: guarded_migration raises before the caller can reach
        # command.upgrade, so an unverified target never migrates anything.
        async with db_guard.guarded_migration(engine, dsn) as decision:
            config = _alembic(
                decision.dsn, attributes=db_guard.migration_attributes(decision)
            )
        print(
            f"[verify] migration target = {decision.target.describe()}"
            f" schema={decision.schema}"
        )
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

        # --- 5. B3-A R1: a reused batch id is refused as a whole ----------- #
        #
        # The review's example: A and B already ran under key K; K comes back
        # with A, B and C. C has no per-order idempotency record, so a per-item
        # answer would execute it under a key that described different work.
        r1_a = await _seed(factory)
        r1_b = await _seed(factory)
        r1_c = await _seed(factory)
        r1_key = f"b3a-r1-{uuid4().hex[:12]}"
        await order_batch_service.transition_batch(
            factory,
            principal=principal,
            items=[
                order_batch_service.BatchItemRequest(order_id=oid)
                for oid in (r1_a, r1_b)
            ],
            dimension="order",
            target_status="confirmed",
            batch_key=r1_key,
            trace_id="b3a-r1",
        )
        ops_before = len(await _fetch_all(factory, select(BatchOperation)))
        history_before = len(await _fetch_all(factory, select(OrderStatusHistory)))
        refused = False
        try:
            await order_batch_service.transition_batch(
                factory,
                principal=principal,
                items=[
                    order_batch_service.BatchItemRequest(order_id=oid)
                    for oid in (r1_a, r1_b, r1_c)
                ],
                dimension="order",
                target_status="confirmed",
                batch_key=r1_key,
                trace_id="b3a-r1",
            )
        except order_batch_service.BatchConflictError as exc:
            refused = "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST" in str(exc)
        ops_after = len(await _fetch_all(factory, select(BatchOperation)))
        history_after = len(await _fetch_all(factory, select(OrderStatusHistory)))
        r1_c_status = (
            await _fetch_one(factory, select(Order).where(Order.id == r1_c))
        ).status
        print(
            f"[verify] R1 reuse refused={refused} operations {ops_before}->{ops_after} "
            f"history {history_before}->{history_after} new_order={r1_c_status}"
        )
        check(refused, "a reused batch id with new content was not refused")
        check(ops_after == ops_before, "the refused request created an operation")
        check(history_after == history_before, "the refused request wrote history")
        check(r1_c_status == "created", f"the new order moved to {r1_c_status}")

        # --- 6. B3-A R2: the migration targets the verified database -------- #
        verified_target = decision.target
        print(
            f"[verify] R2 guard verified = {verified_target.describe()}"
            f" schema={decision.schema}"
        )
        check(
            db_guard.assert_migration_target(dsn).describe()
            == verified_target.describe(),
            "the migration target differs from the verified target",
        )
        # A mismatched DATABASE_URL must be refused before Alembic connects.
        # The variants are derived from the verified DSN itself so the check
        # does not depend on a port number written into this file.
        parsed = resolve_target(dsn)
        hostile_variants = (
            ("other database", dsn.replace(parsed.database, "nuotao", 1)),
            ("other port", dsn.replace(f":{parsed.port}", f":{parsed.port + 1}", 1)),
            ("other host", dsn.replace(parsed.host, "db.example", 1)),
        )
        for label, hostile in hostile_variants:
            if hostile == dsn:
                failures.append(f"R2 could not build a differing {label} DSN")
                continue
            os.environ["DATABASE_URL"] = hostile
            try:
                db_guard.assert_migration_target(dsn)
                failures.append(f"R2 accepted a migration to another {label}")
            except db_guard.UnsafeTestDatabaseError:
                print(f"[verify] R2 refused {label} = ok")
        os.environ["DATABASE_URL"] = dsn

        # --- 7. B3-A R3: a failed item write discards the transition -------- #
        #
        # On PostgreSQL the SAVEPOINT inside the transition is rolled back with
        # the outer transaction, so the order, its history row, its log and its
        # outbox event must all disappear together.
        r3_order = await _seed(factory)
        real_mark = batch_operation_service.mark_item_in_session

        async def _explode(*args, **kwargs):
            raise RuntimeError("item write failed on purpose")

        batch_operation_service.mark_item_in_session = _explode
        try:
            r3_result = await order_batch_service.transition_batch(
                factory,
                principal=principal,
                items=[
                    order_batch_service.BatchItemRequest(order_id=r3_order)
                ],
                dimension="order",
                target_status="confirmed",
                batch_key=f"b3a-r3-{uuid4().hex[:12]}",
                trace_id="b3a-r3",
            )
        finally:
            batch_operation_service.mark_item_in_session = real_mark

        r3_status = (
            await _fetch_one(factory, select(Order).where(Order.id == r3_order))
        ).status
        r3_history = await _fetch_all(
            factory,
            select(OrderStatusHistory).where(
                OrderStatusHistory.order_id == r3_order
            ),
        )
        r3_logs = await _fetch_all(
            factory,
            select(OperationLog).where(OperationLog.target_id == str(r3_order)),
        )
        r3_events = await _fetch_all(
            factory,
            select(OutboxEvent).where(
                OutboxEvent.aggregate_id == str(r3_order)
            ),
        )
        r3_item = await _fetch_one_item(factory, r3_order)
        r3_operation = await _fetch_one(
            factory, select(BatchOperation).where(BatchOperation.id == r3_result.operation_id)
        )
        print(
            f"[verify] R3 order={r3_status} history={len(r3_history)} "
            f"log={len(r3_logs)} outbox={len(r3_events)} "
            f"item={r3_item.outcome if r3_item else None} "
            f"operation={r3_operation.status if r3_operation else None}"
        )
        check(r3_status == "created", f"the order still moved to {r3_status}")
        check(not r3_history, "history survived a failed item write")
        check(not r3_logs, "operation log survived a failed item write")
        check(not r3_events, "outbox event survived a failed item write")
        check(
            r3_item is not None and r3_item.outcome != "succeeded",
            "the item claimed success",
        )
        check(
            r3_operation is not None and r3_operation.status == "aborted",
            "the operation was not reported as aborted",
        )

        # --- 8. downgrade / upgrade round trip ---------------------------- #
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
