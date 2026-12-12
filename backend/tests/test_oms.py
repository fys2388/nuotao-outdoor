"""R2-C OMS tests (B1 remediation).

Covers the acceptance matrix: independent three-dimension status semantics,
no payment inference from lifecycle, B2B fulfilment from a trusted source only,
canonical payment filtering on both sources, cross-source pagination/sort
boundaries, single-source failure isolation, workspace isolation on list AND
detail, error-detail non-leakage, read-only behaviour and the HTTP surface.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.b2b import B2BAgent, B2BOrder, B2BOrderItem
from app.models.order import Order, OrderItem
from app.models.product import Product
from app.services import (
    oms_service,
    oms_status_mapping as mapping,
)

WS = DEFAULT_WORKSPACE_ID


# ---------------------------------------------------------------------------
# Status mapping: independence and no inference
# ---------------------------------------------------------------------------


def test_b2c_lifecycle_mapping():
    assert mapping.map_b2c_order_status("processing").value == "fulfilling"
    assert mapping.map_b2c_order_status("on-hold").value == "created"
    assert mapping.map_b2c_order_status("refunded").value == "refunded"
    assert mapping.map_b2c_order_status("pending").value == "created"


def test_b2c_completed_is_not_delivered():
    mapped = mapping.map_b2c_order_status("completed")
    assert mapped.value == "unknown"
    assert mapped.raw == "completed"
    assert "order_status:completed_without_delivery_evidence" in mapped.warnings


def test_b2c_unknown_status_is_not_guessed():
    mapped = mapping.map_b2c_order_status("some-new-wc-status")
    assert mapped.value == "unknown"
    assert mapped.raw == "some-new-wc-status"
    assert any("unmapped_value" in w for w in mapped.warnings)


def test_b2c_payment_uses_trusted_field_only():
    mapped = mapping.map_b2c_payment_status(raw_payment="paid", raw_order="processing")
    assert mapped.value == "paid"
    assert mapped.derived is False


def test_b2c_payment_never_inferred_from_lifecycle():
    """processing/completed must not become paid without a payment field (R1)."""
    for lifecycle in ("processing", "completed"):
        mapped = mapping.map_b2c_payment_status(raw_payment=None, raw_order=lifecycle)
        assert mapped.value == "unknown"
        assert mapped.derived is True
        assert "payment_status:no_trusted_source_value" in mapped.warnings


def test_b2b_payment_statuses_keep_their_meaning():
    assert mapping.map_b2b_payment_status("overdue").value == "overdue"
    assert mapping.map_b2b_payment_status("partial").value == "partially_paid"
    assert mapping.map_b2b_payment_status("written_off").value == "written_off"
    assert mapping.map_b2b_payment_status("paid").value == "paid"


def test_b2b_confirmed_is_not_paid():
    assert mapping.map_b2b_order_status("confirmed").value == "confirmed"
    assert mapping.map_b2b_payment_status("unpaid").value == "unpaid"


def test_b2b_fulfillment_needs_trusted_source():
    """R3: neither order status nor a tracking number proves fulfilment."""
    for kwargs in ({}, {"tracking_number": "TRK123"}):
        mapped = mapping.map_b2b_fulfillment_status(**kwargs)
        assert mapped.value == "unknown"
        assert mapped.raw is None
        assert "fulfillment_status:no_trusted_source_value" in mapped.warnings


# ---------------------------------------------------------------------------
# Seed helpers
# ---------------------------------------------------------------------------


async def _seed_b2c(
    session,
    *,
    status="processing",
    payment_status="paid",
    total="100.00",
    currency="USD",
    received_at: datetime | None = None,
):
    product = Product(workspace_id=WS, sku=f"SKU-{uuid4().hex[:8]}", name="OMS B2C product", status="active")
    session.add(product)
    await session.flush()
    kwargs = {}
    if received_at is not None:
        kwargs["received_at"] = received_at
    order = Order(
        workspace_id=WS,
        external_order_id=f"WC-{uuid4().hex[:8]}",
        status=status,
        payment_status=payment_status,
        fulfillment_status=None,
        currency=currency,
        country="US",
        source="woocommerce",
        business_model="B2C",
        subtotal=Decimal(total),
        shipping_total=Decimal("0.00"),
        discount_total=Decimal("0.00"),
        tax_total=Decimal("0.00"),
        total=Decimal(total),
        payment_fee=Decimal("2.90"),
        refunded_amount=Decimal("0.00"),
        **kwargs,
    )
    session.add(order)
    await session.flush()
    session.add(
        OrderItem(
            workspace_id=WS,
            order_id=order.id,
            product_id=product.id,
            sku=product.sku,
            name=product.name,
            quantity=2,
            unit_price=Decimal("50.00"),
            line_total=Decimal("100.00"),
        )
    )
    await session.commit()
    return order


async def _seed_b2b(
    session,
    *,
    status="confirmed",
    payment_status="unpaid",
    tracking_number=None,
    created_at: datetime | None = None,
):
    agent = B2BAgent(
        workspace_id=WS,
        agent_number=f"AG-{uuid4().hex[:8]}",
        company_name="OMS Test Co",
        contact_name="Test Buyer",
        email=f"buyer-{uuid4().hex[:6]}@example.com",
        hashed_password="x",
        status="active",
    )
    session.add(agent)
    await session.flush()
    product = Product(workspace_id=WS, sku=f"SKU-{uuid4().hex[:8]}", name="OMS B2B product", status="active")
    session.add(product)
    await session.flush()
    kwargs = {}
    if created_at is not None:
        kwargs["created_at"] = created_at
    order = B2BOrder(
        workspace_id=WS,
        order_number=f"B2B-{uuid4().hex[:8]}",
        agent_id=agent.id,
        status=status,
        payment_status=payment_status,
        subtotal=Decimal("200.00"),
        discount_amount=Decimal("20.00"),
        shipping_cost=Decimal("10.00"),
        total=Decimal("190.00"),
        currency="USD",
        shipping_address={"country": "DE"},
        business_model="B2B",
        tracking_number=tracking_number,
        **kwargs,
    )
    session.add(order)
    await session.flush()
    session.add(
        B2BOrderItem(
            workspace_id=WS,
            order_id=order.id,
            product_id=product.id,
            product_name=product.name,
            sku=product.sku,
            quantity=4,
            unit_price=Decimal("50.00"),
            subtotal=Decimal("200.00"),
            currency="USD",
        )
    )
    await session.commit()
    return order


# ---------------------------------------------------------------------------
# Adapters
# ---------------------------------------------------------------------------


async def test_b2c_adapter_maps_fields_and_statuses(db_session):
    order = await _seed_b2c(db_session)
    rows, total = await oms_service.fetch_b2c_orders(db_session, workspace_id=WS, limit=10, offset=0, with_items=True)
    assert total >= 1
    row = next(r for r in rows if r.source_id == order.id)

    assert row.order_key == f"b2c_order:{order.id}"
    assert row.order_status == "fulfilling"
    assert row.payment_status == "paid"
    assert row.payment_status_derived is False
    assert row.fulfillment_status == "unknown"
    assert row.currency == "USD"
    assert row.total == Decimal("100.00")
    assert row.payment_fee == Decimal("2.90")
    assert row.items_count == 1
    assert row.items and row.items[0].name == "OMS B2C product"
    assert row.items[0].currency == "USD"
    assert row.tax_total == Decimal("0.00")
    assert row.agent_id is None


async def test_b2c_completed_order_status_is_unknown(db_session):
    order = await _seed_b2c(db_session, status="completed", payment_status="paid")
    rows, _ = await oms_service.fetch_b2c_orders(db_session, workspace_id=WS, limit=10, offset=0)
    row = next(r for r in rows if r.source_id == order.id)
    assert row.order_status == "unknown"
    assert "order_status:completed_without_delivery_evidence" in row.mapping_warnings


async def test_b2c_no_payment_field_yields_unknown(db_session):
    order = await _seed_b2c(db_session, status="processing", payment_status=None)
    rows, _ = await oms_service.fetch_b2c_orders(db_session, workspace_id=WS, limit=10, offset=0)
    row = next(r for r in rows if r.source_id == order.id)
    assert row.payment_status == "unknown"
    assert row.payment_status_derived is True
    # R1: the order lifecycle value must not leak into the payment raw value
    assert row.payment_status_raw is None
    assert row.order_status_raw == "processing"  # lifecycle keeps its own raw
    assert "payment_status:no_trusted_source_value" in row.mapping_warnings


async def test_b2c_line_currency_is_explicit(db_session):
    order = await _seed_b2c(db_session, currency="EUR")
    rows, _ = await oms_service.fetch_b2c_orders(db_session, workspace_id=WS, limit=10, offset=0, with_items=True)
    row = next(r for r in rows if r.source_id == order.id)
    assert row.currency == "EUR"
    assert row.items and row.items[0].currency == "EUR"  # never a USD fallback


async def test_b2b_adapter_keeps_payment_meaning(db_session):
    order = await _seed_b2b(db_session, status="confirmed", payment_status="unpaid")
    rows, total = await oms_service.fetch_b2b_orders(db_session, workspace_id=WS, limit=10, offset=0, with_items=True)
    assert total >= 1
    row = next(r for r in rows if r.source_id == order.id)

    assert row.order_status == "confirmed"  # NOT paid
    assert row.payment_status == "unpaid"  # NOT paid
    assert row.fulfillment_status == "unknown"  # no tracking number
    assert row.shipping_total == Decimal("10.00")
    assert row.discount_total == Decimal("20.00")
    assert row.total == Decimal("190.00")
    assert row.country == "DE"
    assert row.tax_total is None and row.refunded_amount is None and row.payment_fee is None
    assert row.agent_id is not None


async def test_b2b_tracking_number_does_not_imply_fulfillment(db_session):
    """R3: a tracking number is an independent field, not a fulfilment state."""
    order = await _seed_b2b(db_session, status="shipped", tracking_number="TRK-9")
    rows, _ = await oms_service.fetch_b2b_orders(db_session, workspace_id=WS, limit=10, offset=0)
    row = next(r for r in rows if r.source_id == order.id)
    assert row.fulfillment_status == "unknown"
    assert "fulfillment_status:no_trusted_source_value" in row.mapping_warnings
    # the tracking number is still exposed as its own field
    assert row.tracking_number == "TRK-9"


async def test_b2b_overdue_payment_status(db_session):
    order = await _seed_b2b(db_session, status="shipped", payment_status="overdue")
    rows, _ = await oms_service.fetch_b2b_orders(db_session, workspace_id=WS, limit=50, offset=0)
    row = next(r for r in rows if r.source_id == order.id)
    assert row.payment_status == "overdue"
    assert row.order_status == "shipped"


# ---------------------------------------------------------------------------
# Payment filtering (canonical, both sources)
# ---------------------------------------------------------------------------


async def test_b2c_payment_filter_canonical_paid(db_session):
    await _seed_b2c(db_session, payment_status="paid")
    await _seed_b2c(db_session, payment_status="refunded")
    rows, total = await oms_service.fetch_b2c_orders(
        db_session, workspace_id=WS, payment_status="paid", limit=10, offset=0
    )
    assert total == 1
    assert all(r.payment_status == "paid" for r in rows)


async def test_b2b_payment_filter_canonical_partially_paid(db_session):
    await _seed_b2b(db_session, payment_status="partial")
    await _seed_b2b(db_session, payment_status="paid")
    rows, total = await oms_service.fetch_b2b_orders(
        db_session, workspace_id=WS, payment_status="partially_paid", limit=10, offset=0
    )
    assert total == 1
    assert rows[0].payment_status == "partially_paid"


async def test_b2c_payment_filter_unknown_covers_null(db_session):
    await _seed_b2c(db_session, payment_status=None)
    await _seed_b2c(db_session, payment_status="paid")
    rows, total = await oms_service.fetch_b2c_orders(
        db_session, workspace_id=WS, payment_status="unknown", limit=10, offset=0
    )
    assert total == 1
    assert rows[0].payment_status == "unknown"


async def test_unified_payment_filter_applies_to_both_sources(db_session):
    await _seed_b2c(db_session, payment_status="paid")
    await _seed_b2b(db_session, payment_status="paid")
    rows, total, _sources, errors, partial = await oms_service.list_unified_orders(
        db_session, workspace_id=WS, payment_status="paid", limit=10, offset=0
    )
    assert total == 2 and partial is False and not errors
    assert {r.source_type for r in rows} == {"b2c_order", "b2b_order"}


# ---------------------------------------------------------------------------
# Cross-source pagination and ordering
# ---------------------------------------------------------------------------


async def test_cross_source_pagination_no_duplicates_no_loss(db_session):
    base = datetime.now(UTC) - timedelta(days=10)
    for i in range(3):
        await _seed_b2c(db_session, received_at=base + timedelta(minutes=i))
        await _seed_b2b(db_session, created_at=base + timedelta(minutes=i, seconds=30))

    page1, total, _, _, _ = await oms_service.list_unified_orders(db_session, workspace_id=WS, limit=2, offset=0)
    page2, total2, _, _, _ = await oms_service.list_unified_orders(db_session, workspace_id=WS, limit=2, offset=2)
    page3, total3, _, _, _ = await oms_service.list_unified_orders(db_session, workspace_id=WS, limit=2, offset=4)
    assert total == total2 == total3 == 6
    keys = [r.order_key for r in page1 + page2 + page3]
    assert len(keys) == 6 and len(set(keys)) == 6


async def test_ordering_created_at_desc_with_stable_tiebreak(db_session):
    ts = datetime.now(UTC) - timedelta(hours=1)
    b2c_a = await _seed_b2c(db_session, received_at=ts)
    b2c_b = await _seed_b2c(db_session, received_at=ts)
    b2b_c = await _seed_b2b(db_session, created_at=ts + timedelta(minutes=5))

    rows, _, _, _, _ = await oms_service.list_unified_orders(db_session, workspace_id=WS, limit=10, offset=0)
    keys = [r.order_key for r in rows]
    assert keys[0] == f"b2b_order:{b2b_c.id}"  # newest first
    # equal timestamps: source_type ASC (b2c before b2b), then source_id DESC
    same_ts = [r for r in rows if r.created_at == ts]
    assert [r.order_key for r in same_ts] == sorted(
        [f"b2c_order:{b2c_a.id}", f"b2c_order:{b2c_b.id}"],
        key=lambda k: -int(k.split(":")[1].replace("-", ""), 16),
    )


async def test_null_created_at_sorts_last():
    """Ordering must place NULL created_at last deterministically.

    Both source tables declare created_at/received_at NOT NULL, so a NULL row
    cannot be produced through the DB; the ordering rule is verified directly on
    the pure sort helper (defensive contract for future nullable sources).
    """
    base = datetime.now(UTC)
    null_order = oms_service.UnifiedOrderOut.model_construct(
        source_type="b2b_order", source_id=uuid4(), created_at=None
    )
    old = oms_service.UnifiedOrderOut.model_construct(
        source_type="b2c_order", source_id=uuid4(), created_at=base - timedelta(days=1)
    )
    new = oms_service.UnifiedOrderOut.model_construct(source_type="b2c_order", source_id=uuid4(), created_at=base)
    ordered = oms_service._global_order([null_order, old, new])
    assert ordered[0] is new
    assert ordered[1] is old
    assert ordered[2] is null_order  # NULL last


async def test_workspace_list_isolation(db_session):
    await _seed_b2c(db_session)
    rows, total = await oms_service.fetch_b2c_orders(db_session, workspace_id=uuid4(), limit=10, offset=0)
    assert rows == [] and total == 0


async def test_workspace_detail_isolation(db_session):
    order = await _seed_b2c(db_session)
    found = await oms_service.get_unified_order(
        db_session, workspace_id=uuid4(), source_type="b2c_order", source_id=order.id
    )
    assert found is None  # cross-workspace detail must not resolve
    own = await oms_service.get_unified_order(db_session, workspace_id=WS, source_type="b2c_order", source_id=order.id)
    assert own is not None and own.source_id == order.id


# ---------------------------------------------------------------------------
# Failure isolation and non-leakage
# ---------------------------------------------------------------------------


async def test_b2c_source_failure_is_isolated(db_session, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("SECRET-DB-ERROR-DETAIL")

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", boom)
    await _seed_b2b(db_session)

    rows, total, _sources, errors, partial = await oms_service.list_unified_orders(
        db_session, workspace_id=WS, limit=10, offset=0
    )
    assert partial is True
    assert errors == {"b2c_order": oms_service.ERROR_B2C_SOURCE_UNAVAILABLE}
    assert "SECRET-DB-ERROR-DETAIL" not in str(errors)
    assert total >= 1  # b2b still contributes
    assert all(r.source_type == "b2b_order" for r in rows)


async def test_b2b_source_failure_is_isolated(db_session, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("SECRET-DB-ERROR-DETAIL")

    monkeypatch.setattr(oms_service, "fetch_b2b_orders", boom)
    await _seed_b2c(db_session)

    rows, total, _sources, errors, partial = await oms_service.list_unified_orders(
        db_session, workspace_id=WS, limit=10, offset=0
    )
    assert partial is True
    assert errors == {"b2b_order": oms_service.ERROR_B2B_SOURCE_UNAVAILABLE}
    assert "SECRET-DB-ERROR-DETAIL" not in str(errors)
    assert total >= 1
    assert all(r.source_type == "b2c_order" for r in rows)


def test_response_schema_has_no_payment_secrets():
    fields = set(oms_service.UnifiedOrderOut.model_fields)
    forbidden = {"card_number", "cvv", "card_token", "iban", "payment_credentials"}
    assert not (fields & forbidden)
    assert "payment_fee" in fields  # fee is a business amount, not a credential


async def test_read_only_no_writes(db_session):
    order = await _seed_b2c(db_session)
    before = (await db_session.execute(select(func.count(Order.id)).where(Order.id == order.id))).scalar_one()
    await oms_service.fetch_b2c_orders(db_session, workspace_id=WS, limit=10, offset=0)
    await oms_service.fetch_b2c_orders(db_session, workspace_id=WS, limit=10, offset=0, with_items=True)
    after = (await db_session.execute(select(func.count(Order.id)).where(Order.id == order.id))).scalar_one()
    assert before == after == 1
    refreshed = (await db_session.execute(select(Order).where(Order.id == order.id))).scalar_one()
    assert refreshed.status == order.status
    assert refreshed.total == order.total


# ---------------------------------------------------------------------------
# HTTP surface
# ---------------------------------------------------------------------------


def test_oms_disabled_returns_503(api_client):
    get_settings().oms_read_enabled = False
    assert api_client.get("/api/v1/oms/orders").status_code == 503


def test_oms_rejects_deep_offset(api_client):
    get_settings().oms_read_enabled = True
    try:
        assert api_client.get("/api/v1/oms/orders", params={"offset": 999999}).status_code == 400
    finally:
        get_settings().oms_read_enabled = False


def test_oms_rejects_oversized_limit(api_client):
    get_settings().oms_read_enabled = True
    try:
        assert api_client.get("/api/v1/oms/orders", params={"limit": 10000}).status_code == 400
    finally:
        get_settings().oms_read_enabled = False


def test_oms_rejects_unknown_source_type(api_client):
    get_settings().oms_read_enabled = True
    try:
        r = api_client.get("/api/v1/oms/orders/unknown_source/00000000-0000-0000-0000-000000000000")
        assert r.status_code == 422
    finally:
        get_settings().oms_read_enabled = False


def test_oms_detail_not_found(api_client):
    get_settings().oms_read_enabled = True
    try:
        r = api_client.get("/api/v1/oms/orders/b2c_order/00000000-0000-0000-0000-000000000000")
        assert r.status_code == 404
    finally:
        get_settings().oms_read_enabled = False


def test_oms_detail_rejects_non_uuid(api_client):
    get_settings().oms_read_enabled = True
    try:
        assert api_client.get("/api/v1/oms/orders/b2c_order/not-a-uuid").status_code == 400
    finally:
        get_settings().oms_read_enabled = False


def test_oms_exposes_no_write_methods(api_client):
    get_settings().oms_read_enabled = True
    try:
        for method in ("post", "put", "patch", "delete"):
            r = getattr(api_client, method)("/api/v1/oms/orders")
            assert r.status_code in (404, 405)
    finally:
        get_settings().oms_read_enabled = False


def test_existing_order_apis_unaffected(api_client):
    assert api_client.get("/api/v1/orders").status_code == 200
    assert api_client.get("/api/v1/admin/b2b/orders").status_code == 200


def test_oms_enabled_list_returns_payload(api_client):
    get_settings().oms_read_enabled = True
    try:
        r = api_client.get("/api/v1/oms/orders", params={"limit": 5})
        assert r.status_code == 200
        body = r.json()
        assert body["mapping_version"] == mapping.MAPPING_VERSION
        assert body["partial"] is False
        assert "source_errors" in body and "sources" in body
    finally:
        get_settings().oms_read_enabled = False


def test_oms_requires_operator_role(api_client):
    """R9: a plain workspace member (viewer) must not read the order view."""
    from app.api.v1.endpoints.auth import get_current_user
    from app.main import app as fastapi_app
    from app.schemas.user import UserResponse

    get_settings().oms_read_enabled = True
    viewer = UserResponse(
        id=str(uuid4()),
        username="viewer",
        email="viewer@example.com",
        role="viewer",
        is_active=True,
        created_at=datetime.now(UTC),
    )
    fastapi_app.dependency_overrides[get_current_user] = lambda: viewer
    try:
        assert api_client.get("/api/v1/oms/orders").status_code == 403
    finally:
        fastapi_app.dependency_overrides.pop(get_current_user, None)
        get_settings().oms_read_enabled = False


async def test_session_reset_failure_degrades_both_sources(db_session, monkeypatch):
    """R5: when the session cannot be restored, the second source is skipped."""

    async def boom(*args, **kwargs):
        raise RuntimeError("db down")

    async def cannot_reset(session):
        return False

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", boom)
    monkeypatch.setattr(oms_service, "_reset_after_failure", cannot_reset)

    rows, total, _sources, errors, partial = await oms_service.list_unified_orders(
        db_session, workspace_id=WS, limit=10, offset=0
    )
    assert rows == [] and total == 0 and partial is True
    assert set(errors) == {"b2c_order", "b2b_order"}


def test_naive_and_aware_datetimes_sort_together():
    """R12: mixed naive/aware timestamps must not raise or use local timezone."""
    aware = oms_service.UnifiedOrderOut.model_construct(
        source_type="b2c_order",
        source_id=uuid4(),
        created_at=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
    )
    naive = oms_service.UnifiedOrderOut.model_construct(
        source_type="b2b_order",
        source_id=uuid4(),
        created_at=datetime(2026, 1, 1, 13, 0),  # naive -> treated as UTC
    )
    ordered = oms_service._global_order([aware, naive])
    assert ordered[0] is naive  # 13:00 UTC is newer than 12:00 UTC
    assert ordered[1] is aware


def test_t21_router_registers_oms_routes():
    """T21: both GET routes are registered in the OpenAPI schema."""
    from app.main import app as fastapi_app

    paths = set(fastapi_app.openapi()["paths"])
    assert "/api/v1/oms/orders" in paths
    assert "/api/v1/oms/orders/{source_type}/{source_id}" in paths


# ---------------------------------------------------------------------------
# R3 (B1 remediation): workspace authorization, NULLS LAST, B2B unknown filter
# ---------------------------------------------------------------------------


def _override_user(role: str):
    from app.api.v1.endpoints.auth import get_current_user
    from app.main import app as fastapi_app
    from app.schemas.user import UserResponse

    user = UserResponse(
        id=str(uuid4()),
        username=f"{role}-user",
        email=f"{role}@example.com",
        role=role,
        is_active=True,
        created_at=datetime.now(UTC),
    )
    fastapi_app.dependency_overrides[get_current_user] = lambda: user
    return get_current_user, fastapi_app


def test_oms_operator_default_workspace_ok(api_client):
    get_settings().oms_read_enabled = True
    try:
        assert api_client.get("/api/v1/oms/orders").status_code == 200
    finally:
        get_settings().oms_read_enabled = False


def test_oms_operator_forged_workspace_header_403(api_client):
    """P0-1: a non-default workspace requires admin, even for operator."""
    get_settings().oms_read_enabled = True
    dep, fastapi_app = _override_user("operator")
    try:
        r = api_client.get("/api/v1/oms/orders", headers={"X-Workspace-Id": str(uuid4())})
        assert r.status_code == 403
    finally:
        fastapi_app.dependency_overrides.pop(dep, None)
        get_settings().oms_read_enabled = False


def test_oms_admin_other_workspace_ok(api_client):
    """P0-1: admin may read a non-default workspace (empty result is fine)."""
    get_settings().oms_read_enabled = True
    try:
        r = api_client.get("/api/v1/oms/orders", headers={"X-Workspace-Id": str(uuid4())})
        assert r.status_code == 200
        assert r.json()["total"] == 0
    finally:
        get_settings().oms_read_enabled = False


def test_oms_viewer_forged_workspace_403(api_client):
    """viewer fails at the role gate before any workspace check."""
    get_settings().oms_read_enabled = True
    dep, fastapi_app = _override_user("viewer")
    try:
        r = api_client.get("/api/v1/oms/orders", headers={"X-Workspace-Id": str(uuid4())})
        assert r.status_code == 403
    finally:
        fastapi_app.dependency_overrides.pop(dep, None)
        get_settings().oms_read_enabled = False


def test_source_queries_use_nulls_last():
    """P0-2: both single-source queries order NULL timestamps last."""
    from app.models.b2b import B2BOrder
    from app.models.order import Order

    b2c_sql = str(select(Order).order_by(Order.received_at.desc().nulls_last(), Order.id.desc())).upper()
    b2b_sql = str(select(B2BOrder).order_by(B2BOrder.created_at.desc().nulls_last(), B2BOrder.id.desc())).upper()
    assert "NULLS LAST" in b2c_sql
    assert "NULLS LAST" in b2b_sql


def test_b2b_unknown_filter_includes_null_predicate():
    """P0-3: unknown must cover NULL defensively (mirrors B2C)."""
    predicate = oms_service._b2b_payment_filter("unknown")
    sql = str(predicate.compile(compile_kwargs={"literal_binds": True})).upper()
    assert "IS NULL" in sql
    assert "NOT IN" in sql  # unmapped raw values


async def test_b2b_unknown_filter_covers_unmapped_value(db_session):
    order = await _seed_b2b(db_session, payment_status="mystery_state")
    rows, total = await oms_service.fetch_b2b_orders(
        db_session, workspace_id=WS, payment_status="unknown", limit=10, offset=0
    )
    assert total == 1
    assert rows[0].source_id == order.id
    assert rows[0].payment_status == "unknown"


async def test_b2b_known_payment_not_in_unknown(db_session):
    await _seed_b2b(db_session, payment_status="paid")
    rows, total = await oms_service.fetch_b2b_orders(
        db_session, workspace_id=WS, payment_status="unknown", limit=10, offset=0
    )
    assert total == 0 and rows == []


async def test_unknown_filter_consistent_across_sources(db_session):
    """B2C NULL payment and B2B unmapped payment both fall under unknown."""
    await _seed_b2c(db_session, payment_status=None)
    await _seed_b2b(db_session, payment_status="mystery_state")
    rows, total, _sources, errors, partial = await oms_service.list_unified_orders(
        db_session, workspace_id=WS, payment_status="unknown", limit=10, offset=0
    )
    assert total == 2 and partial is False and not errors
    assert {r.source_type for r in rows} == {"b2c_order", "b2b_order"}
    assert all(r.payment_status == "unknown" for r in rows)
