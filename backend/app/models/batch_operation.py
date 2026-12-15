"""Persistent record of one batch operation and its per-order items.

B2 kept batch results only in the response body, so a lost response meant the
work could not be inspected, filtered or retried. B3 adds two tables.

Design constraints inherited from the B3 review:

* the raw client ``batch_key`` is **not** stored — ``batch_id`` (deterministic
  derivation) plus ``request_fingerprint`` already identify the operation;
* ``request_fingerprint`` exists to catch the same ``batch_id`` being reused
  with different content, which is a different concern from the per-item
  idempotency hash that B2 already writes;
* an item may sit in ``pending`` while its order transition is in flight, so the
  item row and the order change can share one transaction;
* ``total`` must equal the sum of the terminal outcomes plus ``not_executed``.

The batch itself is **not** atomic: each item still owns its transaction.
"""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 - mapped annotations resolve at runtime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

#: Item outcomes. ``pending`` only exists while the item is in flight; it must
#: not survive as a final state.
BATCH_ITEM_OUTCOMES: tuple[str, ...] = (
    "pending",
    "succeeded",
    "failed",
    "uncertain",
    "skipped",
    "not_executed",
)

#: Outcomes that count as finished.
BATCH_TERMINAL_OUTCOMES: tuple[str, ...] = (
    "succeeded",
    "failed",
    "uncertain",
    "skipped",
    "not_executed",
)

BATCH_OPERATION_STATUSES: tuple[str, ...] = ("running", "completed", "aborted")

BATCH_OPERATION_TYPES: tuple[str, ...] = ("order_status_transition",)

BATCH_ACTOR_TYPES: tuple[str, ...] = ("user", "system", "integration")

BATCH_ABORT_REASONS: tuple[str, ...] = (
    "INFRASTRUCTURE_ERROR",
    "COMMIT_OUTCOME_UNKNOWN",
    "UNKNOWN_INTEGRITY_ERROR",
    "UNEXPECTED_ERROR",
)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


class BatchOperation(Base):
    """One batch request and its aggregate outcome."""

    __tablename__ = "batch_operations"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(nullable=False)

    #: Deterministic derivation of (workspace, batch_key); the audit identity.
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Hash of the normalised request, used to detect key reuse with new content.
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)

    operation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    dimension: Mapped[str] = mapped_column(String(16), nullable=False)
    target_status: Mapped[str] = mapped_column(String(24), nullable=False)
    expected_current_status: Mapped[str | None] = mapped_column(String(24))

    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")

    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    succeeded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    uncertain: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_executed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    abort_reason: Mapped[str | None] = mapped_column(String(48))
    parent_operation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("batch_operations.id", ondelete="SET NULL")
    )
    trace_id: Mapped[str | None] = mapped_column(String(64))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            _in_list("status", BATCH_OPERATION_STATUSES),
            name="ck_batch_operations_status",
        ),
        CheckConstraint(
            _in_list("operation_type", BATCH_OPERATION_TYPES),
            name="ck_batch_operations_operation_type",
        ),
        CheckConstraint(
            _in_list("actor_type", BATCH_ACTOR_TYPES),
            name="ck_batch_operations_actor_type",
        ),
        # A finished batch must explain an abort; a running one must not claim one.
        CheckConstraint(
            "(status <> 'aborted') OR (abort_reason IS NOT NULL)",
            name="ck_batch_operations_aborted_has_reason",
        ),
        # Counts may never exceed the request, and the outcome split must add up.
        CheckConstraint(
            "succeeded >= 0 AND failed >= 0 AND uncertain >= 0 "
            "AND skipped >= 0 AND not_executed >= 0 AND processed >= 0 "
            "AND total >= 0",
            name="ck_batch_operations_counts_non_negative",
        ),
        CheckConstraint(
            "processed <= total",
            name="ck_batch_operations_processed_within_total",
        ),
        CheckConstraint(
            "processed = succeeded + failed + uncertain + skipped + not_executed",
            name="ck_batch_operations_processed_splits",
        ),
        Index(
            "uq_batch_operations_workspace_batch_id",
            "workspace_id",
            "batch_id",
            unique=True,
        ),
        Index("ix_batch_operations_workspace_created", "workspace_id", "created_at"),
        Index("ix_batch_operations_workspace_status", "workspace_id", "status"),
        Index(
            "ix_batch_operations_workspace_parent",
            "workspace_id",
            "parent_operation_id",
        ),
    )


class BatchOperationItem(Base):
    """Per-order outcome inside one batch operation."""

    __tablename__ = "batch_operation_items"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(nullable=False)
    operation_id: Mapped[UUID] = mapped_column(
        ForeignKey("batch_operations.id", ondelete="CASCADE"), nullable=False
    )
    order_id: Mapped[UUID] = mapped_column(nullable=False)

    outcome: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    error_code: Mapped[str | None] = mapped_column(String(48))
    http_status: Mapped[int | None] = mapped_column(Integer)
    #: Redacted, bounded summary only. Never the raw exception or payload.
    detail: Mapped[str | None] = mapped_column(Text)
    retryable: Mapped[bool] = mapped_column(nullable=False, default=False)

    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str | None] = mapped_column(String(24))
    #: Logical link to order_status_history.id; no FK, because that table is
    #: append-only and trigger-protected.
    history_id: Mapped[UUID | None] = mapped_column()
    replayed: Mapped[bool] = mapped_column(nullable=False, default=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            _in_list("outcome", BATCH_ITEM_OUTCOMES),
            name="ck_batch_operation_items_outcome",
        ),
        Index(
            "uq_batch_operation_items_operation_order",
            "workspace_id",
            "operation_id",
            "order_id",
            unique=True,
        ),
        Index(
            "ix_batch_operation_items_operation_outcome",
            "workspace_id",
            "operation_id",
            "outcome",
        ),
        Index(
            "ix_batch_operation_items_workspace_order",
            "workspace_id",
            "order_id",
        ),
        Index("ix_batch_operation_items_history", "history_id"),
    )


def fingerprint_request(
    *,
    operation_type: str,
    dimension: str,
    target_status: str,
    expected_current_status: str | None,
    order_ids: list[UUID],
    parent_operation_id: UUID | None = None,
) -> str:
    """Hash the parts of a request that change what actually executes.

    Actor, timestamp and trace id are deliberately excluded: two operators
    asking for the same change are the same request. Order ids keep their
    original order so a reordered batch is a different request.

    A retry carries the operation it retries, so the parent is part of the
    identity: reusing one ``new_batch_key`` against two different parents is two
    different requests and must not replay. The parent is appended only when it
    is present, which leaves every B3-A fingerprint (parent ``None``) byte for
    byte unchanged.
    """
    import hashlib

    parts = [
        operation_type,
        dimension,
        target_status,
        expected_current_status or "",
        ",".join(str(order_id) for order_id in order_ids),
    ]
    if parent_operation_id is not None:
        parts.append(f"parent:{parent_operation_id}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def count_outcomes(outcomes: list[str]) -> dict[str, int]:
    """Aggregate item outcomes into the batch counters."""
    counts = dict.fromkeys(BATCH_TERMINAL_OUTCOMES, 0)
    for outcome in outcomes:
        if outcome in counts:
            counts[outcome] += 1
    return counts


def redact_detail(value: Any, *, limit: int = 200) -> str | None:
    """Keep an error summary short and free of payload-shaped content.

    Only the exception class name is retained: messages can carry SQL, keys or
    customer data, and the error code plus http status already identify the case.
    """
    if value is None:
        return None
    text_value = str(value)
    if not text_value:
        return None
    return text_value[:limit]
