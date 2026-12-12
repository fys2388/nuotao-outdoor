"""Goods Receipt and inventory movement models (R2-B).

A goods receipt is the **only** sanctioned way to increase warehouse stock from
procurement. It records what physically arrived, produces immutable inventory
movements, and drives the purchase order's cumulative received quantity.

Design notes
------------
* ``goods_receipts.idempotency_key`` is unique per workspace: a retried POST with
  the same key returns the original receipt; the same key with a different
  payload is rejected with 409 by the service layer (``payload_hash`` supports
  that comparison without re-deriving business state).
* ``goods_receipt_items`` is the fact source for cumulative received quantity;
  ``purchase_order_items`` has no received column, so partial/full status is
  recomputed from confirmed receipts.
* ``inventory_movements`` is append-only. Corrections are made with a
  ``reverse_receipt`` movement, never by editing history (matches the R2
  directive: "不直接改写库存数量恢复错误，用反向库存 Movement 补偿").
* Supplier-direct (dropship) receipts must NOT increase Nuotao-owned warehouse
  stock; the service rejects a receipt whose PO is marked dropship.
"""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 - SQLAlchemy resolves Mapped[datetime] at runtime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import AI_JSON, Base, CreatedAtMixin, TimestampMixin, WorkspaceMixin

# Receipt lifecycle. A receipt is confirmed at creation inside the caller's
# transaction, so there is no long-lived draft state to reconcile.
GOODS_RECEIPT_STATUS_CONFIRMED = "confirmed"

# Movement types. Only ``receipt`` increases stock; ``reverse_receipt`` is the
# sanctioned compensation path.
MOVEMENT_TYPE_RECEIPT = "receipt"
MOVEMENT_TYPE_REVERSE_RECEIPT = "reverse_receipt"
MOVEMENT_TYPE_ADJUSTMENT = "adjustment"

VALID_LOCATIONS = ("cn", "us", "eu")


class GoodsReceipt(Base, TimestampMixin, WorkspaceMixin):
    """One confirmed physical receipt against a purchase order."""

    __tablename__ = "goods_receipts"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=lambda: uuid4())
    purchase_order_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("purchase_orders.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    receipt_number: Mapped[str] = mapped_column(String(64), nullable=False)
    # Workspace-scoped idempotency. Same key + same payload -> replay the
    # original receipt; same key + different payload -> 409 (service enforced).
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=GOODS_RECEIPT_STATUS_CONFIRMED,
    )
    received_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Free-form operator note (no PII enforced by the service layer).
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)

    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_goods_receipts_ws_idem"),
        UniqueConstraint("workspace_id", "receipt_number", name="uq_goods_receipts_ws_number"),
        Index("ix_goods_receipts_ws_po", "workspace_id", "purchase_order_id"),
    )


class GoodsReceiptItem(Base, WorkspaceMixin):
    """Line-level received quantity; the fact source for cumulative received."""

    __tablename__ = "goods_receipt_items"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=lambda: uuid4())
    goods_receipt_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("goods_receipts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purchase_order_item_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("purchase_order_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
    )
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity_received: Mapped[int] = mapped_column(Integer, nullable=False)
    location: Mapped[str] = mapped_column(String(32), nullable=False, default="cn")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        Index("ix_goods_receipt_items_po_item", "purchase_order_item_id"),
        Index("ix_goods_receipt_items_ws_sku", "workspace_id", "sku"),
    )


class InventoryMovement(Base, CreatedAtMixin, WorkspaceMixin):
    """Append-only inventory ledger entry produced by a goods receipt."""

    __tablename__ = "inventory_movements"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=lambda: uuid4())
    product_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    variation_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    location: Mapped[str] = mapped_column(String(32), nullable=False, default="cn")
    movement_type: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False, default="goods_receipt")
    reference_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        "metadata",  # ``metadata`` is reserved on declarative classes
        type_=AI_JSON,
        nullable=True,
    )

    __table_args__ = (
        Index("ix_inventory_movements_ws_product", "workspace_id", "product_id", "location"),
        Index("ix_inventory_movements_ref", "reference_type", "reference_id"),
    )
