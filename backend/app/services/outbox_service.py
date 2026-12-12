"""Transactional Outbox service (R2-A).

Two responsibilities, kept deliberately separate:

1. **Producers** call :func:`enqueue_event` from inside their own business
   transaction (``commit=False``, the default). The outbox row is written with
   the business row and becomes visible only after commit - this is the atomicity
   guarantee.

2. **The dispatcher** calls :func:`dispatch_batch` on a separate session. It
   claims ``pending`` rows with a lease (``FOR UPDATE SKIP LOCKED`` on
   PostgreSQL), publishes them to Redis Streams, and marks them ``published``.
   Delivery is at-least-once; consumers deduplicate via :func:`claim_consumer_event`.

State machine::

    pending --claim--> publishing --ok--> published
       ^                  |
       |                  +--fail--> pending (backoff) / dead_letter (max attempts)
       +------------------ reclaim expired lease (crashed dispatcher)

This module never claims exactly-once delivery. The database transaction gives
atomicity of *business write + event write*; the dispatcher gives at-least-once
publication; the consumer inbox gives effectively-once side effects.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.config import get_settings
from app.core.tracing import get_trace_id
from app.models.outbox import (
    OUTBOX_STATUS_DEAD_LETTER,
    OUTBOX_STATUS_PENDING,
    OUTBOX_STATUS_PUBLISHED,
    OUTBOX_STATUS_PUBLISHING,
    OutboxConsumerInbox,
    OutboxEvent,
)
from app.services.task_queue import TaskQueueBackend, get_queue_backend

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Stream field names. Kept stable: consumers parse by key, not by position.
FIELD_EVENT_ID = "event_id"
FIELD_EVENT_TYPE = "event_type"
FIELD_WORKSPACE_ID = "workspace_id"
FIELD_AGGREGATE_TYPE = "aggregate_type"
FIELD_AGGREGATE_ID = "aggregate_id"
FIELD_PAYLOAD = "payload"
FIELD_TRACE_ID = "trace_id"
FIELD_CORRELATION_ID = "correlation_id"


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# Producer side: write the outbox row inside the caller's transaction.
# ---------------------------------------------------------------------------


async def enqueue_event(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    payload: dict[str, Any] | None = None,
    trace_id: str | None = None,
    correlation_id: str | None = None,
    event_id: UUID | None = None,
    commit: bool = False,
) -> OutboxEvent:
    """Insert a pending outbox row in the caller's transaction.

    ``commit=False`` (default) only flushes: the caller's transaction owns the
    commit boundary, so the business fact and this event commit atomically.
    ``commit=True`` is for callers that have no surrounding transaction.

    ``event_id`` is generated once and preserved across producer retries; a
    duplicate insert for the same ``event_id`` is caught by the unique constraint
    (callers should treat that as "already enqueued").
    """
    row = OutboxEvent(
        event_id=event_id or uuid4(),
        workspace_id=workspace_id,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload or {},
        trace_id=trace_id or get_trace_id(),
        correlation_id=correlation_id,
        status=OUTBOX_STATUS_PENDING,
        available_at=_now(),
    )
    session.add(row)
    if commit:
        await session.commit()
        await session.refresh(row)
    else:
        await session.flush()
    return row


# ---------------------------------------------------------------------------
# Dispatcher side: claim, publish, mark. Never touches business tables.
# ---------------------------------------------------------------------------


def _backoff_seconds(attempts: int) -> int:
    """Exponential backoff, capped. ``attempts`` is the count AFTER this failure."""
    settings = get_settings()
    base = max(1, settings.outbox_retry_base_seconds)
    cap = max(base, settings.outbox_retry_max_seconds)
    delay = base * (2 ** max(0, attempts - 1))
    return min(delay, cap)


async def reclaim_expired_leases(session: AsyncSession) -> int:
    """Return rows whose ``publishing`` lease expired to ``pending``.

    A dispatcher that crashed after claiming (but before publishing or marking)
    leaves rows stuck in ``publishing``. This is the recovery path: the lease
    expiry, not a heartbeat, decides ownership.
    """
    now = _now()
    result = await session.execute(
        update(OutboxEvent)
        .where(
            OutboxEvent.status == OUTBOX_STATUS_PUBLISHING,
            OutboxEvent.lease_until.is_not(None),
            OutboxEvent.lease_until < now,
        )
        .values(status=OUTBOX_STATUS_PENDING, lease_until=None, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    reclaimed = int(result.rowcount or 0)
    if reclaimed:
        logger.warning("outbox: reclaimed %s expired lease(s)", reclaimed)
    return reclaimed


async def claim_pending(
    session: AsyncSession,
    *,
    batch_size: int | None = None,
) -> list[OutboxEvent]:
    """Claim up to ``batch_size`` due pending rows, marking them ``publishing``.

    The claim is atomic per row on PostgreSQL (``FOR UPDATE SKIP LOCKED``), so
    two dispatchers never publish the same row concurrently. On SQLite (tests)
    the lock clause is omitted; tests run single-writer.
    """
    settings = get_settings()
    size = batch_size or settings.outbox_batch_size
    now = _now()
    lease = now + timedelta(seconds=max(1, settings.outbox_lease_seconds))

    stmt = (
        select(OutboxEvent)
        .where(
            OutboxEvent.status == OUTBOX_STATUS_PENDING,
            OutboxEvent.available_at <= now,
        )
        .order_by(OutboxEvent.id.asc())
        .limit(size)
    )
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    rows = list((await session.execute(stmt)).scalars().all())
    if not rows:
        await session.commit()
        return []

    ids = [row.id for row in rows]
    await session.execute(
        update(OutboxEvent)
        .where(OutboxEvent.id.in_(ids))
        .values(
            status=OUTBOX_STATUS_PUBLISHING,
            attempts=OutboxEvent.attempts + 1,
            lease_until=lease,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    # Return fresh values (attempts/status changed by the UPDATE above). The
    # session is ``expire_on_commit=False`` and the objects are already in the
    # identity map, so a plain re-select would hand back stale attributes;
    # ``populate_existing`` forces a database read.
    refreshed = (
        (
            await session.execute(
                select(OutboxEvent).where(OutboxEvent.id.in_(ids)).execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    return list(refreshed)


def _message_fields(row: OutboxEvent) -> dict[str, str]:
    """Build the Redis Stream message. JSON payload is serialized as text."""
    return {
        FIELD_EVENT_ID: str(row.event_id),
        FIELD_EVENT_TYPE: row.event_type,
        FIELD_WORKSPACE_ID: str(row.workspace_id),
        FIELD_AGGREGATE_TYPE: row.aggregate_type,
        FIELD_AGGREGATE_ID: row.aggregate_id,
        FIELD_PAYLOAD: json.dumps(row.payload or {}, ensure_ascii=False, sort_keys=True),
        FIELD_TRACE_ID: row.trace_id or "",
        FIELD_CORRELATION_ID: row.correlation_id or "",
    }


async def mark_published(session: AsyncSession, *, row_id: int) -> None:
    """Mark a claimed row ``published``. Called after the stream write returns."""
    now = _now()
    await session.execute(
        update(OutboxEvent)
        .where(OutboxEvent.id == row_id, OutboxEvent.status == OUTBOX_STATUS_PUBLISHING)
        .values(
            status=OUTBOX_STATUS_PUBLISHED,
            published_at=now,
            lease_until=None,
            last_error=None,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )


async def mark_failed(
    session: AsyncSession,
    *,
    row_id: int,
    error: str,
) -> str:
    """Record a publish failure and schedule a retry or dead-letter the row.

    Returns the resulting status (``pending`` or ``dead_letter``) for logging and
    tests. ``attempts`` was already incremented by the claim, so it reflects the
    number of publish attempts for this row.
    """
    settings = get_settings()
    now = _now()
    row = (
        await session.execute(
            select(OutboxEvent)
            .where(OutboxEvent.id == row_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        return OUTBOX_STATUS_DEAD_LETTER

    attempts = row.attempts
    if attempts >= max(1, settings.outbox_max_attempts):
        row.status = OUTBOX_STATUS_DEAD_LETTER
        row.lease_until = None
        row.last_error = error[:4000]
        row.updated_at = now
        new_status = OUTBOX_STATUS_DEAD_LETTER
    else:
        row.status = OUTBOX_STATUS_PENDING
        row.lease_until = None
        row.available_at = now + timedelta(seconds=_backoff_seconds(attempts))
        row.last_error = error[:4000]
        row.updated_at = now
        new_status = OUTBOX_STATUS_PENDING
    return new_status


async def dispatch_batch(
    session: AsyncSession,
    *,
    backend: TaskQueueBackend | None = None,
    batch_size: int | None = None,
) -> dict[str, int]:
    """Claim and publish one batch. Returns ``{published, failed, dead_lettered}``.

    A failure of one row never aborts the batch: each row is published and
    finalized independently, matching the dispatcher's at-least-once contract.
    """
    settings = get_settings()
    stream = settings.outbox_stream
    maxlen = settings.outbox_maxlen
    queue = backend or get_queue_backend()

    rows = await claim_pending(session, batch_size=batch_size)
    published = failed = dead_lettered = 0
    for row in rows:
        try:
            await queue.add(stream, _message_fields(row), maxlen=maxlen)
        except Exception as exc:
            status = await mark_failed(session, row_id=row.id, error=f"{type(exc).__name__}: {exc}")
            if status == OUTBOX_STATUS_DEAD_LETTER:
                dead_lettered += 1
                logger.error(
                    "outbox: event %s (%s) dead-lettered after %s attempts: %s",
                    row.event_id,
                    row.event_type,
                    row.attempts,
                    exc,
                )
            else:
                failed += 1
                logger.warning(
                    "outbox: publish failed for event %s (%s), retry scheduled: %s",
                    row.event_id,
                    row.event_type,
                    exc,
                )
            await session.commit()
            continue

        await mark_published(session, row_id=row.id)
        await session.commit()
        published += 1

    if rows:
        logger.info(
            "outbox: batch published=%s failed=%s dead_lettered=%s",
            published,
            failed,
            dead_lettered,
        )
    return {"published": published, "failed": failed, "dead_lettered": dead_lettered}


async def replay_dead_letters(
    session: AsyncSession,
    *,
    batch_size: int | None = None,
) -> int:
    """Manual replay hook: move ``dead_letter`` rows back to ``pending``.

    Called by an operator (or an approved admin action), never automatically.
    Attempts are reset so the row gets a fresh retry budget.
    """
    settings = get_settings()
    size = batch_size or settings.outbox_batch_size
    rows = list(
        (
            await session.execute(
                select(OutboxEvent)
                .where(OutboxEvent.status == OUTBOX_STATUS_DEAD_LETTER)
                .order_by(OutboxEvent.id.asc())
                .limit(size)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return 0
    now = _now()
    for row in rows:
        row.status = OUTBOX_STATUS_PENDING
        row.attempts = 0
        row.lease_until = None
        row.available_at = now
        row.last_error = None
        row.updated_at = now
    await session.commit()
    return len(rows)


# ---------------------------------------------------------------------------
# Consumer side: idempotent per (consumer, event_id).
# ---------------------------------------------------------------------------


def _insert_inbox(session: AsyncSession) -> Any:
    """Return the dialect-appropriate insert for ``outbox_consumer_inbox``."""
    dialect = session.bind.dialect.name if session.bind is not None else "sqlite"
    if dialect == "postgresql":
        return pg_insert(OutboxConsumerInbox)
    return sqlite_insert(OutboxConsumerInbox)


async def claim_consumer_event(
    session: AsyncSession,
    *,
    consumer_name: str,
    event_id: UUID,
) -> bool:
    """Return True when this consumer has NOT handled ``event_id`` yet.

    True  -> caller may apply the side effect; the inbox row is inserted now
             (same transaction as the side effect, so a crash re-applies it).
    False -> already handled; caller must skip the side effect.

    Uses ``INSERT ... ON CONFLICT DO NOTHING`` so concurrent duplicate
    deliveries race safely without an IntegrityError killing the transaction.
    """
    now = _now()
    stmt = (
        _insert_inbox(session)
        .values(
            consumer_name=consumer_name,
            event_id=event_id,
            status="processed",
            processed_at=now,
        )
        .on_conflict_do_nothing(index_elements=["consumer_name", "event_id"])
    )
    result = await session.execute(stmt)
    claimed = int(result.rowcount or 0) == 1
    if not claimed:
        logger.debug("outbox: consumer %s skipped duplicate event %s", consumer_name, event_id)
    return claimed


async def inbox_size(session: AsyncSession, *, consumer_name: str | None = None) -> int:
    """Count processed events (optionally for one consumer). Test/diagnostic helper."""
    from sqlalchemy import func as sa_func

    stmt = select(sa_func.count()).select_from(OutboxConsumerInbox)
    if consumer_name is not None:
        stmt = stmt.where(OutboxConsumerInbox.consumer_name == consumer_name)
    return int((await session.execute(stmt)).scalar_one())
