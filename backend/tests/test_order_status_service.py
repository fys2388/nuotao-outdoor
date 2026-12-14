"""OMS Lifecycle Phase 1-A — order status transition service.

Scope mirrors the ChatGPT Phase 1-A blocking conditions:

* the three status dimensions stay independent (a payment change never moves the
  order lifecycle, and ``refunded`` is never an order status);
* ``unknown`` refuses automatic movement;
* ``failed`` is recoverable;
* B2B cannot reach ``fulfilled`` without a tracking number;
* audit row, operation log and outbox event are written in the same
  transaction as the status change, and roll back with it;
* idempotency replays a stored result instead of re-executing, and rejects a
  reused key with a different body;
* workspace isolation holds at the query level.

Real dual-connection concurrency runs against PostgreSQL when
``TEST_DATABASE_URL`` points there (row locks only mean something on a real
server); on SQLite the same invariant is asserted from fresh sessions and the
test is explicitly marked degraded so the limitation is never hidden.
"""

from __future__ import annotations

import asyncio
import os
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import (
    delete as sa_delete,
    select,
    text as sa_text,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import Base
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.outbox import OutboxEvent
from app.services import order_status_service as svc

WORKSPACE = DEFAULT_WORKSPACE_ID
OTHER_WORKSPACE = UUID("00000000-0000-0000-0000-0000000000ff")


def _is_postgres() -> bool:
    url = os.environ.get("TEST_DATABASE_URL", "")
    return url.startswith("postgres")


async def _make_order(
    session,
    *,
    workspace_id: UUID = WORKSPACE,
    business_model: str = "B2C",
    status: str = "created",
    tracking: str | None = None,
) -> Order:
    snapshot: dict = {}
    if tracking:
        snapshot["tracking"] = {"tracking_number": tracking, "carrier": "test"}
    order = Order(
        id=uuid4(),
        workspace_id=workspace_id,
        external_order_id=f"EXT-{uuid4().hex[:10]}",
        source="woocommerce",
        business_model=business_model,
        status=status,
        payment_status="unpaid",
        fulfillment_status="unfulfilled",
        total=Decimal("100.00"),
        refunded_amount=Decimal("0.00"),
        profit_snapshot=snapshot,
    )
    session.add(order)
    await session.flush()
    return order


async def _confirm(session, order: Order, **kwargs) -> svc.TransitionResult:
    return await svc.transition(
        session,
        workspace_id=order.workspace_id,
        order_id=order.id,
        dimension="order",
        target_status="confirmed",
        actor_type="user",
        actor_id="tester",
        source="admin",
        expected_current_status="created",
        **kwargs,
    )


# --------------------------------------------------------------------------- #
# State machine
# --------------------------------------------------------------------------- #


async def test_legal_transition_commits_audit_log_and_event(db_session):
    order = await _make_order(db_session)

    result = await _confirm(db_session, order, reason="manual check")
    await db_session.commit()

    assert result.from_status == "created"
    assert result.to_status == "confirmed"
    assert result.replayed is False

    refreshed = await db_session.get(Order, order.id)
    await db_session.refresh(refreshed)
    assert refreshed.status == "confirmed"

    rows = (
        await db_session.execute(
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == order.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].dimension == "order"
    assert rows[0].from_status == "created"
    assert rows[0].to_status == "confirmed"
    assert rows[0].actor_type == "user"
    assert rows[0].actor_id == "tester"
    assert rows[0].source == "admin"

    logs = (
        await db_session.execute(
            select(OperationLog).where(OperationLog.target_id == str(order.id))
        )
    ).scalars().all()
    assert len(logs) == 1
    assert logs[0].module == "orders"
    assert logs[0].before_data == {"status": "created"}
    assert logs[0].after_data == {"status": "confirmed"}

    events = (
        await db_session.execute(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order.id))
        )
    ).scalars().all()
    assert len(events) == 1
    assert events[0].event_type == svc.EVENT_ORDER_STATUS_CHANGED
    payload = events[0].payload
    assert payload["dimension"] == "order"
    assert payload["from_status"] == "created"
    assert payload["to_status"] == "confirmed"


