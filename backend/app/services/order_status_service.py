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

from app.core.principal import (
    PERM_OMS_MANUAL_OVERRIDE,
    PERM_OMS_RECOVER_FAILED,
    PERM_OMS_STATUS_READ,
    PERM_OMS_STATUS_UPDATE,
    SOURCE_MANUAL_OVERRIDE,
    Principal,
)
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
    # ``fulfilling`` is reachable only through the controlled recovery path:
    # ``_assert_business_rules`` demands a recoverable failure reason and a
    # verified operator before this edge is allowed.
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

# Failure causes that a human may legitimately retry. Anything outside this set
# is treated as unrecoverable and must be closed as ``cancelled`` instead, so a
# typo in a free-form reason cannot reopen an order that failed for a permanent
# cause.
RECOVERABLE_FAILURE_REASONS: Final[frozenset[str]] = frozenset(
    {
        "stock_unavailable",  # supplier restocked
        "address_invalid",  # customer corrected the address
        "carrier_error",  # carrier retry
        "payment_hold_released",  # hold lifted
        "manual_retry_approved",  # operator accepted the risk explicitly
    }
)

class OrderStatusError(Exception):
    """Base class for order status transition failures."""

    code = "ORDER_STATUS_ERROR"
    http_status = 500  # unmapped subclass


class InvalidTransitionError(OrderStatusError):
    code = "INVALID_TRANSITION"
    http_status = 409  # illegal state-machine edge

    def __init__(self, *, dimension: str, from_status: str | None, to_status: str) -> None:
        super().__init__(
            f"{dimension}: {from_status} -> {to_status} is not allowed"
        )
        self.dimension = dimension
        self.from_status = from_status
        self.to_status = to_status


class UnknownStatusError(OrderStatusError):
    code = "UNKNOWN_STATUS"
    http_status = 422  # unknown dimension / actor / source / status


class StaleOrderStateError(OrderStatusError):
    code = "STALE_ORDER_STATE"
    http_status = 409  # expected_current_status mismatch

    def __init__(self, *, current_status: str | None, expected_status: str) -> None:
        super().__init__(
            f"expected current status {expected_status!r}, "
            f"but the order is {current_status!r}"
        )
        self.current_status = current_status
        self.expected_status = expected_status


class IdempotencyKeyReusedError(OrderStatusError):
    code = "IDEMPOTENCY_KEY_REUSED"
    http_status = 409  # same key, different request


class ManualInterventionRequiredError(OrderStatusError):
    code = "MANUAL_INTERVENTION_REQUIRED"
    http_status = 409  # unknown status needs a human


class TrackingRequiredForB2BError(OrderStatusError):
    code = "TRACKING_REQUIRED_FOR_B2B"
    http_status = 422  # B2B fulfilment needs tracking


class OrderNotFoundError(OrderStatusError):
    code = "ORDER_NOT_FOUND"
    http_status = 404  # absent, or in another workspace


class UnrecoverableFailureError(OrderStatusError):
    code = "UNRECOVERABLE_FAILURE"
    http_status = 422  # failure reason is not recoverable

    def __init__(self, *, reason: str | None, recoverable: list[str]) -> None:
        super().__init__(
            f"failure reason {reason!r} is not recoverable; "
            f"recoverable causes are {sorted(recoverable)}"
        )
        self.reason = reason


class MissingFailureReasonError(OrderStatusError):
    code = "MISSING_FAILURE_REASON"
    http_status = 422  # a reason is required


