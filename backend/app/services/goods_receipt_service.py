"""Goods Receipt service (R2-B): the single sanctioned stock-increase path.

Everything below runs inside **one** PostgreSQL transaction owned by the caller:

    purchase order lock
    -> receipt validation (SKU / quantity / over-receipt)
    -> GoodsReceipt + GoodsReceiptItems
    -> InventoryMovements (append-only)
    -> InventorySnapshot update (quantity / available, reserved untouched)
    -> purchase order status recomputation (partial_received / received)
    -> EventLog row  (commit=False)
    -> Transactional Outbox row (commit=False)

The caller commits; any exception rolls the whole set back. Redis publication
happens later, from the outbox dispatcher, never inside this transaction.

Idempotency: ``(workspace_id, idempotency_key)`` is unique. A retried request
with the same key and the same payload returns the original receipt; the same
key with a different payload raises :class:`GoodsReceiptConflictError` (409).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.core.tracing import get_trace_id
from app.models.goods_receipt import (
    GOODS_RECEIPT_STATUS_CONFIRMED,
    MOVEMENT_TYPE_RECEIPT,
    VALID_LOCATIONS,
    GoodsReceipt,
    GoodsReceiptItem,
    InventoryMovement,
)
from app.models.supply_chain import InventorySnapshot, PurchaseOrder, PurchaseOrderItem
from app.services import event_service, outbox_service

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# PO states that may receive stock. ``draft``/``approved`` have not been ordered
# yet; ``received`` is already complete (extra receipts are rejected).
_RECEIVABLE_STATES = {"ordered", "partial_received"}

STOCK_OWNERSHIP_NUOTAO = "nuotao_owned"
STOCK_OWNERSHIP_SUPPLIER_DIRECT = "supplier_direct"


class GoodsReceiptError(Exception):
    """Base error for goods-receipt failures (mapped to 400 by the API)."""


class GoodsReceiptNotFoundError(GoodsReceiptError):
    """The purchase order does not exist in this workspace (404)."""


class GoodsReceiptConflictError(GoodsReceiptError):
    """Idempotency key reuse with a different payload (409)."""


class GoodsReceiptValidationError(GoodsReceiptError):
    """Business rule violation (400)."""


@dataclass(frozen=True)
class ReceiptItemInput:
    """One requested line: which PO item, how many, from which location."""

    purchase_order_item_id: UUID
    quantity: int


@dataclass(frozen=True)
class GoodsReceiptResult:
    """Outcome of a receipt request."""

    receipt: GoodsReceipt
    replayed: bool
    purchase_order_status: str
    total_received: dict[str, int]


def payload_hash(
    *,
    po_id: UUID,
    items: list[ReceiptItemInput],
    location: str,
    stock_ownership: str,
    note: str | None,
) -> str:
    """Deterministic hash of the business payload (for 409 detection)."""
    canonical = {
        "po_id": str(po_id),
        "location": location,
        "stock_ownership": stock_ownership,
        "note": note or "",
        "items": sorted(
            [{"po_item": str(i.purchase_order_item_id), "qty": int(i.quantity)} for i in items],
            key=lambda x: (x["po_item"], x["qty"]),
        ),
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


async def _find_receipt_by_key(
    session: AsyncSession, *, workspace_id: UUID, idempotency_key: str
) -> GoodsReceipt | None:
    return (
        await session.execute(
            select(GoodsReceipt).where(
                GoodsReceipt.workspace_id == workspace_id,
                GoodsReceipt.idempotency_key == idempotency_key,
            )
        )
    ).scalar_one_or_none()


async def _received_by_po_item(
    session: AsyncSession, *, workspace_id: UUID, po_item_ids: list[UUID]
) -> dict[UUID, int]:
    """Cumulative received quantity per PO item, from confirmed receipts."""
    if not po_item_ids:
        return {}
    rows = (
        await session.execute(
            select(
                GoodsReceiptItem.purchase_order_item_id,
                func.coalesce(func.sum(GoodsReceiptItem.quantity_received), 0),
            )
            .where(
                GoodsReceiptItem.workspace_id == workspace_id,
                GoodsReceiptItem.purchase_order_item_id.in_(po_item_ids),
            )
            .group_by(GoodsReceiptItem.purchase_order_item_id)
        )
    ).all()
    return {row[0]: int(row[1]) for row in rows}


async def _po_received_totals(session: AsyncSession, *, workspace_id: UUID, po_id: UUID) -> dict[UUID, int]:
    """Cumulative received quantity for every line of a PO."""
    item_ids = [
        row[0]
        for row in (
            await session.execute(
                select(PurchaseOrderItem.id).where(
                    PurchaseOrderItem.workspace_id == workspace_id,
                    PurchaseOrderItem.purchase_order_id == po_id,
                )
            )
        ).all()
    ]
    return await _received_by_po_item(session, workspace_id=workspace_id, po_item_ids=item_ids)


def _assert_ownership(stock_ownership: str) -> None:
    if stock_ownership not in {STOCK_OWNERSHIP_NUOTAO, STOCK_OWNERSHIP_SUPPLIER_DIRECT}:
        raise GoodsReceiptValidationError(f"unknown stock_ownership '{stock_ownership}'")
    if stock_ownership == STOCK_OWNERSHIP_SUPPLIER_DIRECT:
        # R2 directive: supplier-direct fulfillment must never be booked as
        # Nuotao-owned warehouse stock.
        raise GoodsReceiptValidationError(
            "supplier-direct receipts must not increase Nuotao-owned warehouse stock; "
            "record supplier fulfillment through the fulfillment flow instead"
        )


async def create_goods_receipt(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    items: list[ReceiptItemInput],
    location: str,
    idempotency_key: str,
    actor_user_id: str | None = None,
    note: str | None = None,
    trace_id: str | None = None,
    stock_ownership: str = STOCK_OWNERSHIP_NUOTAO,
) -> GoodsReceiptResult:
    """Create a confirmed goods receipt inside the caller's transaction.

    The caller MUST commit. Nothing here calls ``session.commit()``; the single
    commit also persists the EventLog row and the outbox row.
    """
    if not idempotency_key or not idempotency_key.strip():
        raise GoodsReceiptValidationError("Idempotency-Key is required")
    if location not in VALID_LOCATIONS:
        raise GoodsReceiptValidationError(f"invalid location '{location}'; expected one of {list(VALID_LOCATIONS)}")
    if not items:
        raise GoodsReceiptValidationError("at least one receipt item is required")
    _assert_ownership(stock_ownership)

    resolved_trace = trace_id or get_trace_id()
    digest = payload_hash(
        po_id=po_id,
        items=items,
        location=location,
        stock_ownership=stock_ownership,
        note=note,
    )

    # --- Idempotency: replay or reject -------------------------------------
    existing = await _find_receipt_by_key(session, workspace_id=workspace_id, idempotency_key=idempotency_key)
    if existing is not None:
        if existing.payload_hash != digest:
            raise GoodsReceiptConflictError("Idempotency-Key was already used with a different payload")
        po = await session.get(PurchaseOrder, existing.purchase_order_id)
        totals = await _po_received_totals(session, workspace_id=workspace_id, po_id=existing.purchase_order_id)
        return GoodsReceiptResult(
            receipt=existing,
            replayed=True,
            purchase_order_status=po.status if po else "unknown",
            total_received={str(k): v for k, v in totals.items()},
        )

    # --- Lock the purchase order and its lines -----------------------------
    po = (
        await session.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.id == po_id, PurchaseOrder.workspace_id == workspace_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if po is None:
        raise GoodsReceiptNotFoundError("purchase order not found")
    if po.status not in _RECEIVABLE_STATES:
        raise GoodsReceiptValidationError(
            f"purchase order in status '{po.status}' cannot receive stock; "
            f"expected one of {sorted(_RECEIVABLE_STATES)}"
        )

    po_items = {
        row.id: row
        for row in (
            await session.execute(
                select(PurchaseOrderItem)
                .where(
                    PurchaseOrderItem.workspace_id == workspace_id,
                    PurchaseOrderItem.purchase_order_id == po_id,
                )
                .with_for_update()
            )
        )
        .scalars()
        .all()
    }
    if not po_items:
        raise GoodsReceiptValidationError("purchase order has no line items")

    received_before = await _received_by_po_item(session, workspace_id=workspace_id, po_item_ids=list(po_items.keys()))

    requested: dict[UUID, int] = {}
    for item in items:
        if item.quantity <= 0:
            raise GoodsReceiptValidationError("receipt quantity must be positive")
        if item.purchase_order_item_id not in po_items:
            raise GoodsReceiptValidationError("receipt item does not belong to this purchase order")
        requested[item.purchase_order_item_id] = requested.get(item.purchase_order_item_id, 0) + int(item.quantity)

    for po_item_id, qty in requested.items():
        po_item = po_items[po_item_id]
        if po_item.product_id is None:
            raise GoodsReceiptValidationError(f"purchase order item {po_item_id} has no product_id; cannot book stock")
        remaining = int(po_item.quantity) - received_before.get(po_item_id, 0)
        if qty > remaining:
            raise GoodsReceiptValidationError(
                f"over-receipt for item {po_item_id}: requested {qty}, remaining {remaining}"
            )

    # --- Create receipt + lines -------------------------------------------
    # The receipt row is inserted with an atomic ON CONFLICT DO NOTHING on
    # (workspace_id, idempotency_key): when two sessions race with the same key
    # and payload, exactly one wins and the loser is treated as a replay of the
    # winner's row instead of surfacing a unique-constraint 500.
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    dialect = session.bind.dialect.name if session.bind is not None else "sqlite"
    insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert

    receipt_id = uuid4()
    received_at = datetime.now(UTC)
    insert_result = await session.execute(
        insert_fn(GoodsReceipt.__table__)
        .values(
            id=receipt_id,
            workspace_id=workspace_id,
            purchase_order_id=po_id,
            receipt_number=f"GR-{received_at.strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}",
            idempotency_key=idempotency_key,
            payload_hash=digest,
            status=GOODS_RECEIPT_STATUS_CONFIRMED,
            received_by=actor_user_id,
            received_at=received_at,
            trace_id=resolved_trace,
            note=note,
            created_at=received_at,
            updated_at=received_at,
        )
        .on_conflict_do_nothing(index_elements=["workspace_id", "idempotency_key"])
    )
    if int(insert_result.rowcount or 0) == 0:
        # Lost the race (or a retry arrived after the winner committed): replay
        # the winner if the payload matches, otherwise report a conflict.
        winner = await _find_receipt_by_key(session, workspace_id=workspace_id, idempotency_key=idempotency_key)
        if winner is None:
            raise GoodsReceiptConflictError("Idempotency-Key is held by a concurrent request; retry the request")
        if winner.payload_hash != digest:
            raise GoodsReceiptConflictError("Idempotency-Key was already used with a different payload")
        winner_po = await session.get(PurchaseOrder, winner.purchase_order_id)
        totals = await _po_received_totals(session, workspace_id=workspace_id, po_id=winner.purchase_order_id)
        return GoodsReceiptResult(
            receipt=winner,
            replayed=True,
            purchase_order_status=winner_po.status if winner_po else "unknown",
            total_received={str(k): v for k, v in totals.items()},
        )

    receipt = await session.get(GoodsReceipt, receipt_id)
    if receipt is None:  # pragma: no cover - defensive
        raise GoodsReceiptValidationError("goods receipt could not be persisted")
    await session.flush()

    for po_item_id, qty in requested.items():
        po_item = po_items[po_item_id]
        session.add(
            GoodsReceiptItem(
                workspace_id=workspace_id,
                goods_receipt_id=receipt.id,
                purchase_order_item_id=po_item_id,
                product_id=po_item.product_id,
                sku=po_item.sku,
                quantity_received=qty,
                location=location,
            )
        )

    # --- Inventory movements + snapshot ------------------------------------
    for po_item_id, qty in requested.items():
        po_item = po_items[po_item_id]
        session.add(
            InventoryMovement(
                workspace_id=workspace_id,
                product_id=po_item.product_id,
                variation_id=None,
                location=location,
                movement_type=MOVEMENT_TYPE_RECEIPT,
                quantity_delta=qty,
                reference_type="goods_receipt",
                reference_id=receipt.id,
                trace_id=resolved_trace,
                metadata_json={"purchase_order_id": str(po_id), "sku": po_item.sku},
            )
        )
        await _apply_snapshot_delta(
            session,
            workspace_id=workspace_id,
            product_id=po_item.product_id,
            location=location,
            delta=qty,
            trace_id=resolved_trace,
        )

    # --- Purchase order status --------------------------------------------
    received_after = await _received_by_po_item(session, workspace_id=workspace_id, po_item_ids=list(po_items.keys()))
    complete = all(received_after.get(item_id, 0) >= int(po_items[item_id].quantity) for item_id in po_items)
    po.status = "received" if complete else "partial_received"
    po.updated_at = datetime.now(UTC)
    if complete:
        po.received_at = datetime.now(UTC)
    await session.flush()

    # --- Audit + outbox, same transaction (no independent commits) --------
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.goods_receipt_confirmed",
        entity_type="goods_receipt",
        entity_id=str(receipt.id),
        payload={
            "purchase_order_id": str(po_id),
            "po_number": po.po_number,
            "location": location,
            "items": [{"po_item_id": str(k), "quantity": v} for k, v in sorted(requested.items(), key=str)],
            "purchase_order_status": po.status,
            "actor_user_id": actor_user_id,
        },
        trace_id=resolved_trace,
        commit=False,
    )
    await outbox_service.enqueue_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.goods_receipt_confirmed",
        aggregate_type="purchase_order",
        aggregate_id=str(po_id),
        payload={
            "goods_receipt_id": str(receipt.id),
            "purchase_order_id": str(po_id),
            "location": location,
            "items": [{"po_item_id": str(k), "quantity": v} for k, v in sorted(requested.items(), key=str)],
            "purchase_order_status": po.status,
        },
        trace_id=resolved_trace,
        correlation_id=resolved_trace,
        commit=False,
    )

    return GoodsReceiptResult(
        receipt=receipt,
        replayed=False,
        purchase_order_status=po.status,
        total_received={str(k): v for k, v in received_after.items()},
    )


async def _apply_snapshot_delta(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    product_id: UUID | None,
    location: str,
    delta: int,
    trace_id: str | None,
) -> None:
    """Atomically add ``delta`` to quantity and recompute available.

    ``SELECT ... FOR UPDATE`` cannot lock a row that does not exist yet, so two
    concurrent **first** receipts for the same (workspace, product, location)
    would both INSERT and one would fail on the unique constraint. This uses an
    upsert keyed on the unique constraint instead: the loser becomes an UPDATE,
    so both deliveries land as exactly one quantity increment each.

    ``reserved`` is never overwritten by an inbound receipt; ``available`` is
    always recomputed as ``quantity - reserved``.
    """
    if product_id is None:
        raise GoodsReceiptValidationError("cannot book stock without a product_id")

    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    table = InventorySnapshot.__table__
    now = datetime.now(UTC)
    dialect = session.bind.dialect.name if session.bind is not None else "sqlite"
    insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert

    stmt = (
        insert_fn(table)
        .values(
            id=uuid4(),
            workspace_id=workspace_id,
            product_id=product_id,
            location=location,
            quantity=delta,
            reserved=0,
            available=delta,
            in_transit=0,
            snapshot_time=now,
            trace_id=trace_id,
        )
        .on_conflict_do_update(
            index_elements=["workspace_id", "product_id", "location"],
            set_={
                "quantity": table.c.quantity + delta,
                "available": (table.c.quantity + delta) - table.c.reserved,
                "snapshot_time": now,
                "trace_id": trace_id,
            },
        )
    )
    await session.execute(stmt)
    await session.flush()


def serialize_result(result: GoodsReceiptResult) -> dict[str, Any]:
    """JSON-safe projection for the API layer."""
    return {
        "goods_receipt_id": str(result.receipt.id),
        "receipt_number": result.receipt.receipt_number,
        "purchase_order_id": str(result.receipt.purchase_order_id),
        "purchase_order_status": result.purchase_order_status,
        "replayed": result.replayed,
        "total_received": result.total_received,
    }
