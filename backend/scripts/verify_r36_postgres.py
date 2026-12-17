"""Standalone R3-6 verification against a real PostgreSQL database.

``tests/conftest.py`` seeds its admin user from a *sync* fixture via
``asyncio.run``, while ``db_session`` is async; SQLite tolerates the two loops
because aiosqlite runs in a thread pool, but asyncpg binds a connection to one
loop. This script therefore builds the whole scenario inside a single loop, so
the reported dialect and the persisted rows come from PostgreSQL rather than
from the default in-memory SQLite engine.

Usage::

    $env:TEST_DATABASE_URL = "<postgres dsn>"
    python scripts/verify_r36_postgres.py
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import sys
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from app.core.database import Base
from app.core.principal import principal_from_user
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.outbox import OutboxEvent
from app.services import order_batch_service, order_status_service
from tests import db_guard

WORKSPACE = DEFAULT_WORKSPACE_ID
BATCH_KEY = "r36-postgres-verification"


def _mask(dsn: str) -> str:
    """Hide the password before printing the connection target."""
    if "@" not in dsn:
        return dsn
    head, tail = dsn.split("@", 1)
    if ":" not in head:
        return dsn
    scheme_user, _secret = head.rsplit(":", 1)
    return f"{scheme_user}:***@{tail}"


async def _seed_order(factory, status: str = "created") -> UUID:
    order_id = uuid4()
    async with factory() as session:
        session.add(
            Order(
                id=order_id,
                workspace_id=WORKSPACE,
                external_order_id=f"R36-{uuid4().hex[:10]}",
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


async def _counts(factory, order_id: UUID) -> tuple[int, int, int]:
    async with factory() as session:
        history = (
            await session.execute(
                select(OrderStatusHistory).where(
                    OrderStatusHistory.order_id == order_id
                )
            )
        ).scalars().all()
        logs = (
            await session.execute(
                select(OperationLog).where(OperationLog.target_id == str(order_id))
            )
        ).scalars().all()
        events = (
            await session.execute(
                select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order_id))
            )
        ).scalars().all()
        return len(history), len(logs), len(events)


async def _order_status(factory, order_id: UUID) -> str | None:
    async with factory() as session:
        order = (
            await session.execute(select(Order).where(Order.id == order_id))
        ).scalars().first()
        return None if order is None else order.status


async def main() -> int:
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        print("FAIL: TEST_DATABASE_URL is not set")
        return 2

    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as conn:
            dialect = conn.dialect.name
            version = (
                await conn.execute(text("select version()"))
            ).scalar_one()
        print(f"[verify] engine dialect = {dialect}")
        print(f"[verify] server          = {version.split(',')[0]}")
        print(f"[verify] target          = {_mask(dsn)}")
        if dialect != "postgresql":
            print(f"FAIL: expected postgresql, got {dialect}")
            return 3

        # Destructive setup goes through the shared guard; it refuses unless
        # the target is a declared disposable database and resets only the
        # dedicated test schema.
        async with db_guard.open_test_schema(engine, dsn) as decision:
            print(f"[verify] guard schema  = {decision.schema}")
            async with engine.begin() as conn:
                await conn.execute(text(f'SET search_path TO "{decision.schema}"'))
                without_history = [
                    table
                    for table in Base.metadata.sorted_tables
                    if table.name != "order_status_history"
                ]
                await conn.run_sync(
                    lambda sync_conn: Base.metadata.create_all(
                        sync_conn, tables=without_history
                    )
                )
                await conn.execute(
                    text(
                        "ALTER TABLE orders ADD CONSTRAINT "
                        "uq_orders_workspace_id_id UNIQUE (workspace_id, id)"
                    )
                )
                await conn.run_sync(
                    lambda sync_conn: Base.metadata.create_all(
                        sync_conn, tables=[OrderStatusHistory.__table__]
                    )
                )

        factory = async_sessionmaker(engine, expire_on_commit=False)
        ids = [await _seed_order(factory) for _ in range(4)]

        principal = principal_from_user(
            user_id="r36-verifier",
            role="admin",
            workspace_id=WORKSPACE,
            channel="api",
        )

        original_transition = order_status_service.transition
        calls: list[UUID] = []

        async def wrapped_transition(session, **kwargs):
            index = len(calls)
            calls.append(kwargs["order_id"])
            if index == 2:
                raise OperationalError(
                    "SELECT", {}, Exception("connection lost during transition")
                )
            return await original_transition(session, **kwargs)

        order_status_service.transition = wrapped_transition
        try:
            result = await order_batch_service.transition_batch(
                factory,
                principal=principal,
                items=[
                    order_batch_service.BatchItemRequest(order_id=oid)
                    for oid in ids
                ],
                dimension="order",
                target_status="confirmed",
                batch_key=BATCH_KEY,
            )
        finally:
            order_status_service.transition = original_transition

        print(f"[verify] succeeded     = {result.succeeded}")
        print(f"[verify] processed     = {result.processed}")
        print(f"[verify] total         = {result.total}")
        print(f"[verify] aborted       = {result.aborted}")
        print(f"[verify] abort_reason  = {result.abort_reason}")
        print(f"[verify] calls         = {len(calls)} (ids[:3]={calls == ids[:3]})")

        failures: list[str] = []
        if result.succeeded != 2:
            failures.append(f"succeeded={result.succeeded} != 2")
        if result.processed != 3:
            failures.append(f"processed={result.processed} != 3")
        if result.total != 4:
            failures.append(f"total={result.total} != 4")
        if result.aborted is not True:
            failures.append("aborted is not True")
        if result.abort_reason is None or (
            result.abort_reason.value != "INFRASTRUCTURE_ERROR"
        ):
            failures.append(f"abort_reason={result.abort_reason}")
        if calls != ids[:3]:
            failures.append("calls did not stop after the third order")

        for label, order_id in zip(("first", "second"), ids[:2], strict=True):
            counts = await _counts(factory, order_id)
            status = await _order_status(factory, order_id)
            print(f"[verify] {label:6s} order  counts={counts} status={status}")
            if counts != (1, 1, 1):
                failures.append(f"{label} counts={counts} != (1, 1, 1)")
            if status != "confirmed":
                failures.append(f"{label} status={status} != confirmed")

        for label, order_id in zip(("third", "fourth"), ids[2:], strict=True):
            counts = await _counts(factory, order_id)
            status = await _order_status(factory, order_id)
            print(f"[verify] {label:6s} order  counts={counts} status={status}")
            if counts != (0, 0, 0):
                failures.append(f"{label} counts={counts} != (0, 0, 0)")
            if status != "created":
                failures.append(f"{label} status={status} != created")

        digest = hashlib.sha256(
            Path(__file__).read_bytes()
        ).hexdigest()
        print(f"[verify] script sha256 = {digest}")

        if failures:
            print("RESULT: FAIL")
            for item in failures:
                print(f"  - {item}")
            return 1
        print("RESULT: PASS (R3-6 verified on PostgreSQL)")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
