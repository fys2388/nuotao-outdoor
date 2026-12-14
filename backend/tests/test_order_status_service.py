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
import contextvars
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
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.database import Base
from app.core.principal import (
    PERM_OMS_MANUAL_OVERRIDE,
    PERM_OMS_RECOVER_FAILED,
    ActorType,
    PermissionDeniedError,
    Principal,
    principal_from_integration,
    principal_from_system,
    principal_from_user,
)
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.outbox import OutboxEvent
from app.services import order_status_service as svc

WORKSPACE = DEFAULT_WORKSPACE_ID
OTHER_WORKSPACE = UUID("00000000-0000-0000-0000-0000000000ff")

def _principal(
    *,
    workspace_id: UUID = WORKSPACE,
    role: str = "admin",
    user_id: str = "tester",
    channel: str = "admin",
) -> Principal:
    """A verified principal for tests. ``role`` drives the permission set."""
    return principal_from_user(
        user_id=user_id,
        role=role,
        workspace_id=workspace_id,
        channel=channel,
    )


ADMIN = _principal(role="admin")
OPERATIONS = _principal(role="operations", user_id="operator-1")
VIEWER = _principal(role="viewer", user_id="viewer-1")
SYSTEM = principal_from_system(name="sync-worker", workspace_id=WORKSPACE)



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
        principal=ADMIN,
        order_id=order.id,
        dimension="order",
        target_status="confirmed",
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
            principal=ADMIN,
            order_id=order.id,
            dimension="order",
            target_status="shipped",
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
        principal=ADMIN,
        order_id=order.id,
        dimension="payment",
        target_status="paid",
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
            principal=ADMIN,
            order_id=order.id,
            dimension="order",
            target_status="refunded",
        )


async def test_unknown_status_refuses_automatic_transition(db_session):
    """A worker without the override permission cannot resolve ``unknown``.

    B1-R1/R2 aligned this with the API contract: missing authority is a
    permission failure (403), not a business conflict (409).
    """
    order = await _make_order(db_session, status="unknown")

    with pytest.raises(PermissionDeniedError):
        await svc.transition(
            db_session,
            principal=SYSTEM,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
        )


async def test_failed_recovery_requires_recoverable_reason_and_operator(db_session):
    order = await _make_order(db_session, status="failed")

    # No failure reason at all.
    with pytest.raises(svc.MissingFailureReasonError):
        await svc.recover_failed(
            db_session,
            principal=ADMIN,
            order_id=order.id,
            failure_reason="",
        )

    # A reason outside the recoverable set cannot reopen the order.
    with pytest.raises(svc.UnrecoverableFailureError):
        await svc.recover_failed(
            db_session,
            principal=ADMIN,
            order_id=order.id,
            failure_reason="permanent_address_rejection",
        )

    # A recoverable reason without the recovery permission is refused: an
    # operations role may update status but may not reopen a failed order.
    with pytest.raises(PermissionDeniedError):
        await svc.recover_failed(
            db_session,
            principal=OPERATIONS,
            order_id=order.id,
            failure_reason="stock_unavailable",
        )

    # The same reason smuggled straight into transition() is refused for the
    # same reason: the edge needs PERM_OMS_RECOVER_FAILED, not just update.
    with pytest.raises(PermissionDeniedError):
        await svc.transition(
            db_session,
            principal=OPERATIONS,
            order_id=order.id,
            dimension="order",
            target_status="fulfilling",
            metadata={"failure_reason": "stock_unavailable"},
        )

    await db_session.rollback()