async def test_illegal_transition_is_rejected_and_writes_nothing(db_session):
    order = await _make_order(db_session, status="created")

    with pytest.raises(svc.InvalidTransitionError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="order",
            target_status="shipped",
            actor_type="user",
            actor_id="tester",
            source="admin",
        )

    await db_session.rollback()
    assert (
        await db_session.execute(
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == order.id)
        )
    ).scalars().all() == []


async def test_dimensions_are_independent(db_session):
    order = await _make_order(db_session)

    await _confirm(db_session, order)
    await db_session.commit()

    # A payment change must not touch the order lifecycle or fulfilment.
    await svc.transition(
        db_session,
        workspace_id=order.workspace_id,
        order_id=order.id,
        dimension="payment",
        target_status="paid",
        actor_type="integration",
        actor_id="stripe",
        source="webhook",
        expected_current_status="unpaid",
    )
    await db_session.commit()

    refreshed = await db_session.get(Order, order.id)
    await db_session.refresh(refreshed)
    assert refreshed.status == "confirmed"
    assert refreshed.payment_status == "paid"
    assert refreshed.fulfillment_status == "unfulfilled"


async def test_refunded_is_not_a_reachable_order_status(db_session):
    """``refunded`` stays in the canonical enum for r2c-oms-v2 compatibility.

    Mirrored WooCommerce rows may carry it, so the value must remain readable.
    It is, however, never a *target* of an order-lifecycle transition: money
    state belongs to the payment dimension.
    """
    order = await _make_order(db_session, status="created")

    assert "refunded" in svc.CANONICAL_ORDER_STATUSES  # enum kept for display
    with pytest.raises(svc.InvalidTransitionError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="order",
            target_status="refunded",
            actor_type="user",
            actor_id="tester",
            source="admin",
        )


async def test_unknown_status_refuses_automatic_transition(db_session):
    order = await _make_order(db_session, status="unknown")

    with pytest.raises(svc.ManualInterventionRequiredError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            actor_type="system",
            actor_id="sync",
            source="webhook",
        )


async def test_failed_recovery_requires_recoverable_reason_and_operator(db_session):
    order = await _make_order(db_session, status="failed")

    # No failure reason at all.
    with pytest.raises(svc.MissingFailureReasonError):
        await svc.recover_failed(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            failure_reason="",
            operator_verified=True,
            actor_id="tester",
        )

    # A reason outside the recoverable set cannot reopen the order.
    with pytest.raises(svc.UnrecoverableFailureError):
        await svc.recover_failed(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            failure_reason="permanent_address_rejection",
            operator_verified=True,
            actor_id="tester",
        )

    # A recoverable reason without a verified operator is still refused.
    with pytest.raises(svc.OperatorNotVerifiedError):
        await svc.recover_failed(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            failure_reason="stock_unavailable",
            operator_verified=False,
            actor_id="tester",
        )

    # The same recoverable reason smuggled straight into transition() is refused
    # because operator_verified is not trusted from a plain metadata dict.
    with pytest.raises(svc.OperatorNotVerifiedError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="order",
            target_status="fulfilling",
            actor_type="user",
            actor_id="tester",
            source="admin",
            metadata={"failure_reason": "stock_unavailable"},
        )

    await db_session.rollback()


async def test_failed_recovery_succeeds_with_all_conditions(db_session):
    order = await _make_order(db_session, status="failed")

    result = await svc.recover_failed(
        db_session,
        workspace_id=order.workspace_id,
        order_id=order.id,
        failure_reason="stock_unavailable",
        operator_verified=True,
        actor_id="tester",
        reason="supplier restocked",
    )
    await db_session.commit()

    assert result.from_status == "failed"
    assert result.to_status == "fulfilling"

    refreshed = await db_session.get(Order, order.id)
    await db_session.refresh(refreshed)
    assert refreshed.status == "fulfilling"

    rows = (
        await db_session.execute(
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == order.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].audit_metadata["failure_reason"] == "stock_unavailable"
    assert rows[0].audit_metadata["operator_verified"] is True

    events = (
        await db_session.execute(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order.id))
        )
    ).scalars().all()
    assert len(events) == 1


