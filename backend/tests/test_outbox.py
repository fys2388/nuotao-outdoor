"""R2-A Transactional Outbox tests.

Coverage maps directly onto the ChatGPT R2 acceptance criteria that are
verifiable without a live Redis/PostgreSQL:

- atomicity: the outbox row commits or rolls back WITH the business row
- producer idempotency: one logical event (event_id) cannot be enqueued twice
- claim/lease: a claimed row is ``publishing`` and its expired lease is reclaimed
- dispatcher: at-least-once publish, mark published, retry with backoff, dead-letter
- consumer idempotency: ``claim_consumer_event`` returns True once, False after
- correlation: trace_id / correlation_id survive the round trip
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.outbox import (
    OUTBOX_STATUS_DEAD_LETTER,
    OUTBOX_STATUS_PENDING,
    OUTBOX_STATUS_PUBLISHED,
    OUTBOX_STATUS_PUBLISHING,
    OutboxConsumerInbox,
    OutboxEvent,
)
from app.services import outbox_service
from app.services.task_queue import MemoryStreamBackend


def _workspace():
    return DEFAULT_WORKSPACE_ID


async def _count_outbox(session) -> int:
    return len((await session.execute(select(OutboxEvent))).scalars().all())


def _rows_stmt():
    """Select outbox rows forcing a database read.

    The test session is ``expire_on_commit=False``, so ORM instances already in
    the identity map keep their old attributes; ``populate_existing`` refreshes
    them from the row the service just updated.
    """
    return select(OutboxEvent).execution_options(populate_existing=True)


class FailingBackend:
    """Queue backend whose ``add`` always raises (publish-failure simulation)."""

    def __init__(self) -> None:
        self.calls = 0

    async def add(self, stream: str, fields: dict[str, str], *, maxlen: int = 1000) -> str:
        self.calls += 1
        raise RuntimeError("redis down")


# ---------------------------------------------------------------------------
# Producer: atomicity and idempotency
# ---------------------------------------------------------------------------


async def test_enqueue_is_visible_only_after_commit(db_session):
    """The row is pending and flushed inside the caller's transaction."""
    row = await outbox_service.enqueue_event(
        db_session,
        workspace_id=_workspace(),
        event_type="supply.purchase_order_received",
        aggregate_type="purchase_order",
        aggregate_id="po-1",
        payload={"received_qty": 10},
        trace_id="trace-1",
        correlation_id="corr-1",
    )
    assert row.id is not None
    assert row.status == OUTBOX_STATUS_PENDING
    assert row.attempts == 0
    assert row.trace_id == "trace-1"
    assert row.correlation_id == "corr-1"
    assert row.payload == {"received_qty": 10}
    await db_session.commit()
    assert await _count_outbox(db_session) == 1


async def test_rollback_rolls_back_outbox_row_with_business_fact(db_session):
    """Atomicity: if the business transaction rolls back, the outbox row is gone.

    This is the core guarantee the outbox exists for - a business write and its
    event must never diverge.
    """
    await outbox_service.enqueue_event(
        db_session,
        workspace_id=_workspace(),
        event_type="supply.purchase_order_received",
        aggregate_type="purchase_order",
        aggregate_id="po-rollback",
        payload={"received_qty": 5},
    )
    await db_session.flush()
    await db_session.rollback()
    assert await _count_outbox(db_session) == 0


async def test_duplicate_event_id_is_rejected_by_unique_constraint(db_session):
    """A producer retry that reuses event_id must not create a second row."""
    event_id = uuid4()
    await outbox_service.enqueue_event(
        db_session,
        workspace_id=_workspace(),
        event_type="order.created",
        aggregate_type="order",
        aggregate_id="o-1",
        payload={},
        event_id=event_id,
    )
    await db_session.commit()

    with pytest.raises(IntegrityError):
        await outbox_service.enqueue_event(
            db_session,
            workspace_id=_workspace(),
            event_type="order.created",
            aggregate_type="order",
            aggregate_id="o-1",
            payload={},
            event_id=event_id,
        )
        await db_session.commit()
    await db_session.rollback()
    assert await _count_outbox(db_session) == 1