class ManualOverrideForbiddenError(OrderStatusError):
    code = "MANUAL_OVERRIDE_FORBIDDEN"
    http_status = 403  # not a human actor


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
    *,
    dimension: str,
    target_status: str,
    reason: str | None,
    expected: str | None,
    metadata: dict[str, Any] | None,
    actor_type: str,
    source: str,
) -> str:
    """Stable hash of every field that can change what the request does.

    ``metadata`` is included because it can carry ``tracking_number``, which
    decides whether a B2B fulfilment is accepted; omitting it would let the same
    key replay with a different business outcome. Only the keys that affect
    execution are hashed, sorted so dict ordering cannot change the digest.
    """
    relevant_metadata = {
        key: (metadata or {}).get(key)
        for key in ("tracking_number", "failure_reason", "expected_fulfillment")
        if (metadata or {}).get(key) is not None
    }
    blob = json.dumps(
        {
            "dimension": dimension,
            "target_status": target_status,
            "reason": reason or "",
            "expected_current_status": expected or "",
            "actor_type": actor_type,
            "source": source,
            "metadata": relevant_metadata,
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


def _assert_transition(
    dimension: str,
    from_status: str | None,
    to_status: str,
    *,
    source: str = "admin",
) -> None:
    """Reject illegal moves for one dimension.

    ``unknown`` never moves on its own. The single exception is a manual
    override, which ``transition`` has already gated on a dedicated permission,
    a human actor and a recorded reason before setting ``source``. That path
    still goes through the row lock, the audit trail and every business rule, so
    it cannot be used to smuggle an order past payment, fulfilment or B2B
    tracking constraints.
    """
    if from_status == "unknown":
        if source == SOURCE_MANUAL_OVERRIDE:
            # A human may point an unknown order at any canonical state; the
            # business rules below still apply.
            return
        raise ManualInterventionRequiredError(
            f"{dimension} status is 'unknown'; resolve it manually "
            f"(source={SOURCE_MANUAL_OVERRIDE}) before any further transition"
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
    from_status: str | None,
    to_status: str,
    metadata: dict[str, Any] | None,
) -> None:
    """Business-model and recovery preconditions.

    * B2B must not reach ``fulfilled`` without a real tracking number; the
      transition is rejected with a clear error rather than silently degraded to
      ``unknown``.
    * ``failed -> fulfilling`` is a *controlled recovery*, not an ordinary
      transition: it requires a recorded failure reason from the recoverable set
      and an operator whose permission was verified by the caller's auth
      context. Without both, a failed order can only be abandoned.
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

    if dimension == "order" and from_status == "failed" and to_status == "fulfilling":
        failure_reason = ((metadata or {}).get("failure_reason") or "").strip()
        if not failure_reason:
            raise MissingFailureReasonError(
                "recovering a failed order requires failure_reason"
            )
        if failure_reason not in RECOVERABLE_FAILURE_REASONS:
            raise UnrecoverableFailureError(
                reason=failure_reason, recoverable=sorted(RECOVERABLE_FAILURE_REASONS)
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


def _require_permissions_for_recorded_transition(
    principal: Principal, record: OrderStatusHistory
) -> None:
    """Re-check the permissions of the transition that produced ``record``.

    A replay must not become a privilege-escalation channel. The original
    transition's identity is read from the **persisted** row — ``from_status``,
    ``to_status`` and ``dimension`` — never from anything the current caller
    supplies, so shaping the request cannot lower the requirement.

    * ``order`` + ``failed -> fulfilling`` needs ``update + recover_failed``;
    * a transition starting from ``unknown`` needs ``update + manual_override``
      and a human actor;
    * anything else is an ordinary transition and needs only ``update``, which
      the caller already passed before this point.
    """
    if (
        record.dimension == "order"
        and record.from_status == "failed"
        and record.to_status == "fulfilling"
    ):
        principal.require_all(PERM_OMS_STATUS_UPDATE, PERM_OMS_RECOVER_FAILED)
        return

    if record.from_status == "unknown":
        principal.require_all(PERM_OMS_STATUS_UPDATE, PERM_OMS_MANUAL_OVERRIDE)
        if not principal.is_human():
            raise ManualOverrideForbiddenError(
                "replaying a manual override requires a human actor"
            )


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
    principal: Principal,
    order_id: UUID,
    dimension: str,
    target_status: str,
    expected_current_status: str | None = None,
    reason: str | None = None,
    idempotency_key: str | None = None,
    request_id: str | None = None,
    trace_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    batch_id: str | None = None,
) -> TransitionResult:
    """Apply one status transition inside the caller's transaction.

    Identity, workspace and audit fields all come from ``principal``, which the
    authentication layer built from the verified session. Nothing about *who*
    called this is accepted from the request, so ``actor_type``, ``actor_id``
    and ``source`` cannot be spoofed by a payload.

    Permission requirements are fixed by this function and cannot be lowered by
    a caller: an ordinary transition always needs
    :data:`PERM_OMS_STATUS_UPDATE`, and the two special edges additionally need
    their own permission (recovery, manual override).

    Permission is checked *before* an idempotency replay: a replayed key must not
    let a caller who has since lost access read a historical result.

    Transaction ownership: this coroutine never commits and never rolls back on
    the success path. It flushes so that constraints (the idempotency unique
    index, the audit foreign key) are evaluated now, but the commit boundary
    belongs to the caller. On any exception the caller must roll back, which
    also discards the order update, the audit row, the operation log row and the
    outbox event written here.
    """
    workspace_id = principal.workspace_id
    actor_type = principal.actor_type.value
    actor_id = principal.actor_id
    source = principal.audit_source

    principal.require(PERM_OMS_STATUS_UPDATE)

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
        metadata=metadata,
        actor_type=actor_type,
        source=source,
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
            # Permission comes first: an unauthorised caller must not be able to
            # tell a used key from an unused one by sending a different payload
            # and observing 409 versus 403. Only a caller that already holds the
            # original transition's permissions may learn that the key exists.
            _require_permissions_for_recorded_transition(principal, existing)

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

    # Resolving an ``unknown`` status is a manual override. Callers without the
    # dedicated permission are told the state needs human attention; a holder
    # that is not human, or that supplies no reason, is refused explicitly. The
    # audit source is set here, from the server-side decision, never from the
    # request.
    if from_status == "unknown":
        # Missing authority is a permission failure (403), not a business
        # conflict; only an unverified or unauthorised caller hits this branch.
        principal.require(PERM_OMS_MANUAL_OVERRIDE)
        if not principal.is_human():
            raise ManualOverrideForbiddenError(
                "manual_override is reserved for a human actor; "
                f"{actor_type!r} cannot resolve an unknown status"
            )
        if not (reason or "").strip():
            raise MissingFailureReasonError(
                "manual_override requires a recorded reason"
            )
        source = SOURCE_MANUAL_OVERRIDE

    # Reopening a failed order is a recovery, not an ordinary transition: it
    # needs its own permission so that "can update status" never implies
    # "can reopen a failed order".
    if dimension == "order" and from_status == "failed" and target_status == "fulfilling":
        principal.require(PERM_OMS_RECOVER_FAILED)

    _assert_transition(
        dimension,
        from_status,
        target_status,
        source=source,
    )
    _assert_business_rules(order, dimension, from_status, target_status, metadata)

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

    # All writes happen inside a SAVEPOINT so that an idempotency collision can
    # be unwound without destroying the caller's transaction. A plain
    # ``session.rollback()`` here would discard whatever the caller had already
    # done, which is unacceptable once batch operations reuse one session.
    try:
        async with session.begin_nested():
            setattr(order, field, target_status)
            session.add(history)

            # Operation log is constructed directly instead of going through
            # ``operation_log_service.add_log``, which commits on its own and
            # would break the single-transaction guarantee.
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
    except IntegrityError as exc:
        # The savepoint is already rolled back; the caller's transaction is
        # still open. Drop the pending attribute change so the caller cannot
        # accidentally commit a status the database rejected.
        await session.refresh(order)
        if idempotency_key and "uq_osh_idempotency" in str(exc.orig):
            # Two concurrent requests with the same key: the unique index let
            # exactly one through. Only replay when the winner ran the *same*
            # request; a different body under the same key is a client error.
            existing = await _find_replayed(
                session,
                workspace_id=workspace_id,
                order_id=order_id,
                dimension=dimension,
                idempotency_key=idempotency_key,
            )
            if existing is not None:
                # Same ordering as the ordinary replay path: the winner's
                # permissions are re-checked from the persisted row before its
                # hash is compared. A concurrent loser that lacks the original
                # transition's permissions therefore learns nothing: it cannot
                # probe the key with a different body (409) and cannot obtain a
                # replay (200).
                _require_permissions_for_recorded_transition(principal, existing)

                stored = (existing.audit_metadata or {}).get("payload_hash")
                if stored and stored != fingerprint:
                    raise IdempotencyKeyReusedError(
                        f"idempotency key {idempotency_key!r} was already used "
                        "for a different request"
                    ) from exc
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


async def recover_failed(
    session: AsyncSession,
    *,
    principal: Principal,
    order_id: UUID,
    failure_reason: str,
    request_id: str | None = None,
    trace_id: str | None = None,
    idempotency_key: str | None = None,
    reason: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> TransitionResult:
    """Move a failed order back to ``fulfilling`` under explicit constraints.

    This is the only sanctioned way to reopen a failed order. Authority comes
    from ``principal``: it must hold **both**
    :data:`PERM_OMS_STATUS_UPDATE` (it is a status change) and
    :data:`PERM_OMS_RECOVER_FAILED` (it is a recovery). The role table grants the
    latter to ``admin`` only. There is no boolean or parameter the caller can set
    to claim either permission.

    A machine-readable ``failure_reason`` from :data:`RECOVERABLE_FAILURE_REASONS`
    is required. The underlying ``transition`` call still takes the
    workspace-scoped row lock, re-runs the business rules, and writes the audit
    row, operation log and outbox event in the same transaction.
    """
    principal.require_all(PERM_OMS_STATUS_UPDATE, PERM_OMS_RECOVER_FAILED)

    if not (failure_reason or "").strip():
        raise MissingFailureReasonError(
            "recovering a failed order requires a failure reason"
        )
    if failure_reason not in RECOVERABLE_FAILURE_REASONS:
        raise UnrecoverableFailureError(
            reason=failure_reason, recoverable=sorted(RECOVERABLE_FAILURE_REASONS)
        )

    merged = dict(metadata or {})
    merged["failure_reason"] = failure_reason

    return await transition(
        session,
        principal=principal,
        order_id=order_id,
        dimension="order",
        target_status="fulfilling",
        expected_current_status="failed",
        reason=reason or f"recovered from {failure_reason}",
        idempotency_key=idempotency_key,
        request_id=request_id,
        trace_id=trace_id,
        metadata=merged,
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
    principal: Principal,
    order_id: UUID,
    dimension: str | None = None,
    limit: int = 50,
) -> list[OrderStatusHistory]:
    """Newest-first audit rows for one order, tenant-scoped and permissioned."""
    principal.require(PERM_OMS_STATUS_READ)
    stmt = (
        select(OrderStatusHistory)
        .where(
            OrderStatusHistory.workspace_id == principal.workspace_id,
            OrderStatusHistory.order_id == order_id,
        )
        .order_by(OrderStatusHistory.created_at.desc())
        .limit(limit)
    )
    if dimension:
        stmt = stmt.where(OrderStatusHistory.dimension == dimension)
    result = await session.execute(stmt)
    return list(result.scalars().all())