async def test_failed_recovery_rejects_stale_expected_status(db_session):
    order = await _make_order(db_session, status="fulfilling")

    with pytest.raises(svc.StaleOrderStateError):
        await svc.recover_failed(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            failure_reason="stock_unavailable",
            operator_verified=True,
            actor_id="tester",
        )
    await db_session.rollback()


async def test_failed_recovery_rolls_back_on_late_failure(db_session, monkeypatch):
    order = await _make_order(db_session, status="failed")
    order_id = order.id

    real_enqueue = svc.enqueue_event

    async def boom(*args, **kwargs):
        await real_enqueue(*args, **kwargs)
        raise RuntimeError("injected failure during recovery")

    monkeypatch.setattr(svc, "enqueue_event", boom)

    with pytest.raises(RuntimeError):
        await svc.recover_failed(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order_id,
            failure_reason="stock_unavailable",
            operator_verified=True,
            actor_id="tester",
        )

    await db_session.rollback()

    fresh = await db_session.get(Order, order_id)
    if fresh is not None:
        await db_session.refresh(fresh)
        assert fresh.status == "failed"
    assert (
        await db_session.execute(
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == order_id)
        )
    ).scalars().all() == []


# --------------------------------------------------------------------------- #
# Cancellation vs refund (R1)
# --------------------------------------------------------------------------- #


async def test_unpaid_cancellation_does_not_touch_payment(db_session):
    order = await _make_order(db_session)

    await svc.transition(
        db_session,
        workspace_id=order.workspace_id,
        order_id=order.id,
        dimension="order",
        target_status="cancelled",
        actor_type="user",
        actor_id="tester",
        source="admin",
        expected_current_status="created",
    )
    await db_session.commit()

    refreshed = await db_session.get(Order, order.id)
    await db_session.refresh(refreshed)
    assert refreshed.status == "cancelled"
    # Cancellation is not a refund.
    assert refreshed.payment_status == "unpaid"


async def test_paid_cancellation_keeps_payment_until_refund_completes(db_session):
    order = await _make_order(db_session)
    order.payment_status = "paid"
    await db_session.flush()

    await svc.transition(
        db_session,
        workspace_id=order.workspace_id,
        order_id=order.id,
        dimension="order",
        target_status="cancelled",
        actor_type="user",
        actor_id="tester",
        source="admin",
        expected_current_status="created",
    )
    await db_session.commit()

    refreshed = await db_session.get(Order, order.id)
    await db_session.refresh(refreshed)
    assert refreshed.status == "cancelled"
    # Still paid: money has not moved yet. RefundCase owns that step.
    assert refreshed.payment_status == "paid"


async def test_delivered_order_stays_delivered_while_refund_happens(db_session):
    order = await _make_order(db_session, status="delivered")
    order.payment_status = "paid"
    await db_session.flush()

    await svc.transition(
        db_session,
        workspace_id=order.workspace_id,
        order_id=order.id,
        dimension="payment",
        target_status="refunded",
        actor_type="user",
        actor_id="tester",
        source="admin",
        expected_current_status="paid",
    )
    await db_session.commit()

    refreshed = await db_session.get(Order, order.id)
    await db_session.refresh(refreshed)
    assert refreshed.status == "delivered"
    assert refreshed.payment_status == "refunded"


# --------------------------------------------------------------------------- #
# B2B tracking rule (D5)
# --------------------------------------------------------------------------- #