# ---------------------------------------------------------------------------
# Dispatcher: claim, publish, retry, dead-letter, lease reclaim
# ---------------------------------------------------------------------------


async def test_claim_pending_marks_publishing_and_increments_attempts(db_session):
    await outbox_service.enqueue_event(
        db_session,
        workspace_id=_workspace(),
        event_type="supply.purchase_order_received",
        aggregate_type="purchase_order",
        aggregate_id="po-claim",
        payload={},
    )
    await db_session.commit()

    claimed = await outbox_service.claim_pending(db_session, batch_size=10)
    assert len(claimed) == 1
    assert claimed[0].status == OUTBOX_STATUS_PUBLISHING
    assert claimed[0].attempts == 1
    assert claimed[0].lease_until is not None


async def test_dispatch_publishes_to_stream_and_marks_published(db_session):
    backend = MemoryStreamBackend()
    await outbox_service.enqueue_event(
        db_session,
        workspace_id=_workspace(),
        event_type="supply.purchase_order_received",
        aggregate_type="purchase_order",
        aggregate_id="po-dispatch",
        payload={"received_qty": 3},
        trace_id="trace-dispatch",
        correlation_id="corr-dispatch",
    )
    await db_session.commit()

    result = await outbox_service.dispatch_batch(db_session, backend=backend)
    assert result == {"published": 1, "failed": 0, "dead_lettered": 0}

    row = (await db_session.execute(_rows_stmt())).scalar_one()
    assert row.status == OUTBOX_STATUS_PUBLISHED
    assert row.published_at is not None
    assert row.lease_until is None

    messages = await backend.read_group(get_settings().outbox_stream, "test-group", "test-consumer", count=10)
    assert len(messages) == 1
    fields = messages[0].fields
    assert fields[outbox_service.FIELD_EVENT_TYPE] == "supply.purchase_order_received"
    assert fields[outbox_service.FIELD_AGGREGATE_ID] == "po-dispatch"
    assert fields[outbox_service.FIELD_TRACE_ID] == "trace-dispatch"
    assert fields[outbox_service.FIELD_CORRELATION_ID] == "corr-dispatch"


async def test_publish_failure_schedules_retry_and_keeps_row_pending(db_session):
    await outbox_service.enqueue_event(
        db_session,
        workspace_id=_workspace(),
        event_type="order.created",
        aggregate_type="order",
        aggregate_id="o-retry",
        payload={},
    )
    await db_session.commit()

    backend = FailingBackend()
    result = await outbox_service.dispatch_batch(db_session, backend=backend)
    assert result == {"published": 0, "failed": 1, "dead_lettered": 0}

    row = (await db_session.execute(_rows_stmt())).scalar_one()
    assert row.status == OUTBOX_STATUS_PENDING
    assert row.attempts == 1
    assert row.last_error is not None and "redis down" in row.last_error
    # Backoff pushes the retry into the future, so an immediate re-dispatch
    # claims nothing (the row is not yet due). SQLite returns naive datetimes,
    # so normalize before comparing with an aware UTC "now".
    available = row.available_at
    if available.tzinfo is None:
        available = available.replace(tzinfo=UTC)
    assert available > datetime.now(UTC)