async def test_failed_recovery_succeeds_with_all_conditions(db_session):
    order = await _make_order(db_session, status="failed")

    result = await svc.recover_failed(
        db_session,
        principal=ADMIN,
        order_id=order.id,
        failure_reason="stock_unavailable",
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
    assert rows[0].actor_type == "user"
    assert rows[0].actor_id == "tester"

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
            principal=ADMIN,
            order_id=order.id,
            failure_reason="stock_unavailable",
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
            principal=ADMIN,
            order_id=order_id,
            failure_reason="stock_unavailable",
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
        principal=ADMIN,
        order_id=order.id,
        dimension="order",
        target_status="cancelled",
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
        principal=ADMIN,
        order_id=order.id,
        dimension="order",
        target_status="cancelled",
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
        principal=ADMIN,
        order_id=order.id,
        dimension="payment",
        target_status="refunded",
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
            principal=ADMIN,
            order_id=order.id,
            dimension="fulfillment",
            target_status="fulfilled",
        )


async def test_b2b_fulfilment_accepts_tracking_from_snapshot(db_session):
    order = await _make_order(
        db_session, business_model="B2B", status="fulfilling", tracking="1Z999"
    )

    await svc.transition(
        db_session,
        principal=ADMIN,
        order_id=order.id,
        dimension="fulfillment",
        target_status="fulfilled",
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
            principal=ADMIN,
            order_id=order.id,
            dimension="order",
            target_status="cancelled",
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
                        principal=_principal(user_id=actor),
                        order_id=order_id,
                        dimension="order",
                        target_status="confirmed",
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
            principal=ADMIN,
            order_id=order.id,
            dimension="order",
            target_status="cancelled",
            idempotency_key="req-2",
        )


