"""R2-B Goods Receipt tests.

Covers the business rules the R2 directive requires, on the in-memory SQLite
fixture (concurrency and real PG16 lock behaviour live in the separate
``r2-verify-goods-receipt.py`` acceptance script):

- normal receipt increases stock and moves the PO to partial_received
- full receipt moves the PO to received
- multiple partial receipts accumulate
- over-receipt is rejected
- idempotency: same key+payload replays, same key+different payload conflicts
- supplier-direct receipts are refused (never book as owned stock)
- invalid location / missing product_id / non-ordered PO are rejected
- ``reserved`` is preserved when stock arrives (available recomputed)
- workspace isolation
- EventLog and outbox rows are written in the same transaction
- rollback leaves no receipt/movement/snapshot change
- legacy status-only endpoints are closed once the flow is enabled
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.event import EventLog
from app.models.goods_receipt import GoodsReceipt, GoodsReceiptItem, InventoryMovement
from app.models.outbox import OutboxEvent
from app.models.product import Product
from app.models.supply_chain import InventorySnapshot, PurchaseOrder, PurchaseOrderItem
from app.services import goods_receipt_service, supply_chain

WS = DEFAULT_WORKSPACE_ID


async def _seed_po(session, *, qty: int = 10, status: str = "ordered", with_product: bool = True):
    product = Product(
        workspace_id=WS,
        sku=f"SKU-{uuid4().hex[:8]}",
        name="R2-B test product",
        status="active",
    )
    session.add(product)
    await session.flush()

    po = PurchaseOrder(
        workspace_id=WS,
        po_number=f"PO-{uuid4().hex[:8]}",
        status=status,
        currency="USD",
        subtotal=Decimal("100.00"),
        shipping_cost=Decimal("0.00"),
        total=Decimal("100.00"),
    )
    session.add(po)
    await session.flush()

    item = PurchaseOrderItem(
        workspace_id=WS,
        purchase_order_id=po.id,
        product_id=product.id if with_product else None,
        sku=product.sku,
        name=product.name,
        quantity=qty,
        unit_cost=Decimal("10.00"),
        line_total=Decimal("100.00"),
    )
    session.add(item)
    await session.commit()
    return po, item, product


def _items(item, qty: int):
    return [goods_receipt_service.ReceiptItemInput(purchase_order_item_id=item.id, quantity=qty)]


async def _receipt(session, po, item, qty, *, key=None, location="cn", ownership="nuotao_owned"):
    return await goods_receipt_service.create_goods_receipt(
        session,
        workspace_id=WS,
        po_id=po.id,
        items=_items(item, qty),
        location=location,
        idempotency_key=key or f"key-{uuid4().hex}",
        actor_user_id="user-1",
        stock_ownership=ownership,
    )


async def _snapshot(session, product_id, location="cn"):
    return (
        await session.execute(
            select(InventorySnapshot).where(
                InventorySnapshot.workspace_id == WS,
                InventorySnapshot.product_id == product_id,
                InventorySnapshot.location == location,
            )
        )
    ).scalar_one_or_none()


async def test_receipt_increases_stock_and_sets_partial(db_session):
    po, item, product = await _seed_po(db_session, qty=10)
    result = await _receipt(db_session, po, item, 4)
    await db_session.commit()

    assert result.replayed is False
    assert result.purchase_order_status == "partial_received"
    snap = await _snapshot(db_session, product.id)
    assert snap is not None and snap.quantity == 4 and snap.available == 4 and snap.reserved == 0

    movements = (await db_session.execute(select(InventoryMovement))).scalars().all()
    assert len(movements) == 1
    assert movements[0].quantity_delta == 4
    assert movements[0].movement_type == "receipt"
    assert movements[0].reference_id == result.receipt.id


async def test_full_receipt_sets_received(db_session):
    po, item, product = await _seed_po(db_session, qty=5)
    result = await _receipt(db_session, po, item, 5)
    await db_session.commit()
    assert result.purchase_order_status == "received"
    refreshed = await db_session.get(PurchaseOrder, po.id)
    assert refreshed.status == "received" and refreshed.received_at is not None
    snap = await _snapshot(db_session, product.id)
    assert snap.quantity == 5


async def test_multiple_partial_receipts_accumulate(db_session):
    po, item, product = await _seed_po(db_session, qty=10)
    await _receipt(db_session, po, item, 3)
    await db_session.commit()
    await _receipt(db_session, po, item, 4)
    await db_session.commit()
    result = await _receipt(db_session, po, item, 3)
    await db_session.commit()

    assert result.purchase_order_status == "received"
    snap = await _snapshot(db_session, product.id)
    assert snap.quantity == 10
    count = (await db_session.execute(select(func.count()).select_from(InventoryMovement))).scalar_one()
    assert count == 3


async def test_over_receipt_rejected(db_session):
    po, item, _ = await _seed_po(db_session, qty=5)
    await _receipt(db_session, po, item, 4)
    await db_session.commit()
    with pytest.raises(goods_receipt_service.GoodsReceiptValidationError):
        await _receipt(db_session, po, item, 2)
    await db_session.rollback()
    snap_count = (await db_session.execute(select(func.count()).select_from(InventoryMovement))).scalar_one()
    assert snap_count == 1


async def test_idempotent_replay_returns_original(db_session):
    po, item, _ = await _seed_po(db_session, qty=10)
    key = "replay-key-1"
    first = await _receipt(db_session, po, item, 2, key=key)
    await db_session.commit()
    second = await _receipt(db_session, po, item, 2, key=key)
    await db_session.commit()

    assert second.replayed is True
    assert second.receipt.id == first.receipt.id
    receipts = (await db_session.execute(select(func.count()).select_from(GoodsReceipt))).scalar_one()
    assert receipts == 1
    movements = (await db_session.execute(select(func.count()).select_from(InventoryMovement))).scalar_one()
    assert movements == 1


async def test_same_key_different_payload_conflicts(db_session):
    po, item, _ = await _seed_po(db_session, qty=10)
    key = "conflict-key"
    await _receipt(db_session, po, item, 2, key=key)
    await db_session.commit()
    with pytest.raises(goods_receipt_service.GoodsReceiptConflictError):
        await _receipt(db_session, po, item, 3, key=key)
    await db_session.rollback()


async def test_supplier_direct_rejected(db_session):
    po, item, _ = await _seed_po(db_session, qty=10)
    with pytest.raises(goods_receipt_service.GoodsReceiptValidationError):
        await _receipt(db_session, po, item, 2, ownership="supplier_direct")
    await db_session.rollback()
    assert await _snapshot(db_session, item.product_id) is None


async def test_invalid_location_rejected(db_session):
    po, item, _ = await _seed_po(db_session, qty=10)
    with pytest.raises(goods_receipt_service.GoodsReceiptValidationError):
        await _receipt(db_session, po, item, 2, location="mars")
    await db_session.rollback()


async def test_po_without_product_rejected(db_session):
    po, item, _ = await _seed_po(db_session, qty=10, with_product=False)
    with pytest.raises(goods_receipt_service.GoodsReceiptValidationError):
        await _receipt(db_session, po, item, 2)
    await db_session.rollback()


async def test_non_ordered_po_rejected(db_session):
    po, item, _ = await _seed_po(db_session, qty=10, status="draft")
    with pytest.raises(goods_receipt_service.GoodsReceiptValidationError):
        await _receipt(db_session, po, item, 2)
    await db_session.rollback()


async def test_reserved_preserved(db_session):
    po, item, product = await _seed_po(db_session, qty=10)
    db_session.add(
        InventorySnapshot(
            workspace_id=WS,
            product_id=product.id,
            location="cn",
            quantity=2,
            reserved=2,
            available=0,
            in_transit=0,
        )
    )
    await db_session.commit()

    await _receipt(db_session, po, item, 3)
    await db_session.commit()
    snap = await _snapshot(db_session, product.id)
    assert snap.quantity == 5
    assert snap.reserved == 2
    assert snap.available == 3


async def test_workspace_isolation(db_session):
    po, item, _ = await _seed_po(db_session, qty=10)
    other_ws = uuid4()
    with pytest.raises(goods_receipt_service.GoodsReceiptNotFoundError):
        await goods_receipt_service.create_goods_receipt(
            db_session,
            workspace_id=other_ws,
            po_id=po.id,
            items=_items(item, 2),
            location="cn",
            idempotency_key="ws-iso",
        )
    await db_session.rollback()


async def test_eventlog_and_outbox_written_in_same_transaction(db_session):
    po, item, _ = await _seed_po(db_session, qty=10)
    result = await _receipt(db_session, po, item, 2)
    await db_session.commit()

    events = (await db_session.execute(select(EventLog))).scalars().all()
    outbox = (await db_session.execute(select(OutboxEvent))).scalars().all()
    assert any(e.event_type == "supply.goods_receipt_confirmed" for e in events)
    assert len(outbox) == 1
    assert outbox[0].aggregate_id == str(po.id)
    assert outbox[0].status == "pending"
    assert result.receipt.id is not None


async def test_rollback_leaves_no_partial_state(db_session):
    po, item, product = await _seed_po(db_session, qty=10)
    po_id = po.id
    product_id = product.id
    await _receipt(db_session, po, item, 4)
    await db_session.rollback()
    db_session.expire_all()

    assert (await db_session.execute(select(func.count()).select_from(GoodsReceipt))).scalar_one() == 0
    assert (await db_session.execute(select(func.count()).select_from(GoodsReceiptItem))).scalar_one() == 0
    assert (await db_session.execute(select(func.count()).select_from(InventoryMovement))).scalar_one() == 0
    assert await _snapshot(db_session, product_id) is None
    refreshed = (await db_session.execute(select(PurchaseOrder).where(PurchaseOrder.id == po_id))).scalar_one()
    assert refreshed.status == "ordered"


async def test_legacy_status_only_paths_closed_when_enabled(db_session):
    po, _item, _ = await _seed_po(db_session, qty=10)
    get_settings().goods_receipt_inventory_enabled = True
    try:
        with pytest.raises(supply_chain.SupplyChainError):
            await supply_chain.partial_receive_purchase_order(
                db_session, workspace_id=WS, po_id=po.id, caller_user_id="admin"
            )
        with pytest.raises(supply_chain.SupplyChainError):
            await supply_chain.receive_purchase_order(db_session, workspace_id=WS, po_id=po.id, caller_user_id="admin")
    finally:
        get_settings().goods_receipt_inventory_enabled = False
        await db_session.rollback()


async def _seed_admin(session) -> str:
    """Seed an active admin user (procurement actions verify a real operator)."""
    import hashlib

    from app.models.user import User

    suffix = uuid4().hex[:8]
    admin = User(
        id=uuid4(),
        username=f"admin-{suffix}",
        email=f"admin-{suffix}@example.com",
        hashed_password=hashlib.sha256(b"x").hexdigest(),
        role="admin",
        is_active=True,
    )
    session.add(admin)
    await session.commit()
    return str(admin.id)


async def test_legacy_paths_still_work_when_disabled(db_session):
    po, _item, _ = await _seed_po(db_session, qty=10)
    admin_id = await _seed_admin(db_session)
    assert get_settings().goods_receipt_inventory_enabled is False
    result = await supply_chain.partial_receive_purchase_order(
        db_session, workspace_id=WS, po_id=po.id, caller_user_id=admin_id
    )
    await db_session.commit()
    assert result.status == "partial_received"


async def test_duplicate_po_item_in_payload_is_aggregated(db_session):
    """A repeated PO item id is summed once, not booked line by line."""
    po, item, product = await _seed_po(db_session, qty=5)
    result = await goods_receipt_service.create_goods_receipt(
        db_session,
        workspace_id=WS,
        po_id=po.id,
        items=[
            goods_receipt_service.ReceiptItemInput(purchase_order_item_id=item.id, quantity=2),
            goods_receipt_service.ReceiptItemInput(purchase_order_item_id=item.id, quantity=2),
        ],
        location="cn",
        idempotency_key=f"dup-{uuid4().hex}",
    )
    await db_session.commit()

    snap = await _snapshot(db_session, product.id)
    assert snap.quantity == 4
    movements = (await db_session.execute(select(InventoryMovement))).scalars().all()
    assert len(movements) == 1
    assert movements[0].quantity_delta == 4
    assert result.purchase_order_status == "partial_received"


async def test_duplicate_po_item_over_receipt_rejected(db_session):
    """Aggregation happens before the over-receipt check (3 + 3 > 5)."""
    po, item, _ = await _seed_po(db_session, qty=5)
    with pytest.raises(goods_receipt_service.GoodsReceiptValidationError):
        await goods_receipt_service.create_goods_receipt(
            db_session,
            workspace_id=WS,
            po_id=po.id,
            items=[
                goods_receipt_service.ReceiptItemInput(purchase_order_item_id=item.id, quantity=3),
                goods_receipt_service.ReceiptItemInput(purchase_order_item_id=item.id, quantity=3),
            ],
            location="cn",
            idempotency_key=f"dup-over-{uuid4().hex}",
        )
    await db_session.rollback()