async def test_exhausted_attempts_dead_letter_the_row(db_session):
    get_settings().outbox_max_attempts = 2
    try:
        await outbox_service.enqueue_event(
            db_session,
            workspace_id=_workspace(),
            event_type="order.created",
            aggregate_type="order",
            aggregate_id="o-dead",
            payload={},
        )
        await db_session.commit()

        backend = FailingBackend()
        # Attempt 1: pending -> retry scheduled.
        first = await outbox_service.dispatch_batch(db_session, backend=backend)
        assert first["failed"] == 1
        # Force the backoff window open so the second claim can see the row.
        row = (await db_session.execute(_rows_stmt())).scalar_one()
        row.available_at = datetime.now(UTC) - timedelta(seconds=1)
        await db_session.commit()

        second = await outbox_service.dispatch_batch(db_session, backend=backend)
        assert second == {"published": 0, "failed": 0, "dead_lettered": 1}

        row = (await db_session.execute(_rows_stmt())).scalar_one()
        assert row.status == OUTBOX_STATUS_DEAD_LETTER
        assert row.attempts == 2
    finally:
        get_settings().outbox_max_attempts = 5


async def test_reclaim_expired_lease_returns_row_to_pending(db_session):
    """A crashed dispatcher's ``publishing`` claim is recovered by lease expiry."""
    await outbox_service.enqueue_event(
        db_session,
        workspace_id=_workspace(),
        event_type="order.created",
        aggregate_type="order",
        aggregate_id="o-lease",
        payload={},
    )
    await db_session.commit()

    claimed = await outbox_service.claim_pending(db_session, batch_size=10)
    assert len(claimed) == 1
    row = (await db_session.execute(_rows_stmt())).scalar_one()
    assert row.status == OUTBOX_STATUS_PUBLISHING

    # Simulate a lease that expired while the dispatcher was dead.
    row.lease_until = datetime.now(UTC) - timedelta(seconds=5)
    await db_session.commit()

    reclaimed = await outbox_service.reclaim_expired_leases(db_session)
    assert reclaimed == 1
    row = (await db_session.execute(_rows_stmt())).scalar_one()
    assert row.status == OUTBOX_STATUS_PENDING
    assert row.lease_until is None


async def test_replay_dead_letters_restores_pending_with_fresh_budget(db_session):
    await outbox_service.enqueue_event(
        db_session,
        workspace_id=_workspace(),
        event_type="order.created",
        aggregate_type="order",
        aggregate_id="o-replay",
        payload={},
    )
    await db_session.commit()
    row = (await db_session.execute(_rows_stmt())).scalar_one()
    row.status = OUTBOX_STATUS_DEAD_LETTER
    row.attempts = 5
    row.last_error = "boom"
    await db_session.commit()

    replayed = await outbox_service.replay_dead_letters(db_session)
    assert replayed == 1
    row = (await db_session.execute(_rows_stmt())).scalar_one()
    assert row.status == OUTBOX_STATUS_PENDING
    assert row.attempts == 0
    assert row.last_error is None


# ---------------------------------------------------------------------------
# Consumer idempotency
# ---------------------------------------------------------------------------


async def test_consumer_claims_event_once(db_session):
    event_id = uuid4()
    first = await outbox_service.claim_consumer_event(db_session, consumer_name="inventory", event_id=event_id)
    assert first is True
    await db_session.commit()

    second = await outbox_service.claim_consumer_event(db_session, consumer_name="inventory", event_id=event_id)
    assert second is False
    await db_session.commit()

    rows = (await db_session.execute(select(OutboxConsumerInbox))).scalars().all()
    assert len(rows) == 1
    assert await outbox_service.inbox_size(db_session, consumer_name="inventory") == 1


async def test_consumers_are_isolated_per_consumer_name(db_session):
    event_id = uuid4()
    assert await outbox_service.claim_consumer_event(db_session, consumer_name="inventory", event_id=event_id)
    assert await outbox_service.claim_consumer_event(db_session, consumer_name="finance", event_id=event_id)
    await db_session.commit()
    assert await outbox_service.inbox_size(db_session) == 2


# ---------------------------------------------------------------------------
# Config-driven behaviour
# ---------------------------------------------------------------------------


def test_outbox_defaults_are_disabled_and_config_driven():
    settings = get_settings()
    assert settings.outbox_dispatcher_enabled is False
    assert settings.outbox_stream == "nuotao:outbox"
    assert settings.outbox_max_attempts == 5
    assert settings.outbox_lease_seconds == 60
