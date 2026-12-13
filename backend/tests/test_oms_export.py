"""R2-C B2-A: unified OMS CSV export tests (E1-E18).

HTTP-level cases monkeypatch the service so they can assert response headers,
CSV framing and error codes without seeding large datasets; logic-level cases
exercise the bounded prefetch against the in-memory DB.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.order import Order, OrderItem
from app.models.product import Product
from app.services import (
    oms_service,
    oms_status_mapping as mapping,
)

WS = DEFAULT_WORKSPACE_ID


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _row(**overrides):
    sid = overrides.setdefault("source_id", uuid4())
    st = overrides.setdefault("source_type", "b2c_order")
    base = {
        "order_key": f"{st}:{sid}",
        "workspace_id": WS,
        "business_model": "B2C" if st == "b2c_order" else "B2B",
        "order_number": "WC-1",
        "channel": "woocommerce",
        "country": "US",
        "currency": "USD",
        "subtotal": Decimal("100.00"),
        "shipping_total": Decimal("0.00"),
        "discount_total": Decimal("0.00"),
        "total": Decimal("100.00"),
        "order_status": "fulfilling",
        "payment_status": "paid",
        "fulfillment_status": "unknown",
        "mapping_version": mapping.MAPPING_VERSION,
        "created_at": datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
        "updated_at": datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
    }
    base.update(overrides)
    return oms_service.UnifiedOrderOut.model_construct(**base)


def _enable():
    get_settings().oms_read_enabled = True


def _disable():
    get_settings().oms_read_enabled = False


async def _seed_b2c(session, *, received_at=None, status="processing", payment_status="paid"):
    product = Product(workspace_id=WS, sku=f"SKU-{uuid4().hex[:8]}", name="Export product", status="active")
    session.add(product)
    await session.flush()
    kwargs = {"received_at": received_at} if received_at else {}
    order = Order(
        workspace_id=WS,
        external_order_id=f"WC-{uuid4().hex[:8]}",
        status=status,
        payment_status=payment_status,
        currency="USD",
        country="US",
        source="woocommerce",
        business_model="B2C",
        subtotal=Decimal("100.00"),
        shipping_total=Decimal("0.00"),
        discount_total=Decimal("0.00"),
        tax_total=Decimal("0.00"),
        total=Decimal("100.00"),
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
            quantity=1,
            unit_price=Decimal("100.00"),
            line_total=Decimal("100.00"),
        )
    )
    await session.commit()
    return order


# ---------------------------------------------------------------------------
# E1-E10: HTTP framing, headers, limits, permissions
# ---------------------------------------------------------------------------


def test_e1_export_basic(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return [_row()], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        body = r.content
        assert body.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
        text = body.decode("utf-8-sig")
        assert "\r\n" in text  # CRLF
        assert text.splitlines()[0].startswith("order_key,source_type")
        assert r.headers["x-oms-partial"] == "false"
    finally:
        _disable()


def test_e2_export_filters_passed_through(api_client, monkeypatch):
    captured = {}

    async def fake(*args, **kwargs):
        captured.update(kwargs)
        return [_row()], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get(
            "/api/v1/oms/orders/export",
            params={"status": "completed", "payment_status": "paid"},
        )
        assert r.status_code == 200
        assert captured["status"] == "completed"
        assert captured["payment_status"] == "paid"
    finally:
        _disable()


def test_e3_e14_export_over_limit_is_400(api_client, monkeypatch):
    """Exceeding the cap is an explicit 400, never a truncated file."""

    async def fake(*args, **kwargs):
        return [_row()] * 3, 10001, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        assert r.status_code == 400
        assert "max_rows" in r.json()["detail"]
    finally:
        _disable()


def test_e5_e11_partial_marker(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return [_row()], 1, {oms_service.B2C: oms_service.ERROR_B2C_SOURCE_UNAVAILABLE}, True

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        assert r.status_code == 200
        assert r.headers["x-oms-partial"] == "true"
        first = r.content.decode("utf-8-sig").splitlines()[0]
        # The marker must pair each unavailable source with its error code.
        assert first == "# partial: b2c_order=b2c_source_unavailable"
    finally:
        _disable()


def test_e11b_partial_marker_multi_source(api_client, monkeypatch):
    """Both sources unavailable with rows present -> stable, ordered pairs."""

    async def fake(*args, **kwargs):
        return (
            [_row()],
            1,
            {
                oms_service.B2B: oms_service.ERROR_B2B_SOURCE_UNAVAILABLE,
                oms_service.B2C: oms_service.ERROR_B2C_SOURCE_UNAVAILABLE,
            },
            True,
        )

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        assert r.status_code == 200
        assert r.headers["x-oms-partial"] == "true"
        first = r.content.decode("utf-8-sig").splitlines()[0]
        assert first == ("# partial: b2b_order=b2b_source_unavailable,b2c_order=b2c_source_unavailable")
    finally:
        _disable()


def test_e11c_partial_marker_never_drops_error_code(api_client, monkeypatch):
    """Every listed source carries '=' + a non-empty error code."""

    async def fake(*args, **kwargs):
        return [_row()], 1, {oms_service.B2C: oms_service.ERROR_B2C_SOURCE_UNAVAILABLE}, True

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        first = r.content.decode("utf-8-sig").splitlines()[0]
        payload = first.removeprefix("# partial: ")
        for part in payload.split(","):
            source, sep, code = part.partition("=")
            assert sep == "=", f"missing error code in {part!r}"
            assert source and code, f"empty source/code in {part!r}"
    finally:
        _disable()


def test_e12_both_sources_down_is_503(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return (
            [],
            0,
            {
                oms_service.B2C: oms_service.ERROR_B2C_SOURCE_UNAVAILABLE,
                oms_service.B2B: oms_service.ERROR_B2B_SOURCE_UNAVAILABLE,
            },
            True,
        )

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        assert r.status_code == 503
        assert "unavailable" in r.json()["detail"]
    finally:
        _disable()


def test_e6_e17_export_permissions(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return [_row()], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        # admin (api_client default) on the default workspace is allowed
        assert api_client.get("/api/v1/oms/orders/export").status_code == 200
        # forged non-default workspace is rejected for non-admin
        from app.api.v1.endpoints.auth import get_current_user
        from app.main import app as fastapi_app
        from app.schemas.user import UserResponse

        operator = UserResponse(
            id=str(uuid4()),
            username="operator-user",
            email="op@example.com",
            role="operator",
            is_active=True,
            created_at=datetime.now(UTC),
        )
        fastapi_app.dependency_overrides[get_current_user] = lambda: operator
        try:
            r = api_client.get("/api/v1/oms/orders/export", headers={"X-Workspace-Id": str(uuid4())})
            assert r.status_code == 403
        finally:
            fastapi_app.dependency_overrides.pop(get_current_user, None)
    finally:
        _disable()


def test_e7_export_disabled_is_503(api_client):
    get_settings().oms_read_enabled = False
    assert api_client.get("/api/v1/oms/orders/export").status_code == 503


def test_e8_csv_quoting(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return [_row(order_number='ACME, Inc "quoted"')], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        text = r.content.decode("utf-8-sig")
        reader = csv.reader(io.StringIO(text))
        header = next(reader)
        row = next(reader)
        assert row[header.index("order_number")] == 'ACME, Inc "quoted"'
    finally:
        _disable()


def test_e15_formula_injection_neutralised(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return [_row(order_number="=1+1", channel="+SUM(A1)")], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        text = r.content.decode("utf-8-sig")
        reader = csv.reader(io.StringIO(text))
        header = next(reader)
        row = next(reader)
        assert row[header.index("order_number")].startswith("'=")
        assert row[header.index("channel")].startswith("'+")
    finally:
        _disable()


def test_e9_e18_no_sensitive_columns(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return [_row()], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        header = r.content.decode("utf-8-sig").split("\r\n")[0]
        lowered = header.lower()
        for forbidden in ("email", "phone", "card", "cvv", "token", "address", "password"):
            assert forbidden not in lowered
    finally:
        _disable()


def test_e13_negative_total_is_not_mangled(api_client, monkeypatch):
    """Numeric fields keep numeric semantics (no formula prefix on -12.34)."""

    async def fake(*args, **kwargs):
        return [_row(total=Decimal("-12.34"))], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export")
        text = r.content.decode("utf-8-sig")
        reader = csv.reader(io.StringIO(text))
        header = next(reader)
        row = next(reader)
        assert row[header.index("total")] == "-12.34"
    finally:
        _disable()


# ---------------------------------------------------------------------------
# E4/E10/E13/E16: logic-level (bounded prefetch, ordering, read-only)
# ---------------------------------------------------------------------------


async def test_e4_e13_bounded_prefetch_no_duplicates_no_loss(db_session):
    base = datetime.now(UTC) - timedelta(days=3)
    for i in range(5):
        await _seed_b2c(db_session, received_at=base + timedelta(minutes=i))

    rows, fetched, errors, partial = await oms_service.collect_export_rows(
        db_session,
        workspace_id=WS,
        max_rows=100,
        batch_size=2,
    )
    assert fetched == 5 and not errors and partial is False
    keys = [r.order_key for r in rows]
    assert len(keys) == 5 and len(set(keys)) == 5


async def test_e4_global_order_matches_unified_list(db_session):
    base = datetime.now(UTC) - timedelta(days=2)
    await _seed_b2c(db_session, received_at=base)
    await _seed_b2c(db_session, received_at=base + timedelta(minutes=5))

    exported, _n, _e, _p = await oms_service.collect_export_rows(
        db_session, workspace_id=WS, max_rows=100, batch_size=10
    )
    listed, _total, _s, _err, _part = await oms_service.list_unified_orders(
        db_session, workspace_id=WS, limit=50, offset=0
    )
    assert [r.order_key for r in exported] == [r.order_key for r in listed]


async def test_e10_export_is_read_only(db_session):
    await _seed_b2c(db_session)
    before = (await db_session.execute(Order.__table__.select())).all()
    await oms_service.collect_export_rows(db_session, workspace_id=WS, max_rows=100, batch_size=10)
    after = (await db_session.execute(Order.__table__.select())).all()
    assert len(before) == len(after)


async def test_e16_stream_generator_completes():
    from app.api.v1.endpoints.oms import _build_csv, _stream_bytes

    payload = _build_csv([_row()], {}, False).encode("utf-8-sig")
    chunks = list(_stream_bytes(payload))
    assert b"".join(chunks) == payload


# ---------------------------------------------------------------------------
# R1 (remediation): SHARED read budget across both sources
# ---------------------------------------------------------------------------


async def test_r1_per_source_budget(db_session, monkeypatch):
    """Each source has its own bounded budget (max_rows+1), total <= 2*(max_rows+1)."""
    reads = {"b2c": 0, "b2b": 0}

    async def fake_b2c(*args, **kwargs):
        limit = kwargs["limit"]
        reads["b2c"] += limit
        return [_row(source_id=uuid4()) for _ in range(limit)], 0

    async def fake_b2b(*args, **kwargs):
        limit = kwargs["limit"]
        reads["b2b"] += limit
        return [_row(source_type="b2b_order", source_id=uuid4()) for _ in range(limit)], 0

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    rows, fetched, errors, partial = await oms_service.collect_export_rows(
        db_session, workspace_id=WS, max_rows=10, batch_size=3
    )
    assert reads["b2c"] <= 11, f"b2c read {reads['b2c']} > 11"
    assert reads["b2b"] <= 11, f"b2b read {reads['b2b']} > 11"
    assert fetched == len(rows) <= 11
    assert errors == {} and partial is False


async def test_r1_over_limit_returns_cap(db_session, monkeypatch):
    """An over-limit export returns exactly max_rows+1 and stops reading."""
    reads = {"b2c": 0, "b2b": 0}

    async def fake_b2c(*args, **kwargs):
        limit = kwargs["limit"]
        reads["b2c"] += limit
        return [_row(source_id=uuid4()) for _ in range(limit)], 0

    async def fake_b2b(*args, **kwargs):
        limit = kwargs["limit"]
        reads["b2b"] += limit
        return [_row(source_type="b2b_order", source_id=uuid4()) for _ in range(limit)], 0

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    _rows, fetched, _errors, _partial = await oms_service.collect_export_rows(
        db_session, workspace_id=WS, max_rows=5, batch_size=2
    )
    assert fetched == 6  # max_rows + 1 -> caller rejects with 400
    assert reads["b2c"] <= 6 and reads["b2b"] <= 6


async def test_r1_a_b2c_dominant_b2b_still_ranked(db_session, monkeypatch):
    """A: B2C has far more recent rows, B2B still participates in ordering."""
    t0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    async def fake_b2c(*args, **kwargs):
        return [_row(source_id=uuid4(), created_at=t0 - timedelta(minutes=i)) for i in range(5)], 5

    async def fake_b2b(*args, **kwargs):
        return [_row(source_type="b2b_order", source_id=uuid4(), created_at=t0 + timedelta(minutes=1))], 1

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    rows, _n, _e, _p = await oms_service.collect_export_rows(db_session, workspace_id=WS, max_rows=3, batch_size=5)
    assert rows[0].source_type == "b2b_order"  # newest is B2B


async def test_r1_b_b2b_dominant_b2c_still_ranked(db_session, monkeypatch):
    """B: B2B has far more recent rows, B2C still participates."""
    t0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    async def fake_b2c(*args, **kwargs):
        return [_row(source_id=uuid4(), created_at=t0 + timedelta(minutes=1))], 1

    async def fake_b2b(*args, **kwargs):
        return [
            _row(source_type="b2b_order", source_id=uuid4(), created_at=t0 - timedelta(minutes=i)) for i in range(5)
        ], 5

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    rows, _n, _e, _p = await oms_service.collect_export_rows(db_session, workspace_id=WS, max_rows=3, batch_size=5)
    assert rows[0].source_type == "b2c_order"


async def test_r1_c_interleaved_matches_global_order(db_session, monkeypatch):
    """C: interleaved timestamps match _global_order exactly."""
    t0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    b2c = [_row(source_id=uuid4(), created_at=t0 - timedelta(minutes=i * 2)) for i in range(4)]
    b2b = [
        _row(source_type="b2b_order", source_id=uuid4(), created_at=t0 - timedelta(minutes=i * 2 + 1)) for i in range(4)
    ]

    async def fake_b2c(*args, **kwargs):
        if kwargs.get("offset", 0) > 0:
            return [], 4
        return b2c, 4

    async def fake_b2b(*args, **kwargs):
        if kwargs.get("offset", 0) > 0:
            return [], 4
        return b2b, 4

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    rows, _n, _e, _p = await oms_service.collect_export_rows(db_session, workspace_id=WS, max_rows=10, batch_size=4)
    expected = [r.order_key for r in oms_service._global_order(b2c + b2b)]
    assert [r.order_key for r in rows] == expected


async def test_r1_d_both_sources_at_cap(db_session, monkeypatch):
    """D: each source contributes cap candidates; only the global cap is judged."""
    reads = {"b2c": 0, "b2b": 0}

    async def fake_b2c(*args, **kwargs):
        limit = kwargs["limit"]
        reads["b2c"] += limit
        return [_row(source_id=uuid4()) for _ in range(limit)], 0

    async def fake_b2b(*args, **kwargs):
        limit = kwargs["limit"]
        reads["b2b"] += limit
        return [_row(source_type="b2b_order", source_id=uuid4()) for _ in range(limit)], 0

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    _rows, fetched, _e, _p = await oms_service.collect_export_rows(
        db_session, workspace_id=WS, max_rows=4, batch_size=2
    )
    assert fetched == 5
    assert reads["b2c"] <= 5 and reads["b2b"] <= 5


async def test_r1_e_exactly_n_succeeds(db_session, monkeypatch):
    """E: exactly N rows -> success (not an over-limit case)."""

    async def fake_b2c(*args, **kwargs):
        return [_row(source_id=uuid4()) for _ in range(3)], 3

    async def fake_b2b(*args, **kwargs):
        return [_row(source_type="b2b_order", source_id=uuid4()) for _ in range(2)], 2

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    rows, fetched, _e, _p = await oms_service.collect_export_rows(
        db_session, workspace_id=WS, max_rows=5, batch_size=10
    )
    assert fetched == 5 == len(rows)


async def test_r1_f_over_n_returns_cap(db_session, monkeypatch):
    """F: more than N rows -> returns N+1 so the endpoint answers 400."""

    async def fake_b2c(*args, **kwargs):
        return [_row(source_id=uuid4()) for _ in range(4)], 4

    async def fake_b2b(*args, **kwargs):
        return [_row(source_type="b2b_order", source_id=uuid4()) for _ in range(3)], 3

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    _rows, fetched, _e, _p = await oms_service.collect_export_rows(
        db_session, workspace_id=WS, max_rows=5, batch_size=10
    )
    assert fetched == 6


async def test_r1_g_per_source_read_bounded(db_session, monkeypatch):
    """G: neither source reads more than max_rows+1."""
    reads = {"b2c": 0, "b2b": 0}

    async def fake_b2c(*args, **kwargs):
        limit = kwargs["limit"]
        reads["b2c"] += limit
        return [_row(source_id=uuid4()) for _ in range(limit)], 0

    async def fake_b2b(*args, **kwargs):
        limit = kwargs["limit"]
        reads["b2b"] += limit
        return [_row(source_type="b2b_order", source_id=uuid4()) for _ in range(limit)], 0

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    await oms_service.collect_export_rows(db_session, workspace_id=WS, max_rows=7, batch_size=3)
    assert reads["b2c"] <= 8 and reads["b2b"] <= 8


async def test_r1_global_order_preserved_by_merge(db_session, monkeypatch):
    """Merged order equals the global order even with interleaved sources."""
    t0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    async def fake_b2c(*args, **kwargs):
        if kwargs.get("offset", 0) > 0:
            return [], 2
        return [
            _row(source_id=uuid4(), created_at=t0 + timedelta(minutes=3)),
            _row(source_id=uuid4(), created_at=t0 + timedelta(minutes=1)),
        ], 2

    async def fake_b2b(*args, **kwargs):
        if kwargs.get("offset", 0) > 0:
            return [], 2
        return [
            _row(source_type="b2b_order", source_id=uuid4(), created_at=t0 + timedelta(minutes=2)),
            _row(source_type="b2b_order", source_id=uuid4(), created_at=t0),
        ], 2

    monkeypatch.setattr(oms_service, "fetch_b2c_orders", fake_b2c)
    monkeypatch.setattr(oms_service, "fetch_b2b_orders", fake_b2b)

    rows, _fetched, _errors, _partial = await oms_service.collect_export_rows(
        db_session, workspace_id=WS, max_rows=10, batch_size=2
    )
    stamps = [r.created_at for r in rows]
    assert stamps == sorted(stamps, reverse=True)  # newest first, no source grouping


# ---------------------------------------------------------------------------
# R2 (remediation): independent permission coverage on the export endpoint
# ---------------------------------------------------------------------------


def _set_user(role: str):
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


def _stub_export(monkeypatch):
    async def fake(*args, **kwargs):
        return [_row()], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)


def test_r2_operator_default_workspace_ok(api_client, monkeypatch):
    _stub_export(monkeypatch)
    dep, app = _set_user("operator")
    _enable()
    try:
        assert api_client.get("/api/v1/oms/orders/export").status_code == 200
    finally:
        app.dependency_overrides.pop(dep, None)
        _disable()


def test_r2_viewer_export_403(api_client, monkeypatch):
    _stub_export(monkeypatch)
    dep, app = _set_user("viewer")
    _enable()
    try:
        assert api_client.get("/api/v1/oms/orders/export").status_code == 403
    finally:
        app.dependency_overrides.pop(dep, None)
        _disable()


def test_r2_operator_non_default_workspace_403(api_client, monkeypatch):
    _stub_export(monkeypatch)
    dep, app = _set_user("operator")
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export", headers={"X-Workspace-Id": str(uuid4())})
        assert r.status_code == 403
    finally:
        app.dependency_overrides.pop(dep, None)
        _disable()


def test_r2_admin_non_default_workspace_ok(api_client, monkeypatch):
    _stub_export(monkeypatch)
    _enable()
    try:
        r = api_client.get("/api/v1/oms/orders/export", headers={"X-Workspace-Id": str(uuid4())})
        assert r.status_code == 200  # admin bypass, per B1 policy
    finally:
        _disable()


# ---------------------------------------------------------------------------
# R3 (remediation): streaming resource handling
# ---------------------------------------------------------------------------


def test_r3_generator_released_on_close():
    from app.api.v1.endpoints.oms import _stream_bytes

    gen = _stream_bytes(b"x" * 200_000)
    next(gen)
    gen.close()  # explicit close must not raise
    with pytest.raises(StopIteration):
        next(gen)


def test_r3_generator_propagates_exception():
    from app.api.v1.endpoints.oms import _stream_bytes

    payload = b"a" * 10

    def bad():
        yield from _stream_bytes(payload)
        raise RuntimeError("encode failure")

    with pytest.raises(RuntimeError, match="encode failure"):
        list(bad())


def test_r3_client_cancel_closes_stream(api_client, monkeypatch):
    """R3: a client that stops reading mid-stream closes it without leaking.

    The export body is produced from a bounded in-memory buffer, so cancelling
    the read must simply close the generator; the request-scoped session is
    already released by the dependency lifecycle and remains usable afterwards.
    """
    _stub_export(monkeypatch)
    _enable()
    try:
        with api_client.stream("GET", "/api/v1/oms/orders/export") as response:
            assert response.status_code == 200
            first = next(response.iter_bytes())
            assert first
            # leaving the context aborts the read (client cancel)
        # the endpoint still answers after a cancelled read
        assert api_client.get("/api/v1/oms/orders/export").status_code == 200
    finally:
        _disable()


def test_r3_cancel_leaves_generator_closed():
    from app.api.v1.endpoints.oms import _stream_bytes

    gen = _stream_bytes(b"z" * 300_000)
    next(gen)
    gen.close()
    assert gen.gi_frame is None
    with pytest.raises(StopIteration):
        next(gen)


# ---------------------------------------------------------------------------
# R4 (remediation): CSV edge cases
# ---------------------------------------------------------------------------


def _csv_rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text)))


def test_r4_formula_after_leading_whitespace(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return [_row(order_number="   =1+1", channel="\t+SUM(A1)")], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        text = api_client.get("/api/v1/oms/orders/export").content.decode("utf-8-sig")
        rows = _csv_rows(text)
        header, row = rows[0], rows[1]
        assert row[header.index("order_number")].startswith("'")
        assert row[header.index("channel")].startswith("'")
    finally:
        _disable()


def test_r4_zero_none_and_empty(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return [_row(total=Decimal("0"), country=None, tracking_number="")], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        text = api_client.get("/api/v1/oms/orders/export").content.decode("utf-8-sig")
        header, row = _csv_rows(text)[0], _csv_rows(text)[1]
        assert row[header.index("total")] == "0.00"
        assert row[header.index("country")] == ""
        assert row[header.index("tracking_number")] == ""
    finally:
        _disable()


def test_r4_newline_and_quotes_round_trip(api_client, monkeypatch):
    async def fake(*args, **kwargs):
        return [_row(order_number='line1\nline2 "quoted", ok')], 1, {}, False

    monkeypatch.setattr(oms_service, "collect_export_rows", fake)
    _enable()
    try:
        text = api_client.get("/api/v1/oms/orders/export").content.decode("utf-8-sig")
        rows = _csv_rows(text)
        assert rows[0][2] == "order_number"
        assert rows[1][2] == 'line1\nline2 "quoted", ok'
    finally:
        _disable()
