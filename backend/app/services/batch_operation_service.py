"""Persist batch operations so their results can be queried later.

The B2 execution loop already owns the per-item transaction; this module only
adds the bookkeeping rows around it. The critical ordering is:

1. create the operation and all item rows (``pending``) in one transaction;
2. for each item, run the real transition and update that item's row **inside
   the same session** before committing, so the order change, its audit row, its
   operation log, its outbox event and the item result land together;
3. business failures are recorded afterwards in their own transaction, because
   the failed item's session was rolled back;
4. refresh the parent counters once at the end.

The batch stays non-atomic: item two may be committed while item three fails.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.models.batch_operation import (
    BatchOperation,
    BatchOperationItem,
    count_outcomes,
    fingerprint_request,
    redact_detail,
)

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.core.principal import Principal

logger = logging.getLogger(__name__)

OPERATION_TYPE = "order_status_transition"


class OperationRecordError(RuntimeError):
    """The operation row could not be created or updated."""


async def open_operation(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    principal: Principal,
    batch_id: str,
    items: list[tuple[UUID, str | None]],
    dimension: str,
    target_status: str,
    expected_current_status: str | None,
    trace_id: str | None,
    parent_operation_id: UUID | None = None,
) -> tuple[UUID, dict[UUID, UUID]]:
    """Create the operation plus one pending row per order.

    Returns the operation id and a map from order id to item id so the execution
    loop can update the row it already created.

    The batch id is the batch-level identity. It is checked **before** anything
    is written or executed:

    * same fingerprint — the request is a replay, so the stored operation is
      returned and the per-order idempotency keys decide what actually reruns;
    * different fingerprint — the same key is being reused for different work,
      which is refused outright. Replaying the stored operation instead would
      let an order that is new to this key execute while its siblings report a
      per-order conflict, producing side effects under a key that already
      described a different request.

    Concurrency is settled by the unique index on ``(workspace_id, batch_id)``:
    the losing writer rolls back and re-reads the winner's row, so two callers
    can never both execute the same batch id.
    """
    fingerprint = fingerprint_request(
        operation_type=OPERATION_TYPE,
        dimension=dimension,
        target_status=target_status,
        expected_current_status=expected_current_status,
        order_ids=[order_id for order_id, _ in items],
        parent_operation_id=parent_operation_id,
    )

    async with session_factory() as session:
        existing = await _load_by_batch_id(
            session, principal.workspace_id, batch_id
        )
        if existing is not None:
            return await _replay(session, existing, fingerprint)

        operation = BatchOperation(
            workspace_id=principal.workspace_id,
            batch_id=batch_id,
            request_fingerprint=fingerprint,
            operation_type=OPERATION_TYPE,
            dimension=dimension,
            target_status=target_status,
            expected_current_status=expected_current_status,
            actor_id=principal.actor_id,
            actor_type=principal.actor_type.value,
            source=principal.audit_source,
            status="running",
            total=len(items),
            parent_operation_id=parent_operation_id,
            trace_id=trace_id,
        )
        session.add(operation)

        try:
            # Flushing first claims the unique (workspace, batch_id) before any
            # item row exists, so a concurrent claim is detected before this
            # request has written anything it would have to undo.
            await session.flush()

            item_ids: dict[UUID, UUID] = {}
            # One row per distinct order: the execution loop skips repeats
            # inside a batch, so creating a second row would violate the unique
            # index before the loop ever saw it.
            for order_id, _ in items:
                if order_id in item_ids:
                    continue
                row = BatchOperationItem(
                    workspace_id=principal.workspace_id,
                    operation_id=operation.id,
                    order_id=order_id,
                    outcome="pending",
                )
                session.add(row)
                await session.flush()
                item_ids[order_id] = row.id

            await session.commit()
        except IntegrityError:
            await session.rollback()
            winner = await _load_by_batch_id(
                session, principal.workspace_id, batch_id
            )
            if winner is None:
                raise
            return await _replay(session, winner, fingerprint)

        return operation.id, item_ids


async def _load_by_batch_id(
    session: AsyncSession, workspace_id: UUID, batch_id: str
) -> BatchOperation | None:
    return (
        await session.execute(
            select(BatchOperation).where(
                BatchOperation.workspace_id == workspace_id,
                BatchOperation.batch_id == batch_id,
            )
        )
    ).scalars().first()


async def _replay(
    session: AsyncSession, existing: BatchOperation, fingerprint: str
) -> tuple[UUID, dict[UUID, UUID]]:
    """Reuse an existing operation, or refuse a conflicting request."""
    if existing.request_fingerprint != fingerprint:
        raise OperationRecordError(
            "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST: batch id "
            f"{existing.batch_id} already describes a different request"
        )
    item_ids = await _load_item_ids(session, existing.id)
    return existing.id, item_ids


async def _load_item_ids(session: AsyncSession, operation_id: UUID) -> dict[UUID, UUID]:
    rows = (
        await session.execute(
            select(BatchOperationItem.order_id, BatchOperationItem.id).where(
                BatchOperationItem.operation_id == operation_id
            )
        )
    ).all()
    return dict(rows)


async def mark_item_in_session(
    session: AsyncSession,
    item_id: UUID,
    *,
    outcome: str,
    from_status: str | None = None,
    to_status: str | None = None,
    history_id: UUID | None = None,
    replayed: bool = False,
    idempotency_key: str | None = None,
) -> None:
    """Update the item inside the caller's transaction.

    Called after a successful transition but before its commit, so the item row
    cannot diverge from the order change it describes.
    """
    await session.execute(
        update(BatchOperationItem)
        .where(BatchOperationItem.id == item_id)
        .values(
            outcome=outcome,
            from_status=from_status,
            to_status=to_status,
            history_id=history_id,
            replayed=replayed,
            idempotency_key=idempotency_key,
        )
    )


async def mark_item(
    session_factory: async_sessionmaker[AsyncSession],
    item_id: UUID,
    *,
    outcome: str,
    error_code: str | None = None,
    http_status: int | None = None,
    detail: str | None = None,
    retryable: bool = False,
    idempotency_key: str | None = None,
) -> None:
    """Update an item in its own transaction (used after a rollback)."""
    try:
        async with session_factory() as session:
            await session.execute(
                update(BatchOperationItem)
                .where(BatchOperationItem.id == item_id)
                .values(
                    outcome=outcome,
                    error_code=error_code,
                    http_status=http_status,
                    detail=redact_detail(detail),
                    retryable=retryable,
                    idempotency_key=idempotency_key,
                )
            )
            await session.commit()
    except Exception:
        # Recording is bookkeeping, not the business outcome: the caller has
        # already decided what this item did, and losing the row must not turn a
        # reported result into a crash.
        logger.error("failed to record batch item outcome", exc_info=True)


async def mark_remaining_not_executed(
    session_factory: async_sessionmaker[AsyncSession],
    item_ids: list[UUID],
) -> None:
    """Close out items the loop never reached after an abort."""
    if not item_ids:
        return
    async with session_factory() as session:
        await session.execute(
            update(BatchOperationItem)
            .where(BatchOperationItem.id.in_(item_ids))
            .values(outcome="not_executed")
        )
        await session.commit()


async def close_operation(
    session_factory: async_sessionmaker[AsyncSession],
    operation_id: UUID,
    *,
    status: str,
    abort_reason: str | None = None,
) -> None:
    """Recompute the counters from the item rows and finish the operation."""
    try:
        async with session_factory() as session:
            rows = (
                await session.execute(
                    select(BatchOperationItem.outcome).where(
                        BatchOperationItem.operation_id == operation_id
                    )
                )
            ).scalars().all()

            counts = count_outcomes(list(rows))
            processed = sum(counts.values())

            await session.execute(
                update(BatchOperation)
                .where(BatchOperation.id == operation_id)
                .values(
                    status=status,
                    abort_reason=abort_reason,
                    processed=processed,
                    succeeded=counts["succeeded"],
                    failed=counts["failed"],
                    uncertain=counts["uncertain"],
                    skipped=counts["skipped"],
                    not_executed=counts["not_executed"],
                )
            )
            await session.commit()
    except Exception:
        logger.error("failed to close batch operation %s", operation_id, exc_info=True)


# --------------------------------------------------------------------------- #
# B3-A queries
#
# Every statement carries the workspace predicate, so an operation id guessed
# from another tenant returns nothing rather than data.
# --------------------------------------------------------------------------- #

#: Children are a retry chain, not a tree: cap it so a long retry history
#: cannot make one request unbounded.
MAX_CHILDREN = 20


async def list_operations(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    status: str | None,
    operation_type: str | None,
    page: int,
    page_size: int,
) -> tuple[list[BatchOperation], int]:
    """Return one page of operations plus the total count."""
    from sqlalchemy import func

    conditions = [BatchOperation.workspace_id == workspace_id]
    if status:
        conditions.append(BatchOperation.status == status)
    if operation_type:
        conditions.append(BatchOperation.operation_type == operation_type)

    total = (
        await session.execute(
            select(func.count()).select_from(BatchOperation).where(*conditions)
        )
    ).scalar_one()

    rows = (
        await session.execute(
            select(BatchOperation)
            .where(*conditions)
            # Stable ordering: newest first, id as the tie breaker so paging
            # never repeats or skips a row when timestamps collide.
            .order_by(BatchOperation.created_at.desc(), BatchOperation.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return list(rows), total


async def get_operation(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    operation_id: UUID,
) -> BatchOperation | None:
    """Fetch one operation inside the caller's workspace."""
    return (
        await session.execute(
            select(BatchOperation).where(
                BatchOperation.workspace_id == workspace_id,
                BatchOperation.id == operation_id,
            )
        )
    ).scalars().first()


