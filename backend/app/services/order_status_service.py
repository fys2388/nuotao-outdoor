"""OMS order status transitions (Phase 1-A).

Owns the only legal way to change ``orders.status`` / ``orders.payment_status`` /
``orders.fulfillment_status``. A transition is accepted only when

* the order is locked with ``SELECT ... FOR UPDATE`` inside the caller's
  transaction (workspace-scoped),
* ``expected_current_status`` still matches what the caller saw,
* the move is legal for that dimension,
* the business rules for the order's business model allow it, and
* the idempotency key has not already been used for a different request.

A committed transition always writes, in the same transaction:

1. the ``orders`` column update,
2. exactly one ``order_status_history`` row,
3. exactly one ``operation_logs`` row,
4. exactly one ``order.status_changed`` outbox event.

Any failure rolls the whole thing back; the caller owns the commit boundary.

The three dimensions are independent by design. In particular ``refunded`` is a
*payment* state: cancelling an order never sets it, and a partial refund never
marks the order fully refunded. Refunds themselves are owned by
``services/refund_service.py`` and its ``RefundCase`` model, which this module
reuses rather than reimplements.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import (
    ORDER_STATUS_ACTOR_TYPES,
    ORDER_STATUS_DIMENSIONS,
    ORDER_STATUS_SOURCES,
    OrderStatusHistory,
)
from app.services.oms_status_mapping import (
    CANONICAL_FULFILLMENT_STATUSES,
    CANONICAL_ORDER_STATUSES,
    CANONICAL_PAYMENT_STATUSES,
)
from app.services.outbox_service import enqueue_event

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

EVENT_ORDER_STATUS_CHANGED: Final = "order.status_changed"

# Fields that hold one status dimension each.
_DIMENSION_FIELDS: Final[dict[str, str]] = {
    "order": "status",
    "payment": "payment_status",
    "fulfillment": "fulfillment_status",
}

# Legal transitions per dimension. A dimension absent from a state has no legal
# successor, which makes terminal states explicit rather than implicit.
ORDER_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "created": frozenset({"confirmed", "cancelled", "failed"}),
    "confirmed": frozenset({"fulfilling", "cancelled"}),
    "fulfilling": frozenset({"shipped", "failed"}),
    "shipped": frozenset({"delivered"}),
    "delivered": frozenset(),
    # Recoverable: a failed fulfilment can be retried, but only through
    # ``recover_failed`` which re-checks the fulfilment preconditions.
    "failed": frozenset({"fulfilling", "cancelled"}),
    "cancelled": frozenset(),
    # ``refunded`` is a payment state and must never appear here.
    "unknown": frozenset(),
}

PAYMENT_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "unpaid": frozenset({"partially_paid", "paid", "overdue", "failed"}),
    "partially_paid": frozenset({"paid", "overdue"}),
    "overdue": frozenset({"paid", "partially_paid", "written_off"}),
    "paid": frozenset({"refunded"}),
    "written_off": frozenset(),
    "refunded": frozenset(),
    "failed": frozenset({"unpaid", "paid"}),
    "unknown": frozenset(),
}

FULFILLMENT_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "unfulfilled": frozenset({"partial", "fulfilled"}),
    "partial": frozenset({"fulfilled"}),
    "fulfilled": frozenset(),
    "unknown": frozenset(),
}

_TRANSITIONS: Final[dict[str, dict[str, frozenset[str]]]] = {
    "order": ORDER_TRANSITIONS,
    "payment": PAYMENT_TRANSITIONS,
    "fulfillment": FULFILLMENT_TRANSITIONS,
}

_CANONICAL: Final[dict[str, tuple[str, ...]]] = {
    "order": CANONICAL_ORDER_STATUSES,
    "payment": CANONICAL_PAYMENT_STATUSES,
    "fulfillment": CANONICAL_FULFILLMENT_STATUSES,
}


class OrderStatusError(Exception):
    """Base class for order status transition failures."""

    code = "ORDER_STATUS_ERROR"


class InvalidTransitionError(OrderStatusError):
    code = "INVALID_TRANSITION"

    def __init__(self, *, dimension: str, from_status: str | None, to_status: str) -> None:
        super().__init__(
            f"{dimension}: {from_status} -> {to_status} is not allowed"
        )
        self.dimension = dimension
        self.from_status = from_status
        self.to_status = to_status


class UnknownStatusError(OrderStatusError):
    code = "UNKNOWN_STATUS"


class StaleOrderStateError(OrderStatusError):
    code = "STALE_ORDER_STATE"

    def __init__(self, *, current_status: str | None, expected_status: str) -> None:
        super().__init__(
            f"expected current status {expected_status!r}, "
            f"but the order is {current_status!r}"
        )
        self.current_status = current_status
        self.expected_status = expected_status


class IdempotencyKeyReusedError(OrderStatusError):
    code = "IDEMPOTENCY_KEY_REUSED"


class ManualInterventionRequiredError(OrderStatusError):
    code = "MANUAL_INTERVENTION_REQUIRED"


class TrackingRequiredForB2BError(OrderStatusError):
    code = "TRACKING_REQUIRED_FOR_B2B"


class OrderNotFoundError(OrderStatusError):
    code = "ORDER_NOT_FOUND"


@dataclass(frozen=True, slots=True)
class TransitionResult:
    """Outcome of one accepted transition."""

    order_id: UUID
    dimension: str
    from_status: str | None
    to_status: str
    history_id: UUID
    trace_id: str | None
    replayed: bool = False


def _payload_fingerprint(
    *, dimension: str, target_status: str, reason: str | None, expected: str | None
) -> str:
    """Stable hash of the request fields that must not vary under one key."""
    blob = json.dumps(
        {
            "dimension": dimension,
            "target_status": target_status,
            "reason": reason or "",
            "expected_current_status": expected or "",
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _validate_enums(
    *, dimension: str, actor_type: str, source: str, target_status: str
) -> None:
    if dimension not in ORDER_STATUS_DIMENSIONS:
        raise UnknownStatusError(f"unknown dimension {dimension!r}")
    if actor_type not in ORDER_STATUS_ACTOR_TYPES:
        raise UnknownStatusError(f"unknown actor_type {actor_type!r}")
    if source not in ORDER_STATUS_SOURCES:
        raise UnknownStatusError(f"unknown source {source!r}")
    if target_status not in _CANONICAL[dimension]:
        raise UnknownStatusError(
            f"{target_status!r} is not a canonical {dimension} status"
        )


def _assert_transition(dimension: str, from_status: str | None, to_status: str) -> None:
    # ``unknown`` never moves on its own: a human must decide, which is why the
    # only supported path is ``source='manual_override'`` handled by the caller.
    if from_status == "unknown":
        raise ManualInterventionRequiredError(
            f"{dimension} status is 'unknown'; resolve it manually before "
            "any further transition"
        )
    allowed = _TRANSITIONS[dimension].get(from_status or "", frozenset())
    if to_status not in allowed:
        raise InvalidTransitionError(
            dimension=dimension, from_status=from_status, to_status=to_status
        )


def _tracking_number(order: Order, metadata: dict[str, Any] | None) -> str | None:
    """Locate the tracking number recorded for this order.

    ``fulfillment_service.add_tracking`` stores it under
    ``profit_snapshot['tracking']['tracking_number']``; a caller may also supply
    one in the transition metadata when the shipment is recorded in the same
    request.
    """
    if metadata:
        candidate = metadata.get("tracking_number")
        if candidate:
            return str(candidate).strip() or None
    snapshot = order.profit_snapshot or {}
    tracking = snapshot.get("tracking") if isinstance(snapshot, dict) else None
    if isinstance(tracking, dict):
        value = tracking.get("tracking_number")
        if value:
            return str(value).strip() or None
    return None


def _assert_business_rules(
    order: Order,
    dimension: str,
    to_status: str,
    metadata: dict[str, Any] | None,
) -> None:
    """Business-model specific preconditions.

    B2B must not reach ``fulfilled`` without a real tracking number; the
    transition is rejected with a clear error rather than silently degraded to
    ``unknown``.
    """
    if (
        dimension == "fulfillment"
        and to_status == "fulfilled"
        and (order.business_model or "").upper() == "B2B"
        and not _tracking_number(order, metadata)
    ):
        raise TrackingRequiredForB2BError(
            "B2B fulfilment requires a tracking number before it can be "
            "marked fulfilled"
        )


async def _load_order_for_update(
    session: AsyncSession, *, workspace_id: UUID, order_id: UUID
) -> Order:
    """Workspace-scoped ``SELECT ... FOR UPDATE`` on the order row.

    The lock is held until the caller commits, so the read-check-write sequence
    cannot interleave with another transition of the same order.
    """
    result = await session.execute(
        select(Order)
        .where(Order.id == order_id, Order.workspace_id == workspace_id)
        .with_for_update()
    )
    order = result.scalar_one_or_none()
    if order is None:
        # Cross-workspace access is indistinguishable from a missing order so
        # that existence never leaks across tenants.
        raise OrderNotFoundError(str(order_id))
    return order


async def _find_replayed(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    order_id: UUID,
    dimension: str,
    idempotency_key: str,
) -> OrderStatusHistory | None:
    result = await session.execute(
        select(OrderStatusHistory).where(
            OrderStatusHistory.workspace_id == workspace_id,
            OrderStatusHistory.order_id == order_id,
            OrderStatusHistory.dimension == dimension,
            OrderStatusHistory.idempotency_key == idempotency_key,
        )
    )
    return result.scalar_one_or_none()


async def transition(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    order_id: UUID,
    dimension: str,
    target_status: str,
    actor_type: str,
    actor_id: str,
    source: str,
    expected_current_status: str | None = None,
    reason: str | None = None,
    idempotency_key: str | None = None,
    request_id: str | None = None,
    trace_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    batch_id: str | None = None,
) -> TransitionResult:
    """Apply one status transition inside the caller's transaction.

    The caller is responsible for committing; on any exception the whole
    transaction (order update, audit row, operation log, outbox event) is rolled
    back together.
    """
    _validate_enums(
        dimension=dimension,
        actor_type=actor_type,
        source=source,
        target_status=target_status,
    )

    fingerprint = _payload_fingerprint(
        dimension=dimension,
        target_status=target_status,
        reason=reason,
        expected=expected_current_status,
    )

    # Replay an already-accepted request before taking the row lock: a retry of
    # a committed request must not wait on, or re-execute, the transition.
    if idempotency_key:
        existing = await _find_replayed(
            session,
            workspace_id=workspace_id,
            order_id=order_id,
            dimension=dimension,
            idempotency_key=idempotency_key,
        )
        if existing is not None:
            stored = (existing.audit_metadata or {}).get("payload_hash")
            if stored and stored != fingerprint:
                raise IdempotencyKeyReusedError(
                    f"idempotency key {idempotency_key!r} was already used for a "
                    "different request"
                )
            return TransitionResult(
                order_id=existing.order_id,
                dimension=existing.dimension,
                from_status=existing.from_status,
                to_status=existing.to_status,
                history_id=existing.id,
                trace_id=existing.trace_id,
                replayed=True,
            )

    order = await _load_order_for_update(
        session, workspace_id=workspace_id, order_id=order_id
    )

    field = _DIMENSION_FIELDS[dimension]
    from_status: str | None = getattr(order, field)

    if expected_current_status is not None and from_status != expected_current_status:
        raise StaleOrderStateError(
            current_status=from_status, expected_status=expected_current_status
        )

    _assert_transition(dimension, from_status, target_status)
    _assert_business_rules(order, dimension, target_status, metadata)

    setattr(order, field, target_status)

    audit_metadata: dict[str, Any] = dict(metadata or {})
    audit_metadata["payload_hash"] = fingerprint
    if batch_id:
        audit_metadata["batch_id"] = batch_id

    history = OrderStatusHistory(
        workspace_id=workspace_id,
        order_id=order_id,
        dimension=dimension,
        from_status=from_status,
        to_status=target_status,
        actor_type=actor_type,
        actor_id=actor_id,
        source=source,
        request_id=request_id,
        idempotency_key=idempotency_key,
        audit_metadata=audit_metadata,
        reason=reason,
        trace_id=trace_id,
    )
    session.add(history)

    # Operation log is constructed directly instead of going through
    # ``operation_log_service.add_log``, which commits on its own and would break
    # the single-transaction guarantee.
    session.add(
        OperationLog(
            operation_type="update",
            module="orders",
            target_id=str(order_id),
            operator=actor_id,
            description=(
                f"order {dimension} status {from_status} -> {target_status}"
                + (f": {reason}" if reason else "")
            ),
            before_data={field: from_status},
            after_data={field: target_status},
            status="success",
        )
    )

    await enqueue_event(
        session,
        workspace_id=workspace_id,
        event_type=EVENT_ORDER_STATUS_CHANGED,
        aggregate_type="order",
        aggregate_id=str(order_id),
        payload={
            "order_id": str(order_id),
            "workspace_id": str(workspace_id),
            "dimension": dimension,
            "from_status": from_status,
            "to_status": target_status,
            "business_model": order.business_model,
            "actor_type": actor_type,
            "actor_id": actor_id,
            "source": source,
            "batch_id": batch_id,
            "request_id": request_id,
            "trace_id": trace_id,
        },
        trace_id=trace_id,
        correlation_id=request_id,
        commit=False,
    )

    try:
        await session.flush()
    except IntegrityError as exc:
        # Two concurrent requests with the same idempotency key: the unique
        # index let exactly one through. Report the winner's result.
        if idempotency_key and "uq_osh_idempotency" in str(exc.orig):
            await session.rollback()
            existing = await _find_replayed(
                session,
                workspace_id=workspace_id,
                order_id=order_id,
                dimension=dimension,
                idempotency_key=idempotency_key,
            )
            if existing is not None:
                return TransitionResult(
                    order_id=existing.order_id,
                    dimension=existing.dimension,
                    from_status=existing.from_status,
                    to_status=existing.to_status,
                    history_id=existing.id,
                    trace_id=existing.trace_id,
                    replayed=True,
                )
        raise

    logger.info(
        "order status transition: order=%s %s %s->%s actor=%s/%s source=%s trace=%s",
        order_id,
        dimension,
        from_status,
        target_status,
        actor_type,
        actor_id,
        source,
        trace_id,
    )

    return TransitionResult(
        order_id=order_id,
        dimension=dimension,
        from_status=from_status,
        to_status=target_status,
        history_id=history.id,
        trace_id=trace_id,
    )


def allowed_transitions(dimension: str, current_status: str | None) -> list[str]:
    """Legal next states for one dimension.

    Advisory only: the API surface uses it to render buttons, and every POST
    re-validates against the live row. It is not an authorization decision.
    """
    if dimension not in _TRANSITIONS:
        raise UnknownStatusError(f"unknown dimension {dimension!r}")
    if current_status == "unknown":
        return []
    return sorted(_TRANSITIONS[dimension].get(current_status or "", frozenset()))


async def list_status_history(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    order_id: UUID,
    dimension: str | None = None,
    limit: int = 50,
) -> list[OrderStatusHistory]:
    """Newest-first audit rows for one order, tenant-scoped."""
    stmt = (
        select(OrderStatusHistory)
        .where(
            OrderStatusHistory.workspace_id == workspace_id,
            OrderStatusHistory.order_id == order_id,
        )
        .order_by(OrderStatusHistory.created_at.desc())
        .limit(limit)
    )
    if dimension:
        stmt = stmt.where(OrderStatusHistory.dimension == dimension)
    result = await session.execute(stmt)
    return list(result.scalars().all())