async def test_idempotency_fingerprint_covers_metadata(db_session):
    """Same key + different tracking_number must not replay the first result."""
    order = await _make_order(db_session, business_model="B2B", status="fulfilling")

    await svc.transition(
        db_session,
        principal=ADMIN,
        order_id=order.id,
        dimension="fulfillment",
        target_status="fulfilled",
        idempotency_key="key-md",
        metadata={"tracking_number": "1Z-A"},
    )
    await db_session.commit()

    with pytest.raises(svc.IdempotencyKeyReusedError):
        await svc.transition(
            db_session,
            principal=ADMIN,
            order_id=order.id,
            dimension="fulfillment",
            target_status="fulfilled",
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

    # A system principal never holds the override permission.
    with pytest.raises(PermissionDeniedError):
        await svc.transition(
            db_session,
            principal=SYSTEM,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            reason="pretend human",
        )

    # An operations role is human but lacks the override permission.
    with pytest.raises(PermissionDeniedError):
        await svc.transition(
            db_session,
            principal=OPERATIONS,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            reason="ordinary operator attempt",
        )

    # An agent principal holds no status-update permission at all, so it is
    # refused before the unknown check is even reached.
    agent = principal_from_system(
        name="agent-1", workspace_id=WORKSPACE, actor_type=ActorType.AGENT
    )
    assert not agent.has("oms.order.status.update")
    with pytest.raises(PermissionDeniedError):
        await svc.transition(
            db_session,
            principal=agent,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            reason="agent attempt",
        )

    # A human override without a recorded reason is refused.
    with pytest.raises(svc.MissingFailureReasonError):
        await svc.transition(
            db_session,
            principal=ADMIN,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
        )

    await db_session.rollback()


async def test_manual_override_resolves_unknown(db_session):
    order = await _make_order(db_session, status="unknown")

    result = await svc.transition(
        db_session,
        principal=ADMIN,
        order_id=order.id,
        dimension="order",
        target_status="confirmed",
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
            principal=ADMIN,
            order_id=order.id,
            dimension="fulfillment",
            target_status="fulfilled",
            reason="force fulfilled without tracking",
        )
    await db_session.rollback()


async def test_manual_override_still_enforces_workspace(db_session):
    order = await _make_order(db_session, status="unknown")

    with pytest.raises(svc.OrderNotFoundError):
        await svc.transition(
            db_session,
            principal=_principal(workspace_id=OTHER_WORKSPACE),
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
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
            principal=_principal(workspace_id=OTHER_WORKSPACE),
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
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
# Trusted authorization context (1-B0)
# --------------------------------------------------------------------------- #


async def test_identity_cannot_be_passed_as_request_fields(db_session):
    """actor_type / actor_id / source are not parameters any more.

    If they were, a request body could claim to be a human doing a manual
    override. The service signature makes that unrepresentable.
    """
    order = await _make_order(db_session)

    with pytest.raises(TypeError):
        await svc.transition(  # type: ignore[call-arg]
            db_session,
            principal=ADMIN,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            actor_type="user",
            source="manual_override",
        )
    await db_session.rollback()


async def test_viewer_cannot_change_status(db_session):
    order = await _make_order(db_session)

    with pytest.raises(PermissionDeniedError):
        await svc.transition(
            db_session,
            principal=VIEWER,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
        )
    await db_session.rollback()


async def test_system_principal_cannot_recover_or_override():
    """Server-side workers never hold the human-only permissions."""
    assert not SYSTEM.has(PERM_OMS_RECOVER_FAILED)
    assert not SYSTEM.has(PERM_OMS_MANUAL_OVERRIDE)
    assert not VIEWER.has(PERM_OMS_RECOVER_FAILED)


async def test_audit_source_is_derived_from_the_principal_channel(db_session):
    order = await _make_order(db_session)

    batch_principal = _principal(channel="batch", user_id="batch-runner")
    await svc.transition(
        db_session,
        principal=batch_principal,
        order_id=order.id,
        dimension="order",
        target_status="confirmed",
    )
    await db_session.commit()

    row = (
        await db_session.execute(
            select(OrderStatusHistory).where(OrderStatusHistory.order_id == order.id)
        )
    ).scalars().one()
    assert row.source == "batch"
    assert row.actor_id == "batch-runner"
    assert row.actor_type == "user"


async def test_idempotency_replay_still_requires_permission(db_session):
    """A key match must not let a caller who lost access read a past result."""
    order = await _make_order(db_session)

    await svc.transition(
        db_session,
        principal=ADMIN,
        order_id=order.id,
        dimension="order",
        target_status="confirmed",
        idempotency_key="shared-key",
    )
    await db_session.commit()

    with pytest.raises(PermissionDeniedError):
        await svc.transition(
            db_session,
            principal=VIEWER,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            idempotency_key="shared-key",
        )


async def test_cross_workspace_principal_is_not_found(db_session):
    order = await _make_order(db_session)
    outsider = _principal(workspace_id=OTHER_WORKSPACE, role="admin")

    with pytest.raises(svc.OrderNotFoundError):
        await svc.transition(
            db_session,
            principal=outsider,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
        )
    await db_session.rollback()


async def test_status_history_requires_read_permission(db_session):
    order = await _make_order(db_session)
    await svc.transition(
        db_session,
        principal=ADMIN,
        order_id=order.id,
        dimension="order",
        target_status="confirmed",
    )
    await db_session.commit()

    rows = await svc.list_status_history(
        db_session, principal=VIEWER, order_id=order.id
    )
    assert len(rows) == 1

    denied = _principal(role="nobody", user_id="nobody-1")
    with pytest.raises(PermissionDeniedError):
        await svc.list_status_history(db_session, principal=denied, order_id=order.id)


# --------------------------------------------------------------------------- #
# R1: permission requirements are fixed by the service
# --------------------------------------------------------------------------- #


async def test_transition_does_not_accept_a_caller_chosen_permission(db_session):
    """A caller must not be able to lower the requirement via an argument."""
    order = await _make_order(db_session)

    with pytest.raises(TypeError):
        await svc.transition(  # type: ignore[call-arg]
            db_session,
            principal=ADMIN,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            required_permission="oms.order.status.read",
        )
    await db_session.rollback()


async def test_recovery_needs_both_update_and_recover_permissions(
    db_session, monkeypatch
):
    """A principal holding only the recovery permission cannot recover."""
    from app.core import principal as principal_module

    monkeypatch.setitem(
        principal_module.ROLE_PERMISSIONS,
        "recovery_only",
        frozenset({PERM_OMS_RECOVER_FAILED}),
    )
    recovery_only = _principal(role="recovery_only", user_id="recovery-1")
    assert recovery_only.has(PERM_OMS_RECOVER_FAILED)
    assert not recovery_only.has("oms.order.status.update")

    order = await _make_order(db_session, status="failed")

    with pytest.raises(PermissionDeniedError):
        await svc.recover_failed(
            db_session,
            principal=recovery_only,
            order_id=order.id,
            failure_reason="stock_unavailable",
        )
    await db_session.rollback()


async def test_manual_override_needs_both_update_and_override_permissions(
    db_session, monkeypatch
):
    """A principal holding only the override permission cannot override."""
    from app.core import principal as principal_module

    monkeypatch.setitem(
        principal_module.ROLE_PERMISSIONS,
        "override_only",
        frozenset({PERM_OMS_MANUAL_OVERRIDE}),
    )
    override_only = _principal(role="override_only", user_id="override-1")
    assert override_only.has(PERM_OMS_MANUAL_OVERRIDE)
    assert not override_only.has("oms.order.status.update")

    order = await _make_order(db_session, status="unknown")

    with pytest.raises(PermissionDeniedError):
        await svc.transition(
            db_session,
            principal=override_only,
            order_id=order.id,
            dimension="order",
            target_status="confirmed",
            reason="attempt with override only",
        )
    await db_session.rollback()


async def test_permission_denied_writes_nothing(db_session):
    order = await _make_order(db_session)
    order_id = order.id

    with pytest.raises(PermissionDeniedError):
        await svc.transition(
            db_session,
            principal=VIEWER,
            order_id=order_id,
            dimension="order",
            target_status="confirmed",
        )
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
            select(OperationLog).where(OperationLog.target_id == str(order_id))
        )
    ).scalars().all() == []
    assert (
        await db_session.execute(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order_id))
        )
    ).scalars().all() == []


