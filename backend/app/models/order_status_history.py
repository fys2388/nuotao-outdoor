"""Append-only audit of OMS order status transitions.

One row per accepted status change on one dimension. The three dimensions are
independent (see ``services/oms_status_mapping.py``): a payment or fulfillment
change never implies an order-lifecycle change, and ``refunded`` belongs to the
payment dimension rather than to the order lifecycle.

Rows are written inside the same transaction as the order update, the operation
log row and the transactional-outbox row, so a committed status change always
has exactly one audit row and exactly one propagated event.

The table is append-only: a database trigger rejects UPDATE and DELETE.
Corrections are expressed by inserting a new row whose ``audit_metadata`` points
at the row it corrects.
"""

from __future__ import annotations

# ``datetime`` and ``UUID`` must stay importable at runtime: SQLAlchemy resolves
# ``Mapped[...]`` annotations while building the mapper, so a TYPE_CHECKING-only
# import makes the class fail to map.
from datetime import datetime  # noqa: TC003
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# Allowed values, kept here so services and tests share one definition with the
# CHECK constraints created by migration 0098.
ORDER_STATUS_DIMENSIONS: tuple[str, ...] = ("order", "payment", "fulfillment")
ORDER_STATUS_ACTOR_TYPES: tuple[str, ...] = (
    "user",
    "system",
    "agent",
    "integration",
)
ORDER_STATUS_SOURCES: tuple[str, ...] = (
    "admin",
    "api",
    "webhook",
    "batch",
    "system",
    "manual_override",
)


class OrderStatusHistory(Base):
    """One accepted transition of one status dimension of one order."""

    __tablename__ = "order_status_history"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=lambda: uuid4())
    workspace_id: Mapped[UUID] = mapped_column(nullable=False)
    order_id: Mapped[UUID] = mapped_column(nullable=False)

    dimension: Mapped[str] = mapped_column(String(16), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)

    # The actor is split so "who" is machine-readable: a user id, an integration
    # name or an agent name never has to be parsed out of a free-form string.
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False)

    # request_id ties one API call (and a batch) to every row it produced;
    # idempotency_key makes a replayed request a no-op instead of a second
    # transition.
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # ``metadata`` is reserved on declarative classes, so the attribute is named
    # audit_metadata while the column keeps the agreed name.
    audit_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON, nullable=False, default=dict
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "dimension IN ('order', 'payment', 'fulfillment')",
            name="ck_osh_dimension",
        ),
        CheckConstraint(
            "actor_type IN ('user', 'system', 'agent', 'integration')",
            name="ck_osh_actor_type",
        ),
        CheckConstraint(
            "source IN ('admin', 'api', 'webhook', 'batch', 'system', 'manual_override')",
            name="ck_osh_source",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "order_id"],
            ["orders.workspace_id", "orders.id"],
            name="fk_osh_order_workspace",
            ondelete="RESTRICT",
        ),
        Index("ix_osh_workspace_order_created", "workspace_id", "order_id", "created_at"),
        Index("ix_osh_request_id", "request_id"),
        Index(
            "uq_osh_idempotency",
            "workspace_id",
            "order_id",
            "dimension",
            "idempotency_key",
            unique=True,
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<OrderStatusHistory {self.dimension} "
            f"{self.from_status}->{self.to_status} order={self.order_id}>"
        )