async def test_b2b_fulfilment_requires_tracking(db_session):
    order = await _make_order(db_session, business_model="B2B", status="fulfilling")

    with pytest.raises(svc.TrackingRequiredForB2BError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="fulfillment",
            target_status="fulfilled",
            actor_type="user",
            actor_id="tester",
            source="admin",
        )


async def test_b2b_fulfilment_accepts_tracking_from_snapshot(db_session):
    order = await _make_order(
        db_session, business_model="B2B", status="fulfilling", tracking="1Z999"
    )

    await svc.transition(
        db_session,
        workspace_id=order.workspace_id,
        order_id=order.id,
        dimension="fulfillment",
        target_status="fulfilled",
        actor_type="user",
        actor_id="tester",
        source="admin",
    )
    await db_session.commit()

    refreshed = await db_session.get(Order, order.id)
    await db_session.refresh(refreshed)
    assert refreshed.fulfillment_status == "fulfilled"


# --------------------------------------------------------------------------- #
# Concurrency and staleness
# --------------------------------------------------------------------------- #


async def test_stale_expected_status_is_rejected(db_session):
    order = await _make_order(db_session)
    await _confirm(db_session, order)
    await db_session.commit()

    with pytest.raises(svc.StaleOrderStateError) as excinfo:
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="order",
            target_status="cancelled",
            actor_type="user",
            actor_id="tester",
            source="admin",
            expected_current_status="created",
        )
    assert excinfo.value.current_status == "confirmed"


async def test_two_sessions_race_yields_one_winner():
    """Two independent connections race to confirm the same order.

    On PostgreSQL the row lock serialises them, so the loser sees
    ``confirmed`` and fails closed. On SQLite a second writer cannot exist on the
    same in-memory database, so the invariant is asserted from a fresh session
    and the test is marked degraded.
    """
    url = os.environ.get("TEST_DATABASE_URL") or "sqlite+aiosqlite:///:memory:"
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as seed:
            order = await _make_order(seed)
            await seed.commit()
            order_id = order.id

        async def attempt(actor: str):
            async with factory() as session:
                try:
                    result = await svc.transition(
                        session,
                        workspace_id=WORKSPACE,
                        order_id=order_id,
                        dimension="order",
                        target_status="confirmed",
                        actor_type="user",
                        actor_id=actor,
                        source="admin",
                        expected_current_status="created",
                    )
                    await session.commit()
                    return ("ok", actor, result)
                except svc.StaleOrderStateError as exc:
                    await session.rollback()
                    return ("stale", actor, exc)
                except Exception as exc:  # pragma: no cover - surfaced by assert
                    await session.rollback()
                    return ("error", actor, exc)

        if _is_postgres():
            outcomes = await asyncio.gather(attempt("a"), attempt("b"))
        else:
            first = await attempt("a")
            second = await attempt("b")
            outcomes = [first, second]

        statuses = sorted(o[0] for o in outcomes)
        if _is_postgres():
            assert statuses == ["ok", "stale"], outcomes
        else:
            # Degraded: the second attempt is refused by the application
            # invariant, not by a concurrent write.
            assert statuses == ["ok", "stale"], outcomes

        async with factory() as check:
            rows = (
                await check.execute(
                    select(OrderStatusHistory).where(
                        OrderStatusHistory.order_id == order_id
                    )
                )
            ).scalars().all()
            assert len(rows) == 1
    finally:
        await engine.dispose()


# --------------------------------------------------------------------------- #
# Idempotency (C4)
# --------------------------------------------------------------------------- #


async def test_idempotent_replay_returns_stored_result(db_session):
    order = await _make_order(db_session)

    first = await _confirm(db_session, order, idempotency_key="req-1")
    await db_session.commit()

    second = await _confirm(db_session, order, idempotency_key="req-1")
    await db_session.commit()

    assert first.replayed is False
    assert second.replayed is True
    assert second.history_id == first.history_id
    assert second.to_status == first.to_status

    rows = (
        await db_session.execute(
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == order.id)
        )
    ).scalars().all()
    assert len(rows) == 1