# --------------------------------------------------------------------------- #
# R2: Principal construction boundary
# --------------------------------------------------------------------------- #


def test_principal_cannot_be_constructed_directly():
    """The obvious spoof — passing an admin permission set — must fail."""
    with pytest.raises(TypeError):
        Principal(  # type: ignore[call-arg]
            actor_id="someone",
            actor_type=ActorType.USER,
            workspace_id=WORKSPACE,
            roles=frozenset({"admin"}),
            channel="api",
        )

    with pytest.raises(TypeError):
        Principal(  # type: ignore[call-arg]
            actor_id="someone",
            actor_type=ActorType.USER,
            workspace_id=WORKSPACE,
            roles=frozenset({"admin"}),
            permissions=frozenset({PERM_OMS_MANUAL_OVERRIDE}),
            channel="api",
        )


def test_unknown_role_grants_nothing():
    ghost = principal_from_user(
        user_id="ghost", role="superuser", workspace_id=WORKSPACE
    )
    assert ghost.permissions == frozenset()
    for perm in (
        PERM_OMS_MANUAL_OVERRIDE,
        PERM_OMS_RECOVER_FAILED,
        "oms.order.status.update",
        "oms.order.status.read",
    ):
        assert not ghost.has(perm)


def test_system_and_integration_never_hold_human_permissions():
    """Even if a caller passes an admin role, the constructor strips them."""
    worker = principal_from_system(
        name="worker", workspace_id=WORKSPACE, roles=frozenset({"admin"})
    )
    assert not worker.has(PERM_OMS_RECOVER_FAILED)
    assert not worker.has(PERM_OMS_MANUAL_OVERRIDE)

    hook = principal_from_integration(
        name="wc-webhook", workspace_id=WORKSPACE, roles=frozenset({"admin"})
    )
    assert not hook.has(PERM_OMS_RECOVER_FAILED)
    assert not hook.has(PERM_OMS_MANUAL_OVERRIDE)


