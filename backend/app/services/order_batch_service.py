"""Batch order status transitions (Phase 1-B2).

Orchestrates N single-order transitions, one session and one transaction per
item. A business failure rolls back only that item and the loop continues;
infrastructure failures, unknown integrity conflicts and uncertain commits abort
the batch rather than being disguised as ordinary per-item failures.

Idempotency is **per order**, not per batch: the only guarantee is the existing
unique index on ``order_status_history``. ``batch_key`` is a stable seed for
deriving those per-order keys and for a deterministic audit ``batch_id``; it is
deliberately not a batch response cache.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID, uuid4

from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from app.core.principal import (
    PERM_OMS_BATCH_STATUS,
    PermissionDeniedError as PrincipalPermissionDeniedError,
    Principal,
)
from app.services import batch_operation_service, order_status_service
from app.services.order_status_service import OrderStatusError

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

#: Hard cap on one request. Prevents a single call from monopolising the pool.
MAX_BATCH_ITEMS: Final = 100

#: ``batch_key`` must be non-empty, bounded and free of characters that could
#: smuggle control sequences into an audit value.
_BATCH_KEY_RE: Final = re.compile(r"^[A-Za-z0-9_:.\-]{1,128}$")

#: Constraints whose violation the service already translates into a business
#: error. Anything else is an unknown integrity conflict and aborts the batch.
KNOWN_BUSINESS_INTEGRITY_CONSTRAINTS: Final[frozenset[str]] = frozenset(
    {
        "uq_osh_idempotency",
        "fk_osh_order_workspace",
    }
)


class BatchKeyError(ValueError):
    """``batch_key`` failed validation."""

    code = "INVALID_BATCH_KEY"


class BatchConflictError(RuntimeError):
    """The batch id is already used with different content, or is still running."""

    code = "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST"


class BatchItemOutcome(StrEnum):
    """Per-item result kind."""

    SUCCESS = "success"  # committed (including a replayed request)
    FAILED = "failed"  # business failure, rolled back, safe to retry
    UNCERTAIN = "uncertain"  # commit outcome unknown; retry with the same key
    SKIPPED = "skipped"  # duplicate order inside this batch


class BatchAbortReason(StrEnum):
    """Why the batch stopped early."""

    INFRASTRUCTURE_ERROR = "INFRASTRUCTURE_ERROR"
    COMMIT_OUTCOME_UNKNOWN = "COMMIT_OUTCOME_UNKNOWN"
    UNKNOWN_INTEGRITY_ERROR = "UNKNOWN_INTEGRITY_ERROR"
    UNEXPECTED_ERROR = "UNEXPECTED_ERROR"


@dataclass(frozen=True, slots=True)
class BatchItemRequest:
    """One item of a batch request."""

    order_id: UUID
    idempotency_key: str | None = None


@dataclass(frozen=True, slots=True)
class BatchItemResult:
    """Outcome of one item."""

    order_id: UUID
    outcome: BatchItemOutcome
    from_status: str | None = None
    to_status: str | None = None
    history_id: UUID | None = None
    replayed: bool = False
    error_code: str | None = None
    http_status: int | None = None
    detail: str | None = None
    retryable: bool = False


@dataclass(slots=True)
class BatchResult:
    """Aggregate outcome of one batch request."""

    batch_id: str
    batch_key: str | None
    batch_id_stable: bool
    retry_safe: bool
    total: int
    operation_id: UUID | None = None
    processed: int = 0
    succeeded: int = 0
    failed: int = 0
    uncertain: int = 0
    skipped: int = 0
    aborted: bool = False
    abort_reason: BatchAbortReason | None = None
    items: list[BatchItemResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_batch_key(batch_key: str | None) -> None:
    """Reject an unusable ``batch_key`` before any work starts."""
    if batch_key is None:
        return
    if not _BATCH_KEY_RE.match(batch_key):
        raise BatchKeyError(
            "batch_key must be 1-128 characters of [A-Za-z0-9_:.-]"
        )


def derive_batch_id(workspace_id: UUID, batch_key: str) -> str:
    """Deterministic audit batch id.

    The same ``(workspace_id, batch_key)`` always yields the same value, so a
    retry reuses the original audit identity and a replayed item can never be
    attributed to a new batch. Deriving from the workspace also prevents two
    tenants that happen to pick the same key from sharing an identifier.
    """
    blob = f"{workspace_id}:{batch_key}".encode()
    return f"b_{hashlib.sha256(blob).hexdigest()[:24]}"


def derive_item_key(batch_key: str, order_id: UUID) -> str:
    """Stable per-order idempotency key of bounded length.

    ``f"{batch_key}:{order_id}"`` could reach 165 characters (128 + 1 + 36) and
    overflow the ``String(128)`` column, which would surface as an integrity
    error and abort the batch. Hashing keeps the length fixed at 67 while
    remaining deterministic per ``(batch_key, order_id)`` pair.
    """
    blob = f"{batch_key}:{order_id}".encode()
    return f"b2_{hashlib.sha256(blob).hexdigest()}"


def resolve_item_key(
    *, batch_key: str | None, item_key: str | None, order_id: UUID
) -> str | None:
    """Per-order idempotency key, or ``None`` when the caller supplied nothing.

    An explicit per-item key always wins over the derived one.
    """
    if item_key:
        return item_key
    if batch_key:
        return derive_item_key(batch_key, order_id)
    return None


def _is_unknown_integrity(exc: IntegrityError) -> bool:
    """True when the constraint is not one the service already understands."""
    text = str(exc.orig)
    return not any(name in text for name in KNOWN_BUSINESS_INTEGRITY_CONSTRAINTS)


async def _discard_unrecorded_item(session: AsyncSession) -> tuple[str, bool]:
    """Roll back a transition whose item row could not be written.

    Returns the error code and whether the item may be retried. A clean
    rollback proves nothing was applied, so the per-order idempotency key was
    never stored and a retry with the same key is safe. A failed rollback
    leaves the outcome unknown, and an unknown outcome is never retryable.
    """
    try:
        await session.rollback()
    except Exception:
        logger.error(
            "rollback after item persistence failure also failed", exc_info=True
        )
        return "ITEM_PERSISTENCE_UNKNOWN", False
    return "ITEM_PERSISTENCE_FAILED", True


async def transition_batch(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    principal: Principal,
    items: list[BatchItemRequest],
    dimension: str,
    target_status: str,
    expected_current_status: str | None = None,
    reason: str | None = None,
    metadata: dict[str, Any] | None = None,
    batch_key: str | None = None,
    trace_id: str | None = None,
    record: bool = True,
    parent_operation_id: UUID | None = None,
) -> BatchResult:
    """Apply one transition to many orders.

    Entry permission plus the service's own per-item checks; the batch gate never
    replaces them. Execution is sequential and capped at :data:`MAX_BATCH_ITEMS`.
    """
    principal.require(PERM_OMS_BATCH_STATUS)
    validate_batch_key(batch_key)

    if not items:
        raise ValueError("items must not be empty")
    if len(items) > MAX_BATCH_ITEMS:
        raise ValueError(f"at most {MAX_BATCH_ITEMS} items per batch")

    workspace_id = principal.workspace_id
    if batch_key:
        batch_id = derive_batch_id(workspace_id, batch_key)
        batch_id_stable = True
    else:
        batch_id = f"b_{uuid4().hex[:24]}"
        batch_id_stable = False

    # Order-level retry safety: at least one key source must exist for every item.
    retry_safe = bool(batch_key) or all(i.idempotency_key for i in items)

    result = BatchResult(
        batch_id=batch_id,
        batch_key=batch_key,
        batch_id_stable=batch_id_stable,
        retry_safe=retry_safe,
        total=len(items),
    )
    if not retry_safe:
        result.warnings.append("NO_IDEMPOTENCY_KEY")

    seen: set[UUID] = set()

    # Persist the operation before executing anything so the result is
    # queryable even if the caller never receives the response.
    operation_id: UUID | None = None
    item_ids: dict[UUID, UUID] = {}
    if record:
        try:
            operation_id, item_ids = await batch_operation_service.open_operation(
                session_factory,
                principal=principal,
                batch_id=batch_id,
                items=[(i.order_id, i.idempotency_key) for i in items],
                dimension=dimension,
                target_status=target_status,
                expected_current_status=expected_current_status,
                trace_id=trace_id,
                parent_operation_id=parent_operation_id,
            )
        except batch_operation_service.OperationRecordError as exc:
            raise BatchConflictError(str(exc)) from exc

    for item in items:
        if item.order_id in seen:
            result.items.append(
                BatchItemResult(
                    order_id=item.order_id,
                    outcome=BatchItemOutcome.SKIPPED,
                    error_code="DUPLICATE_IN_BATCH",
                    detail="the same order appears more than once in this batch",
                )
            )
            result.skipped += 1
            result.processed += 1
            continue
        seen.add(item.order_id)

        item_key = resolve_item_key(
            batch_key=batch_key,
            item_key=item.idempotency_key,
            order_id=item.order_id,
        )

        async with session_factory() as session:
            try:
                outcome = await order_status_service.transition(
                    session,
                    principal=principal,
                    order_id=item.order_id,
                    dimension=dimension,
                    target_status=target_status,
                    expected_current_status=expected_current_status,
                    reason=reason,
                    metadata=metadata,
                    idempotency_key=item_key,
                    trace_id=trace_id,
                    batch_id=batch_id,
                )
            except PrincipalPermissionDeniedError as exc:
                # Authorisation failure for this order: a business-style denial
                # that must not abort the batch.
                await session.rollback()
                if operation_id is not None:
                    await batch_operation_service.mark_item(
                        session_factory,
                        item_ids[item.order_id],
                        outcome="failed",
                        error_code=exc.code,
                        http_status=403,
                        detail=type(exc).__name__,
                        idempotency_key=item_key,
                    )
                result.items.append(
                    BatchItemResult(
                        order_id=item.order_id,
                        outcome=BatchItemOutcome.FAILED,
                        error_code=exc.code,
                        http_status=403,
                        detail=str(exc),
                    )
                )
                result.failed += 1
                result.processed += 1
                continue
            except OrderStatusError as exc:
                # Category A: business failure. Only this item is affected.
                await session.rollback()
                if operation_id is not None:
                    await batch_operation_service.mark_item(
                        session_factory,
                        item_ids[item.order_id],
                        outcome="failed",
                        error_code=exc.code,
                        http_status=exc.http_status,
                        detail=type(exc).__name__,
                        idempotency_key=item_key,
                    )
                result.items.append(
                    BatchItemResult(
                        order_id=item.order_id,
                        outcome=BatchItemOutcome.FAILED,
                        error_code=exc.code,
                        http_status=exc.http_status,
                        detail=str(exc),
                    )
                )
                result.failed += 1
                result.processed += 1
                continue
            except IntegrityError as exc:
                await session.rollback()
                if _is_unknown_integrity(exc):
                    # Category C-ish: an integrity conflict the service does not
                    # understand must not be sold as a business failure.
                    logger.error(
                        "batch unknown integrity error: batch_id=%s order=%s trace=%s",
                        batch_id,
                        item.order_id,
                        trace_id,
                        exc_info=True,
                    )
                    result.items.append(
                        BatchItemResult(
                            order_id=item.order_id,
                            outcome=BatchItemOutcome.UNCERTAIN,
                            error_code=BatchAbortReason.UNKNOWN_INTEGRITY_ERROR.value,
                            detail=type(exc).__name__,
                            retryable=True,
                        )
                    )
                    result.uncertain += 1
                    result.processed += 1
                    result.aborted = True
                    result.abort_reason = BatchAbortReason.UNKNOWN_INTEGRITY_ERROR
                    if operation_id is not None:
                        await batch_operation_service.mark_item(
                            session_factory,
                            item_ids[item.order_id],
                            outcome="uncertain",
                            error_code=(
                                BatchAbortReason.UNKNOWN_INTEGRITY_ERROR.value
                            ),
                            detail=type(exc).__name__,
                            # Not retryable: a new key would bypass the guarantee
                            # that the original attempt did not take effect.
                            retryable=False,
                        )
                    break
                # Known constraint: treat as a business failure and continue.
                result.items.append(
                    BatchItemResult(
                        order_id=item.order_id,
                        outcome=BatchItemOutcome.FAILED,
                        error_code="INTEGRITY_VIOLATION",
                        detail=type(exc).__name__,
                    )
                )
                result.failed += 1
                result.processed += 1
                continue
            except (OperationalError, DBAPIError) as exc:
                # Category B: the database is not healthy. Abort instead of
                # pretending each order failed on its own merits.
                await session.rollback()
                logger.error(
                    "batch infrastructure error: batch_id=%s order=%s trace=%s",
                    batch_id,
                    item.order_id,
                    trace_id,
                    exc_info=True,
                )
                result.items.append(
                    BatchItemResult(
                        order_id=item.order_id,
                        outcome=BatchItemOutcome.FAILED,
                        error_code=BatchAbortReason.INFRASTRUCTURE_ERROR.value,
                        detail=type(exc).__name__,
                        retryable=True,
                    )
                )
                result.failed += 1
                result.processed += 1
                result.aborted = True
                result.abort_reason = BatchAbortReason.INFRASTRUCTURE_ERROR
                if operation_id is not None:
                    await batch_operation_service.mark_item(
                        session_factory,
                        item_ids[item.order_id],
                        outcome="failed",
                        error_code=BatchAbortReason.INFRASTRUCTURE_ERROR.value,
                        detail=type(exc).__name__,
                        retryable=True,
                    )
                break
            except Exception as exc:
                # Category D: never swallow a programming error.
                await session.rollback()
                logger.error(
                    "batch unexpected error: batch_id=%s order=%s trace=%s",
                    batch_id,
                    item.order_id,
                    trace_id,
                    exc_info=True,
                )
                result.items.append(
                    BatchItemResult(
                        order_id=item.order_id,
                        outcome=BatchItemOutcome.UNCERTAIN,
                        error_code=BatchAbortReason.UNEXPECTED_ERROR.value,
                        detail=type(exc).__name__,
                        retryable=True,
                    )
                )
                result.uncertain += 1
                result.processed += 1
                result.aborted = True
                result.abort_reason = BatchAbortReason.UNEXPECTED_ERROR
                if operation_id is not None:
                    await batch_operation_service.mark_item(
                        session_factory,
                        item_ids[item.order_id],
                        outcome="uncertain",
                        error_code=BatchAbortReason.UNEXPECTED_ERROR.value,
                        detail=type(exc).__name__,
                        retryable=False,
                    )
                break

            if operation_id is not None:
                # Same transaction as the order change, its audit row, its
                # operation log and its outbox event: the item result can never
                # describe a transition that was not committed with it.
                #
                # If this write fails, the whole transaction is discarded rather
                # than committed without its item row. Keeping the order change
                # while losing the record of it would leave a committed
                # transition that no batch query can explain.
                try:
                    await batch_operation_service.mark_item_in_session(
                        session,
                        item_ids[item.order_id],
                        outcome="succeeded",
                        from_status=outcome.from_status,
                        to_status=outcome.to_status,
                        history_id=outcome.history_id,
                        replayed=outcome.replayed,
                        idempotency_key=item_key,
                    )
                except Exception as exc:
                    logger.error(
                        "batch item persistence failed: batch_id=%s order=%s trace=%s",
                        batch_id,
                        item.order_id,
                        trace_id,
                        exc_info=True,
                    )
                    code, retryable = await _discard_unrecorded_item(session)
                    result.items.append(
                        BatchItemResult(
                            order_id=item.order_id,
                            outcome=(
                                BatchItemOutcome.FAILED
                                if retryable
                                else BatchItemOutcome.UNCERTAIN
                            ),
                            error_code=code,
                            detail=type(exc).__name__,
                            retryable=retryable,
                        )
                    )
                    if retryable:
                        result.failed += 1
                    else:
                        result.uncertain += 1
                    result.processed += 1
                    result.aborted = True
                    result.abort_reason = BatchAbortReason.UNEXPECTED_ERROR
                    await batch_operation_service.mark_item(
                        session_factory,
                        item_ids[item.order_id],
                        outcome="failed" if retryable else "uncertain",
                        error_code=code,
                        detail=type(exc).__name__,
                        retryable=retryable,
                    )
                    break

            try:
                await session.commit()
            except Exception:
                # The commit may or may not have been applied. Never claim the
                # item failed; report uncertainty and stop using this session.
                logger.error(
                    "batch commit outcome unknown: batch_id=%s order=%s trace=%s",
                    batch_id,
                    item.order_id,
                    trace_id,
                    exc_info=True,
                )
                result.items.append(
                    BatchItemResult(
                        order_id=item.order_id,
                        outcome=BatchItemOutcome.UNCERTAIN,
                        error_code=BatchAbortReason.COMMIT_OUTCOME_UNKNOWN.value,
                        detail="commit raised; the transaction may or may not be applied",
                        retryable=True,
                    )
                )
                result.uncertain += 1
                result.processed += 1
                result.aborted = True
                result.abort_reason = BatchAbortReason.COMMIT_OUTCOME_UNKNOWN
                if operation_id is not None:
                    await batch_operation_service.mark_item(
                        session_factory,
                        item_ids[item.order_id],
                        outcome="uncertain",
                        error_code=BatchAbortReason.COMMIT_OUTCOME_UNKNOWN.value,
                        detail="commit outcome unknown",
                        # Must not be auto-retried: a fresh key would discard the
                        # per-order guard that proves the attempt did not apply.
                        retryable=False,
                    )
                break

            result.items.append(
                BatchItemResult(
                    order_id=item.order_id,
                    outcome=BatchItemOutcome.SUCCESS,
                    from_status=outcome.from_status,
                    to_status=outcome.to_status,
                    history_id=outcome.history_id,
                    replayed=outcome.replayed,
                )
            )
            result.succeeded += 1
            result.processed += 1

    if operation_id is not None:
        # Items the loop never reached after an abort must not stay pending.
        pending = [
            item_ids[i.order_id]
            for i in items
            if i.order_id in item_ids
            and i.order_id
            not in {entry.order_id for entry in result.items if entry.outcome != "pending"}
        ]
        try:
            await batch_operation_service.mark_remaining_not_executed(
                session_factory, pending
            )
            await batch_operation_service.close_operation(
                session_factory,
                operation_id,
                status="aborted" if result.aborted else "completed",
                abort_reason=(
                    result.abort_reason.value if result.abort_reason else None
                ),
            )
        except Exception:
            # Bookkeeping must not turn a reported batch result into a crash.
            logger.error(
                "failed to finalise batch operation %s", operation_id, exc_info=True
            )
        result.operation_id = operation_id

    return result