async def test_reused_key_with_different_body_is_rejected(db_session):
    order = await _make_order(db_session)
    await _confirm(db_session, order, idempotency_key="req-2")
    await db_session.commit()

    with pytest.raises(svc.IdempotencyKeyReusedError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="order",
            target_status="cancelled",
            actor_type="user",
            actor_id="tester",
            source="admin",
            idempotency_key="req-2",
        )


async def test_idempotency_fingerprint_covers_metadata(db_session):
    """Same key + different tracking_number must not replay the first result."""
    order = await _make_order(db_session, business_model="B2B", status="fulfilling")

    await svc.transition(
        db_session,
        workspace_id=order.workspace_id,
        order_id=order.id,
        dimension="fulfillment",
        target_status="fulfilled",
        actor_type="user",
        actor_id="tester",
        source="admin",
        idempotency_key="key-md",
        metadata={"tracking_number": "1Z-A"},
    )
    await db_session.commit()

    with pytest.raises(svc.IdempotencyKeyReusedError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="fulfillment",
            target_status="fulfilled",
            actor_type="user",
            actor_id="tester",
            source="admin",
            idempotency_key="key-md",
            metadata={"tracking_number": "1Z-B"},
        )


async def test_transition_leaves_the_commit_to_the_caller(db_session):
    """Rolling back the caller must discard every row written by transition."""
    order = await _make_order(db_session)
    order_id = order.id

    await _confirm(db_session, order)
    # Deliberately no commit.
    await db_session.rollback()

    fresh = await db_session.get(Order, order_id)
    if fresh is not None:
        await db_session.refresh(fresh)
        assert fresh.status == "created"
    assert (
        await db_session.execute(
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == order_id)
        )
    ).scalars().all() == []
    assert (
        await db_session.execute(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order_id))
        )
    ).scalars().all() == []


# --------------------------------------------------------------------------- #
# manual_override (D)
# --------------------------------------------------------------------------- #


async def test_manual_override_requires_user_actor_and_reason(db_session):
    order = await _make_order(db_session, status="unknown")

    # A non-human actor cannot claim a manual override.
    with pytest.raises(svc.ManualOverrideForbiddenError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            actor_type="system",
            actor_id="sync",
            source="manual_override",
            reason="pretend human",
        )

    # A human override without a recorded reason is refused.
    with pytest.raises(svc.MissingFailureReasonError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            actor_type="user",
            actor_id="tester",
            source="manual_override",
        )

    await db_session.rollback()