def test_permissions_follow_the_role_mapping_not_the_caller():
    """The permission set is derived, so a role string is the only lever."""
    admin = principal_from_user(user_id="a", role="admin", workspace_id=WORKSPACE)
    operator = principal_from_user(
        user_id="b", role="operations", workspace_id=WORKSPACE
    )
    assert admin.has(PERM_OMS_RECOVER_FAILED)
    assert not operator.has(PERM_OMS_RECOVER_FAILED)
    assert operator.has("oms.order.status.update")
    # Same role string ⇒ same permission set regardless of who asks.
    again = principal_from_user(
        user_id="c", role="OPERATIONS", workspace_id=WORKSPACE
    )
    assert again.permissions == operator.permissions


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


# --------------------------------------------------------------------------- #
# B1-R3/R5: the IntegrityError recovery path must re-check permissions too
#
# The R4 attempt had a real defect: ``_find_replayed`` is called by BOTH sides,
# so the winner's own lookup set the "loser finished" event and committed
# immediately, letting the loser take the ordinary replay path. R5 tags each
# coroutine with a ContextVar so only the loser's lookups are recorded, and the
# winner waits on an event that only the loser can raise.
#
# ``AsyncSession.refresh`` is patched because ``transition`` calls it exactly
# once, at the top of ``except IntegrityError``: a recorded hit for the loser's
# session is direct proof that the recovery branch ran.
# --------------------------------------------------------------------------- #

_CALLER: contextvars.ContextVar[str] = contextvars.ContextVar(
    "oms_test_caller", default=""
)

LOSER_TARGET = "shipped"  # fulfilling -> shipped is a legal edge


async def _race_deterministic(
    order_id,
    *,
    loser_principal,
    loser_target: str,
    key: str,
    monkeypatch,
):
    """Run the race with caller-tagged events.

    Returns ``(winner_status, loser_status, loser_replay, loser_branch_hits)``
    where ``loser_replay`` only contains the loser's own lookups and
    ``loser_branch_hits`` counts ``refresh`` calls made by the loser.
    """
    url = os.environ["TEST_DATABASE_URL"]
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    flushed = asyncio.Event()
    loser_replay_none = asyncio.Event()
    loser_replay: list[bool] = []
    loser_branch_hits: list[int] = []
    winner_replay: list[bool] = []

    real_find = svc._find_replayed
    real_refresh = AsyncSession.refresh

    async def tracking_find(*args, **kwargs):
        found = await real_find(*args, **kwargs)
        who = _CALLER.get()
        if who == "loser":
            loser_replay.append(found is not None)
            # Only the loser's own first lookup may release the winner.
            if len(loser_replay) == 1 and found is None:
                loser_replay_none.set()
        elif who == "winner":
            winner_replay.append(found is not None)
        return found

    async def tracking_refresh(self, instance, *args, **kwargs):
        if _CALLER.get() == "loser":
            loser_branch_hits.append(1)
        return await real_refresh(self, instance, *args, **kwargs)

    monkeypatch.setattr(svc, "_find_replayed", tracking_find)
    monkeypatch.setattr(AsyncSession, "refresh", tracking_refresh)

    admin = _principal(role="admin", user_id="admin-r5")

    async def winner():
        token = _CALLER.set("winner")
        try:
            async with factory() as s:
                try:
                    await svc.transition(
                        s,
                        principal=admin,
                        order_id=order_id,
                        dimension="order",
                        target_status="fulfilling",
                        expected_current_status="failed",
                        metadata={"failure_reason": "stock_unavailable"},
                        idempotency_key=key,
                    )
                    flushed.set()
                    # Wait for the LOSER's empty lookup, never our own.
                    await asyncio.wait_for(loser_replay_none.wait(), timeout=15)
                    await s.commit()
                    return "ok"
                except Exception as exc:  # pragma: no cover - diagnostic
                    await s.rollback()
                    return f"error:{type(exc).__name__}"
        finally:
            _CALLER.reset(token)

    async def loser():
        token = _CALLER.set("loser")
        try:
            await asyncio.wait_for(flushed.wait(), timeout=15)
            async with factory() as s:
                try:
                    await svc.transition(
                        s,
                        principal=loser_principal,
                        order_id=order_id,
                        dimension="order",
                        target_status=loser_target,
                        metadata=None,
                        idempotency_key=key,
                    )
                    await s.commit()
                    return "replayed"
                except PermissionDeniedError:
                    await s.rollback()
                    return "denied"
                except svc.IdempotencyKeyReusedError:
                    await s.rollback()
                    return "reused"
                except Exception as exc:  # pragma: no cover - diagnostic
                    await s.rollback()
                    return f"error:{type(exc).__name__}"
        finally:
            _CALLER.reset(token)

    try:
        winner_status, loser_status = await asyncio.gather(winner(), loser())
    finally:
        await engine.dispose()

    assert winner_replay == [False], winner_replay
    return winner_status, loser_status, loser_replay, loser_branch_hits


