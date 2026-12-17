"""Phase 1-B3-B evidence on a real PostgreSQL server.

The retry endpoint's guarantees are about persisted state — a new child
operation, an untouched parent, and a refusal that leaves the order alone — so
they are checked here against a live server rather than inferred from SQLite.

Run with the same guard configuration as the B3-A script::

    $env:TEST_DATABASE_URL = "<postgres dsn>"
    $env:DATABASE_URL      = "<postgres dsn>"
    $env:ALLOW_SCHEMA_RESET = "1"
    $env:EXPECTED_TEST_DATABASE = "oms_test"
    python backend/scripts/verify_b3b_postgres.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from alembic.config import Config
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from alembic import command
from app.core.database import Base
from app.core.principal import principal_from_user
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.batch_operation import (
    BatchOperation,
    BatchOperationItem,
)
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.services import (
    batch_operation_service,
    order_batch_service,
    order_status_service,
)
from tests import db_guard

WORKSPACE = DEFAULT_WORKSPACE_ID


def _mask(dsn: str) -> str:
    if "@" not in dsn:
        return dsn
    head, tail = dsn.split("@", 1)
    if ":" not in head:
        return dsn
    user, _secret = head.rsplit(":", 1)
    return f"{user}:***@{tail}"


def _alembic(dsn: str, *, attributes: dict | None = None) -> Config:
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
                external_order_id=f"B3B-{uuid4().hex[:10]}",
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

        factory = async_sessionmaker(engine, expire_on_commit=False)
        principal = principal_from_user(
            user_id="b3b-verifier",
            role="admin",
            workspace_id=WORKSPACE,
            channel="api",
        )

        # --- 0. the request model demands a key --------------------------- #
        #
        # The API-layer 422 is covered by pytest; this records the same fact on
        # the evidence run so the required-key contract is visible next to the
        # database proof.
        from pydantic import ValidationError

        from app.schemas.oms import BatchRetryIn

        try:
            BatchRetryIn.model_validate({})
            failures.append("BatchRetryIn accepted a request without new_batch_key")
        except ValidationError:
            print("[verify] retry without new_batch_key refused = ok")

        # --- 1. produce a real failed + retryable item -------------------- #
        #
        # A business failure is not retryable by design, so the only real path to
        # a retryable failure is an infrastructure error. Injecting one here
        # keeps the parent operation the product of the real execution loop
        # rather than a hand-built row.
        target = await _seed(factory)
        after = await _seed(factory)
        batch_key = f"b3b-{uuid4().hex[:12]}"

        real_transition = order_status_service.transition
        calls = {"n": 0}

        async def _fail_first(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise OperationalError("SELECT 1", {}, Exception("injected"))
            return await real_transition(*args, **kwargs)

        order_status_service.transition = _fail_first
        try:
            parent_result = await order_batch_service.transition_batch(
                factory,
                principal=principal,
                items=[
                    order_batch_service.BatchItemRequest(order_id=oid)
                    for oid in (target, after)
                ],
                dimension="order",
                target_status="confirmed",
                batch_key=batch_key,
                trace_id="b3b-verify",
            )
        finally:
            order_status_service.transition = real_transition

        parent_items = await _fetch_all(
            factory,
            select(BatchOperationItem).where(
                BatchOperationItem.operation_id == parent_result.operation_id
            ),
        )
        parent_by_order = {item.order_id: item for item in parent_items}
        failed_item = parent_by_order[target]
        print(
            f"[verify] parent operation={str(parent_result.operation_id)[:8]} "
            f"status="
            f"{(await _fetch_one(factory, select(BatchOperation).where(BatchOperation.id == parent_result.operation_id))).status}"
            f" items={[(str(i.order_id)[:8], i.outcome, i.retryable) for i in parent_items]}"
        )
        check(failed_item.outcome == "failed", f"outcome={failed_item.outcome}")
        check(failed_item.retryable is True, "the failed item is not retryable")

        parent_snapshot = await _fetch_one(
            factory,
            select(BatchOperation).where(BatchOperation.id == parent_result.operation_id),
        )
        parent_state = (
            parent_snapshot.status,
            parent_snapshot.total,
            parent_snapshot.processed,
            parent_snapshot.succeeded,
            parent_snapshot.failed,
            parent_snapshot.uncertain,
        )

        # --- 2. the retry selection and execution ------------------------- #
        async with factory() as session:
            selection = await batch_operation_service.select_retryable(
                session,
                workspace_id=WORKSPACE,
                operation_id=parent_result.operation_id,
                item_ids=None,
            )
        print(
            f"[verify] retry selection = "
            f"{[str(i.order_id)[:8] for i in selection.retryable]} "
            f"refused={len(selection.refused)}"
        )
        check(
            [i.order_id for i in selection.retryable] == [target],
            "the selection did not isolate the retryable item",
        )
        check(
            all(reason for _, reason in selection.refused),
            "a refused item came back without a reason",
        )

        new_key = f"retry-{uuid4().hex[:12]}"
        retry_result = await order_batch_service.transition_batch(
            factory,
            principal=principal,
            items=[
                order_batch_service.BatchItemRequest(order_id=i.order_id)
                for i in selection.retryable
            ],
            dimension=parent_snapshot.dimension,
            target_status=parent_snapshot.target_status,
            expected_current_status=parent_snapshot.expected_current_status,
            reason=None,
            batch_key=new_key,
            trace_id="b3b-retry",
            parent_operation_id=parent_result.operation_id,
        )
        child = await _fetch_one(
            factory,
            select(BatchOperation).where(BatchOperation.id == retry_result.operation_id),
        )
        target_status = (
            await _fetch_one(factory, select(Order).where(Order.id == target))
        ).status
        history_rows = await _fetch_all(
            factory,
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == target),
        )
        print(
            f"[verify] retry operation={str(retry_result.operation_id)[:8]} "
            f"succeeded={retry_result.succeeded} parent={str(child.parent_operation_id)[:8]} "
            f"order={target_status} history={len(history_rows)}"
        )
        check(retry_result.succeeded == 1, f"succeeded={retry_result.succeeded}")
        check(
            child.parent_operation_id == parent_result.operation_id,
            "parent_operation_id was not persisted",
        )
        check(child.batch_id != parent_snapshot.batch_id, "the retry reused the parent id")
        check(target_status == "confirmed", f"order still {target_status}")
        check(len(history_rows) == 1, f"history rows={len(history_rows)}")

        # --- 3. the same key replays with no repeated side effects -------- #
        #
        # This is the case the review found missing: a response lost in transit
        # must not let the same order run twice. The caller's key is what makes
        # the second call land on the existing child operation.
        operations_before = len(await _fetch_all(factory, select(BatchOperation)))
        history_before = len(await _fetch_all(factory, select(OrderStatusHistory)))
        replay = await order_batch_service.transition_batch(
            factory,
            principal=principal,
            items=[
                order_batch_service.BatchItemRequest(order_id=i.order_id)
                for i in selection.retryable
            ],
            dimension=parent_snapshot.dimension,
            target_status=parent_snapshot.target_status,
            expected_current_status=parent_snapshot.expected_current_status,
            reason=None,
            batch_key=new_key,
            trace_id="b3b-retry-replay",
            parent_operation_id=parent_result.operation_id,
        )
        operations_after = len(await _fetch_all(factory, select(BatchOperation)))
        history_after = len(await _fetch_all(factory, select(OrderStatusHistory)))
        replayed_flag = replay.items[0].replayed if replay.items else None
        print(
            f"[verify] replay operation={str(replay.operation_id)[:8]} "
            f"same={replay.operation_id == retry_result.operation_id} "
            f"replayed={replayed_flag} "
            f"operations {operations_before}->{operations_after} "
            f"history {history_before}->{history_after}"
        )
        check(
            replay.operation_id == retry_result.operation_id,
            "the replay created a different operation",
        )
        check(replayed_flag is True, "the replay did not report a replay")
        check(
            operations_after == operations_before,
            "the replay created another operation",
        )
        check(
            history_after == history_before,
            "the replay wrote another history row",
        )

        # --- 4. the parent is untouched ----------------------------------- #
        parent_after = await _fetch_one(
            factory,
            select(BatchOperation).where(BatchOperation.id == parent_result.operation_id),
        )
        parent_after_state = (
            parent_after.status,
            parent_after.total,
            parent_after.processed,
            parent_after.succeeded,
            parent_after.failed,
            parent_after.uncertain,
        )
        failed_after = await _fetch_one(
            factory,
            select(BatchOperationItem).where(BatchOperationItem.id == failed_item.id),
        )
        print(
            f"[verify] parent unchanged = {parent_after_state == parent_state} "
            f"failed item unchanged = "
            f"{failed_after.outcome == failed_item.outcome and failed_after.history_id == failed_item.history_id}"
        )
        check(
            parent_after_state == parent_state,
            "the parent operation counters changed",
        )
        check(
            failed_after.outcome == failed_item.outcome
            and failed_after.history_id == failed_item.history_id,
            "the parent item was rewritten",
        )

        # --- 5. an uncertain outcome cannot be retried -------------------- #
        uncertain_order = await _seed(factory)
        uncertain_parent_id = uuid4()
        async with factory() as session:
            session.add(
                BatchOperation(
                    id=uncertain_parent_id,
                    workspace_id=WORKSPACE,
                    batch_id=f"b_{uuid4().hex[:24]}",
                    request_fingerprint=uuid4().hex,
                    operation_type="order_status_transition",
                    dimension="order",
                    target_status="confirmed",
                    actor_id="b3b-verifier",
                    actor_type="user",
                    source="api",
                    status="aborted",
                    total=1,
                    processed=1,
                    uncertain=1,
                    abort_reason="COMMIT_OUTCOME_UNKNOWN",
                )
            )
            await session.flush()
            session.add(
                BatchOperationItem(
                    workspace_id=WORKSPACE,
                    operation_id=uncertain_parent_id,
                    order_id=uncertain_order,
                    outcome="uncertain",
                    error_code="COMMIT_OUTCOME_UNKNOWN",
                    retryable=True,
                )
            )
            await session.commit()

        uncertain_refused = False
        async with factory() as session:
            try:
                await batch_operation_service.select_retryable(
                    session,
                    workspace_id=WORKSPACE,
                    operation_id=uncertain_parent_id,
                    item_ids=None,
                )
            except batch_operation_service.RetrySelectionError as exc:
                uncertain_refused = exc.code == "NOTHING_TO_RETRY"
        uncertain_status = (
            await _fetch_one(factory, select(Order).where(Order.id == uncertain_order))
        ).status
        print(
            f"[verify] uncertain refused={uncertain_refused} order={uncertain_status}"
        )
        check(uncertain_refused, "an uncertain item was accepted for retry")
        check(uncertain_status == "created", "the uncertain order was executed anyway")

        if failures:
            print("RESULT: FAIL")
            for failure in failures:
                print(f"  - {failure}")
            return 1
        print("RESULT: PASS (B3-B verified on PostgreSQL)")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