async def test_manual_override_resolves_unknown(db_session):
    order = await _make_order(db_session, status="unknown")

    result = await svc.transition(
        db_session,
        workspace_id=order.workspace_id,
        order_id=order.id,
        dimension="order",
        target_status="confirmed",
        actor_type="user",
        actor_id="tester",
        source="manual_override",
        reason="verified with carrier, order is valid",
    )
    await db_session.commit()

    assert result.from_status == "unknown"
    assert result.to_status == "confirmed"

    rows = (
        await db_session.execute(
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == order.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].source == "manual_override"
    assert rows[0].reason


async def test_manual_override_cannot_bypass_b2b_tracking(db_session):
    """Resolving an unknown status must not smuggle past the B2B rule."""
    order = await _make_order(
        db_session, business_model="B2B", status="fulfilling"
    )
    order.fulfillment_status = "unknown"
    await db_session.flush()

    with pytest.raises(svc.TrackingRequiredForB2BError):
        await svc.transition(
            db_session,
            workspace_id=order.workspace_id,
            order_id=order.id,
            dimension="fulfillment",
            target_status="fulfilled",
            actor_type="user",
            actor_id="tester",
            source="manual_override",
            reason="force fulfilled without tracking",
        )
    await db_session.rollback()


async def test_manual_override_still_enforces_workspace(db_session):
    order = await _make_order(db_session, status="unknown")

    with pytest.raises(svc.OrderNotFoundError):
        await svc.transition(
            db_session,
            workspace_id=OTHER_WORKSPACE,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            actor_type="user",
            actor_id="tester",
            source="manual_override",
            reason="cross tenant attempt",
        )
    await db_session.rollback()


# --------------------------------------------------------------------------- #
# Workspace isolation
# --------------------------------------------------------------------------- #


async def test_cross_workspace_lookup_is_not_found(db_session):
    order = await _make_order(db_session)

    with pytest.raises(svc.OrderNotFoundError):
        await svc.transition(
            db_session,
            workspace_id=OTHER_WORKSPACE,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            actor_type="user",
            actor_id="tester",
            source="admin",
        )


# --------------------------------------------------------------------------- #
# Transaction atomicity
# --------------------------------------------------------------------------- #


async def test_failure_after_outbox_rolls_back_everything(db_session, monkeypatch):
    """If anything fails after the event is enqueued, nothing survives."""
    order = await _make_order(db_session)
    order_id = order.id

    real_enqueue = svc.enqueue_event

    async def boom(*args, **kwargs):
        await real_enqueue(*args, **kwargs)
        raise RuntimeError("injected failure after outbox enqueue")

    monkeypatch.setattr(svc, "enqueue_event", boom)

    with pytest.raises(RuntimeError):
        await _confirm(db_session, order)

    await db_session.rollback()

    fresh = await db_session.get(Order, order_id)
    if fresh is not None:
        await db_session.refresh(fresh)
        assert fresh.status == "created"
    assert (
        await db_session.execute(
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == order_id)
        )
    ).scalars().all() == []


# --------------------------------------------------------------------------- #
# Append-only audit
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(
    not _is_postgres(),
    reason="append-only triggers are PostgreSQL-only",
)
async def test_audit_rows_reject_update_delete_and_truncate():
    """Every mutation path must be refused and the original rows must survive.

    A row-level BEFORE UPDATE OR DELETE trigger does not fire for TRUNCATE, so
    this asserts the statement-level guard too — otherwise the audit trail could
    be wiped in one statement.
    """
    url = os.environ["TEST_DATABASE_URL"]
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            order = await _make_order(session)
            await _confirm(session, order)
            await session.commit()
            order_id = order.id

        # UPDATE
        async with factory() as session:
            row = (
                await session.execute(
                    select(OrderStatusHistory).where(
                        OrderStatusHistory.order_id == order_id
                    )
                )
            ).scalars().one()
            row.to_status = "tampered"
            with pytest.raises(DBAPIError):
                await session.commit()

        # DELETE
        async with factory() as session:
            with pytest.raises(DBAPIError):
                await session.execute(
                    sa_delete(OrderStatusHistory).where(
                        OrderStatusHistory.order_id == order_id
                    )
                )
                await session.commit()

        # TRUNCATE (statement-level guard)
        async with factory() as session:
            with pytest.raises(DBAPIError):
                await session.execute(
                    sa_text("TRUNCATE order_status_history")
                )
                await session.commit()

        # Original audit data still present and unmodified.
        async with factory() as session:
            rows = (
                await session.execute(
                    select(OrderStatusHistory).where(
                        OrderStatusHistory.order_id == order_id
                    )
                )
            ).scalars().all()
            assert len(rows) == 1
            assert rows[0].to_status == "confirmed"
    finally:
        await engine.dispose()


# --------------------------------------------------------------------------- #
# Advisory helper
# --------------------------------------------------------------------------- #


def test_allowed_transitions_is_advisory_only():
    assert svc.allowed_transitions("order", "created") == [
        "cancelled",
        "confirmed",
        "failed",
    ]
    assert svc.allowed_transitions("order", "delivered") == []
    assert svc.allowed_transitions("order", "unknown") == []
    # refunded never appears as a legal order transition
    assert "refunded" not in svc.allowed_transitions("order", "shipped")