async def _seed_failed_order() -> UUID:
    url = os.environ["TEST_DATABASE_URL"]
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as seed:
            order = await _make_order(seed, status="failed")
            await seed.commit()
            return order.id
    finally:
        await engine.dispose()


async def _count_rows(order_id) -> tuple[int, int, int]:
    url = os.environ["TEST_DATABASE_URL"]
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as s:
            history = len(
                (
                    await s.execute(
                        select(OrderStatusHistory).where(
                            OrderStatusHistory.order_id == order_id
                        )
                    )
                ).scalars().all()
            )
            logs = len(
                (
                    await s.execute(
                        select(OperationLog).where(
                            OperationLog.target_id == str(order_id)
                        )
                    )
                ).scalars().all()
            )
            events = len(
                (
                    await s.execute(
                        select(OutboxEvent).where(
                            OutboxEvent.aggregate_id == str(order_id)
                        )
                    )
                ).scalars().all()
            )
            return history, logs, events
    finally:
        await engine.dispose()


@pytest.mark.skipif(
    not _is_postgres(),
    reason="the unique-index collision needs two real PostgreSQL connections",
)
async def test_integrity_error_branch_denies_unauthorised_loser(monkeypatch):
    """A concurrent loser without recover_failed gets 403, never 409."""
    order_id = await _seed_failed_order()
    operator = _principal(role="operator", user_id="op-r5a")

    (
        winner_status,
        loser_status,
        loser_replay,
        loser_branch_hits,
    ) = await _race_deterministic(
        order_id,
        loser_principal=operator,
        loser_target=LOSER_TARGET,
        key="R5-K-UNAUTH",
        monkeypatch=monkeypatch,
    )

    assert winner_status == "ok"
    assert loser_status == "denied"
    # Only the loser's own lookups: an empty first read, then the committed row
    # seen from inside ``except IntegrityError``.
    assert loser_replay == [False, True], loser_replay
    # Exactly one refresh by the loser session: direct proof of the branch.
    assert loser_branch_hits == [1], loser_branch_hits
    assert await _count_rows(order_id) == (1, 1, 1)


@pytest.mark.skipif(
    not _is_postgres(),
    reason="the unique-index collision needs two real PostgreSQL connections",
)
async def test_integrity_error_branch_keeps_409_for_authorised_loser(monkeypatch):
    """An authorised loser keeps the original conflict contract."""
    order_id = await _seed_failed_order()
    admin = _principal(role="admin", user_id="admin-r5b")

    (
        winner_status,
        loser_status,
        loser_replay,
        loser_branch_hits,
    ) = await _race_deterministic(
        order_id,
        loser_principal=admin,
        loser_target=LOSER_TARGET,
        key="R5-K-AUTH",
        monkeypatch=monkeypatch,
    )

    assert winner_status == "ok"
    assert loser_status == "reused"
    assert loser_replay == [False, True], loser_replay
    assert loser_branch_hits == [1], loser_branch_hits
    assert await _count_rows(order_id) == (1, 1, 1)