async def list_children(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    operation_id: UUID,
) -> list[BatchOperation]:
    """Retries of one operation, newest first and capped."""
    return list(
        (
            await session.execute(
                select(BatchOperation)
                .where(
                    BatchOperation.workspace_id == workspace_id,
                    BatchOperation.parent_operation_id == operation_id,
                )
                .order_by(
                    BatchOperation.created_at.desc(), BatchOperation.id.desc()
                )
                .limit(MAX_CHILDREN)
            )
        ).scalars().all()
    )


async def count_retryable(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    operation_id: UUID,
) -> int:
    """How many items a retry could pick up.

    ``uncertain`` is excluded on purpose: an unknown commit outcome must be
    verified before it can be retried, so it is not counted as available.
    """
    from sqlalchemy import func

    return (
        await session.execute(
            select(func.count())
            .select_from(BatchOperationItem)
            .where(
                BatchOperationItem.workspace_id == workspace_id,
                BatchOperationItem.operation_id == operation_id,
                BatchOperationItem.outcome == "failed",
                BatchOperationItem.retryable.is_(True),
            )
        )
    ).scalar_one()


async def list_items(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    operation_id: UUID,
    outcome: str | None,
    page: int,
    page_size: int,
) -> tuple[list[BatchOperationItem], int]:
    """Return one page of per-order results plus the total count."""
    from sqlalchemy import func

    conditions = [
        BatchOperationItem.workspace_id == workspace_id,
        BatchOperationItem.operation_id == operation_id,
    ]
    if outcome:
        conditions.append(BatchOperationItem.outcome == outcome)

    total = (
        await session.execute(
            select(func.count()).select_from(BatchOperationItem).where(*conditions)
        )
    ).scalar_one()

    rows = (
        await session.execute(
            select(BatchOperationItem)
            .where(*conditions)
            .order_by(
                BatchOperationItem.created_at.asc(), BatchOperationItem.id.asc()
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return list(rows), total


# --------------------------------------------------------------------------- #
# B3-B: selecting what may be retried
#
# The table below is the review's ruling, one row per outcome. It is the single
# place that decides retryability, so the "new batch_key", "explicit item list"
# and "clicked twice" paths cannot drift apart.
# --------------------------------------------------------------------------- #

#: Why an item may not be retried. Surfaced as the error code so an operator can
#: tell a permanent refusal from a "verify first" one.
RETRY_REFUSAL_REASONS: dict[str, str] = {
    "failed": "FAILED_NOT_RETRYABLE",
    "uncertain": "UNCERTAIN_REQUIRES_VERIFICATION",
    "succeeded": "ALREADY_SUCCEEDED",
    "skipped": "SKIPPED_DUPLICATE_IN_BATCH",
    "not_executed": "NOT_EXECUTED",
    "pending": "STILL_PENDING",
}

#: The two codes that mean "the commit outcome is unknown". They are called out
#: separately because they must never be retried, whatever ``retryable`` says.
UNCERTAIN_COMMIT_CODES: frozenset[str] = frozenset(
    {"COMMIT_OUTCOME_UNKNOWN", "ITEM_PERSISTENCE_UNKNOWN"}
)


def retry_refusal(item: BatchOperationItem) -> str | None:
    """Return the reason this item cannot be retried, or ``None`` if it can.

    Only ``failed`` with ``retryable`` true is retryable. ``uncertain`` is
    refused even when a row carries ``retryable`` true, because an unknown
    commit outcome has to be verified before anything runs again — otherwise a
    fresh key would silently bypass the per-order guard that proves the original
    attempt did not take effect.
    """
    if item.outcome != "failed":
        return RETRY_REFUSAL_REASONS.get(item.outcome, "NOT_RETRYABLE")
    if item.error_code in UNCERTAIN_COMMIT_CODES:
        return RETRY_REFUSAL_REASONS["uncertain"]
    if not item.retryable:
        return RETRY_REFUSAL_REASONS["failed"]
    return None


@dataclass(frozen=True, slots=True)
class RetrySelection:
    """What a retry request resolved to, before anything executes."""

    parent: BatchOperation
    retryable: list[BatchOperationItem]
    refused: list[tuple[BatchOperationItem, str]]


class RetrySelectionError(RuntimeError):
    """The retry request cannot proceed; carries the code to return."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


async def select_retryable(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    operation_id: UUID,
    item_ids: list[UUID] | None,
) -> RetrySelection:
    """Resolve a retry request against one parent operation.

    Every check happens here, before any order transition: a request that is
    going to be refused must not have executed anything first.
    """
    parent = await get_operation(
        session, workspace_id=workspace_id, operation_id=operation_id
    )
    if parent is None:
        raise RetrySelectionError("OPERATION_NOT_FOUND", "batch operation not found")

    conditions = [
        BatchOperationItem.workspace_id == workspace_id,
        BatchOperationItem.operation_id == operation_id,
    ]
    if item_ids:
        conditions.append(BatchOperationItem.id.in_(item_ids))

    rows = list(
        (
            await session.execute(
                select(BatchOperationItem)
                .where(*conditions)
                .order_by(BatchOperationItem.created_at.asc())
            )
        ).scalars().all()
    )

    if item_ids:
        found = {row.id for row in rows}
        missing = [item_id for item_id in item_ids if item_id not in found]
        if missing:
            # Also the answer for an item that exists in another workspace or
            # another operation: the caller cannot use this endpoint to probe.
            raise RetrySelectionError(
                "ITEM_NOT_IN_OPERATION",
                "item ids must belong to the operation being retried",
            )

    retryable: list[BatchOperationItem] = []
    refused: list[tuple[BatchOperationItem, str]] = []
    for row in rows:
        reason = retry_refusal(row)
        if reason is None:
            retryable.append(row)
        else:
            refused.append((row, reason))

    if not retryable:
        raise RetrySelectionError(
            "NOTHING_TO_RETRY",
            "no item of this operation may be retried",
        )

    # An explicit list is a request for exactly those items: refusing silently
    # would let a caller believe a succeeded item was retried.
    if item_ids and refused:
        first_row, reason = refused[0]
        raise RetrySelectionError(
            f"ITEM_NOT_RETRYABLE: {reason}",
            f"item {first_row.id} cannot be retried: {reason}",
        )

    return RetrySelection(parent=parent, retryable=retryable, refused=refused)


# --------------------------------------------------------------------------- #
# B3-C: CSV export
#
# The export is bounded and streamed. The count is taken first so an over-limit
# request is refused before a single byte of CSV is produced — a truncated file
# that looks complete is worse than an error. The rows are then read in batches,
# so a 10,000-row export does not become a 10,000-object list in memory.
# --------------------------------------------------------------------------- #

#: Hard ceiling on one export. Beyond this the caller must narrow the operation
#: rather than receive a file whose size depends on how busy the batch was.
MAX_EXPORT_ROWS = 10_000

#: Rows fetched per round trip. Large enough to amortise the query, small enough
#: that the peak object count stays flat regardless of the export size.
EXPORT_BATCH_SIZE = 500

#: Export order. ``order_id`` is stable and unique inside one operation, so
#: repeating the same export produces the same file.
EXPORT_ORDER_BY = (BatchOperationItem.order_id.asc(),)


async def count_export_items(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    operation_id: UUID,
) -> int:
    """How many item rows an export of this operation would contain."""
    from sqlalchemy import func

    return (
        await session.execute(
            select(func.count())
            .select_from(BatchOperationItem)
            .where(
                BatchOperationItem.workspace_id == workspace_id,
                BatchOperationItem.operation_id == operation_id,
            )
        )
    ).scalar_one()


async def iter_export_items(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    operation_id: UUID,
    batch_size: int = EXPORT_BATCH_SIZE,
):
    """Yield the operation's items one row at a time.

    ``session.stream`` keeps the result set on the server and hands back rows as
    the client consumes them, so memory use follows the batch size rather than
    the export size. The caller owns the session for the whole iteration.
    """
    statement = (
        select(BatchOperationItem)
        .where(
            BatchOperationItem.workspace_id == workspace_id,
            BatchOperationItem.operation_id == operation_id,
        )
        .order_by(*EXPORT_ORDER_BY)
        .execution_options(yield_per=batch_size)
    )
    result = await session.stream(statement)
    async for row in result.scalars():
        yield row
