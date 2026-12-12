"""OMS read-only adapters (R2-C Phase 1-A/B remediation).

Converts existing B2C (``orders``) and B2B (``b2b_orders``) rows into the
canonical OMS projection. **Read-only by construction**: this module issues
``select`` statements only and imports no write service.

Remediation notes (R2-C B1 R4-R12):
- R4: each source query sorts by ``(created_at DESC, id DESC)`` so the per-source
  prefix is ordered consistently with the global order; otherwise records on a
  pagination boundary could be dropped.
- R5: a failing source is isolated by rolling the read transaction back before
  the other source is queried (a failed statement leaves an AsyncSession in an
  aborted state; reusing it without rollback raises).
- R6: ``payment_status`` filtering accepts a canonical value and translates it to
  the source values, identically for both sources.
- R7: order currency is passed explicitly into the line adapter (no implicit
  reverse-relationship read, no ``USD`` fallback).
- R8: ``source_errors`` carries a stable machine code; exception details are
  logged server-side only.
- R12: ordering compares datetimes directly (no ``timestamp()`` float, no local
  timezone dependency); NULL ``created_at`` sorts last deterministically.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID  # noqa: TC003 - used in public function signatures

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002 - used in public signatures
from sqlalchemy.orm import selectinload

from app.models.b2b import B2BOrder
from app.models.order import Order
from app.schemas.oms import UnifiedOrderItemOut, UnifiedOrderOut
from app.services import oms_status_mapping as mapping

logger = logging.getLogger(__name__)

B2C = "b2c_order"
B2B = "b2b_order"

# Stable, non-leaking codes returned to clients (R8).
ERROR_B2C_SOURCE_UNAVAILABLE = "b2c_source_unavailable"
ERROR_B2B_SOURCE_UNAVAILABLE = "b2b_source_unavailable"


def order_key(source_type: str, source_id: UUID) -> str:
    """Stable global identity: (workspace implied) source_type + source_id."""
    return f"{source_type}:{source_id}"


def _b2c_item(item, currency: str) -> UnifiedOrderItemOut:
    """Project a B2C line. ``currency`` is passed explicitly (R7/R10)."""
    return UnifiedOrderItemOut(
        source_item_id=item.id,
        product_id=item.product_id,
        sku=item.sku,
        name=item.name,
        quantity=item.quantity,
        unit_price=item.unit_price,
        line_total=item.line_total,
        currency=currency,
        unit_cost=getattr(item, "unit_cost", None),
        price_version_ref=None,
    )


def _b2b_item(item) -> UnifiedOrderItemOut:
    return UnifiedOrderItemOut(
        source_item_id=item.id,
        product_id=item.product_id,
        sku=item.sku,
        name=item.product_name,
        quantity=item.quantity,
        unit_price=item.unit_price,
        line_total=item.subtotal,
        currency=item.currency,
        unit_cost=None,
        price_version_ref=item.price_book_version_id,
    )


def adapt_b2c_order(order: Order, *, with_items: bool = False) -> UnifiedOrderOut:
    """Project a B2C order row into the canonical shape."""
    o_status = mapping.map_b2c_order_status(order.status)
    p_status = mapping.map_b2c_payment_status(raw_payment=order.payment_status, raw_order=order.status)
    f_status = mapping.map_b2c_fulfillment_status(order.fulfillment_status)

    warnings: list[str] = []
    for mapped in (o_status, p_status, f_status):
        warnings.extend(mapped.warnings)

    items = list(order.items) if order.items is not None else []
    return UnifiedOrderOut(
        order_key=order_key(B2C, order.id),
        workspace_id=order.workspace_id,
        source_type=B2C,
        source_id=order.id,
        business_model=order.business_model,
        order_number=order.external_order_id,
        channel=order.source,
        country=order.country,
        currency=order.currency,
        subtotal=order.subtotal,
        shipping_total=order.shipping_total,
        discount_total=order.discount_total,
        total=order.total,
        tax_total=order.tax_total,
        refunded_amount=order.refunded_amount,
        payment_fee=order.payment_fee,
        order_status=o_status.value,
        order_status_raw=o_status.raw,
        order_status_derived=o_status.derived,
        payment_status=p_status.value,
        payment_status_raw=p_status.raw,
        payment_status_derived=p_status.derived,
        fulfillment_status=f_status.value,
        fulfillment_status_raw=f_status.raw,
        fulfillment_status_derived=f_status.derived,
        mapping_version=mapping.MAPPING_VERSION,
        mapping_warnings=warnings,
        customer_ref=order.customer_reference_id,
        agent_id=None,
        quote_id=None,
        contract_id=None,
        tracking_number=None,
        tracking_carrier=None,
        trace_id=order.trace_id,
        items_count=len(items),
        first_item_name=items[0].name if items else None,
        items=[_b2c_item(i, order.currency) for i in items] if with_items else None,
        created_at=order.received_at,
        updated_at=order.updated_at,
    )


def adapt_b2b_order(order: B2BOrder, *, with_items: bool = False) -> UnifiedOrderOut:
    """Project a B2B order row into the canonical shape."""
    o_status = mapping.map_b2b_order_status(order.status)
    p_status = mapping.map_b2b_payment_status(order.payment_status)
    f_status = mapping.map_b2b_fulfillment_status(tracking_number=order.tracking_number)

    warnings: list[str] = []
    for mapped in (o_status, p_status, f_status):
        warnings.extend(mapped.warnings)

    items = list(order.items) if order.items is not None else []
    address = order.shipping_address or {}
    country = address.get("country") if isinstance(address, dict) else None

    return UnifiedOrderOut(
        order_key=order_key(B2B, order.id),
        workspace_id=order.workspace_id,
        source_type=B2B,
        source_id=order.id,
        business_model=order.business_model,
        order_number=order.order_number,
        channel="b2b_portal",
        country=country,
        currency=order.currency,
        subtotal=order.subtotal,
        shipping_total=order.shipping_cost,
        discount_total=order.discount_amount,
        total=order.total,
        tax_total=None,
        refunded_amount=None,
        payment_fee=None,
        order_status=o_status.value,
        order_status_raw=o_status.raw,
        order_status_derived=o_status.derived,
        payment_status=p_status.value,
        payment_status_raw=p_status.raw,
        payment_status_derived=p_status.derived,
        fulfillment_status=f_status.value,
        fulfillment_status_raw=f_status.raw,
        fulfillment_status_derived=f_status.derived,
        mapping_version=mapping.MAPPING_VERSION,
        mapping_warnings=warnings,
        customer_ref=str(order.customer_account_id) if order.customer_account_id else None,
        agent_id=order.agent_id,
        quote_id=order.quote_id,
        contract_id=order.contract_id,
        tracking_number=order.tracking_number,
        tracking_carrier=order.tracking_carrier,
        trace_id=None,
        items_count=len(items),
        first_item_name=items[0].product_name if items else None,
        items=[_b2b_item(i) for i in items] if with_items else None,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


def _b2c_payment_filter(canonical: str):
    """Translate a canonical payment status into a B2C source predicate (R6)."""
    values = mapping.b2c_payment_source_values(canonical)
    if values:
        return Order.payment_status.in_(sorted(values))
    if canonical == "unknown":
        known = set(mapping._B2C_PAYMENT_STATUS)
        return or_(Order.payment_status.is_(None), ~Order.payment_status.in_(sorted(known)))
    return None


def _b2b_payment_filter(canonical: str):
    """Translate a canonical payment status into a B2B source predicate (R6).

    ``unknown`` covers both NULL (defensive: the column is NOT NULL today but a
    future source may relax it) and any unmapped raw value, mirroring B2C.
    """
    values = mapping.b2b_payment_source_values(canonical)
    if values:
        return B2BOrder.payment_status.in_(sorted(values))
    if canonical == "unknown":
        known = set(mapping._B2B_PAYMENT_STATUS)
        return or_(B2BOrder.payment_status.is_(None), ~B2BOrder.payment_status.in_(sorted(known)))
    return None


async def fetch_b2c_orders(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    status: str | None = None,
    payment_status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
    with_items: bool = False,
) -> tuple[list[UnifiedOrderOut], int]:
    """Single-source B2C listing (read-only). Returns (rows, total)."""
    filters = [Order.workspace_id == workspace_id]
    if status:
        filters.append(Order.status == status)
    if payment_status:
        predicate = _b2c_payment_filter(payment_status)
        if predicate is None:
            return [], 0
        filters.append(predicate)
    if date_from is not None:
        filters.append(Order.received_at >= date_from)
    if date_to is not None:
        filters.append(Order.received_at <= date_to)

    total = (await session.execute(select(func.count(Order.id)).where(*filters))).scalar_one()

    stmt = select(Order).options(selectinload(Order.items)).where(*filters)
    # R4: per-source order must match the global order (created_at DESC, id DESC)
    # with NULL timestamps last so they never crowd out valid candidates.
    stmt = stmt.order_by(Order.received_at.desc().nulls_last(), Order.id.desc()).offset(offset).limit(limit)
    rows = list((await session.execute(stmt)).scalars().all())
    return [adapt_b2c_order(r, with_items=with_items) for r in rows], int(total)


async def fetch_b2b_orders(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    status: str | None = None,
    payment_status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
    with_items: bool = False,
) -> tuple[list[UnifiedOrderOut], int]:
    """Single-source B2B listing (read-only). Returns (rows, total)."""
    filters = [B2BOrder.workspace_id == workspace_id]
    if status:
        filters.append(B2BOrder.status == status)
    if payment_status:
        predicate = _b2b_payment_filter(payment_status)
        if predicate is None:
            return [], 0
        filters.append(predicate)
    if date_from is not None:
        filters.append(B2BOrder.created_at >= date_from)
    if date_to is not None:
        filters.append(B2BOrder.created_at <= date_to)

    total = (await session.execute(select(func.count(B2BOrder.id)).where(*filters))).scalar_one()

    stmt = select(B2BOrder).options(selectinload(B2BOrder.items)).where(*filters)
    stmt = stmt.order_by(B2BOrder.created_at.desc().nulls_last(), B2BOrder.id.desc()).offset(offset).limit(limit)
    rows = list((await session.execute(stmt)).scalars().all())
    return [adapt_b2b_order(r, with_items=with_items) for r in rows], int(total)


def _as_aware(dt: datetime | None) -> datetime | None:
    """Normalise a timestamp for comparison (R12).

    Both source columns are ``TIMESTAMPTZ`` so SQLAlchemy returns aware
    datetimes. A naive value (e.g. from a backend that drops tzinfo) is treated
    as UTC instead of mixing naive and aware values in one sort, which would
    raise ``TypeError`` or depend on the host local timezone.
    """
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _global_order(rows: list[UnifiedOrderOut]) -> list[UnifiedOrderOut]:
    """created_at DESC (NULL last), then source_type ASC, then source_id DESC.

    Two stable passes so equal timestamps keep a deterministic secondary order.
    Datetimes are compared directly (R12): no ``timestamp()`` float, no local
    timezone assumption.
    """
    non_null = [r for r in rows if r.created_at is not None]
    null_rows = [r for r in rows if r.created_at is None]

    non_null.sort(key=lambda r: (r.source_type, -r.source_id.int))
    non_null.sort(key=lambda r: _as_aware(r.created_at), reverse=True)
    null_rows.sort(key=lambda r: (r.source_type, -r.source_id.int))

    return non_null + null_rows


async def list_unified_orders(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    status: str | None = None,
    payment_status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
    with_items: bool = False,
) -> tuple[list[UnifiedOrderOut], int, dict[str, int], dict[str, str], bool]:
    """Cross-source read-only listing.

    Each source is read from ``offset=0`` with ``limit = offset + limit`` (both
    ordered identically to the global order), merged, globally sorted and then
    sliced. A failing source is rolled back and reported as a stable code so the
    remaining source is still usable (R5/R8).

    Returns ``(rows, total, sources, source_errors, partial)``; ``total`` counts
    only sources that answered.
    """
    errors: dict[str, str] = {}
    rows: list[UnifiedOrderOut] = []
    total = 0
    per_source_limit = offset + limit

    try:
        b2c_rows, b2c_total = await fetch_b2c_orders(
            session,
            workspace_id=workspace_id,
            status=status,
            payment_status=payment_status,
            date_from=date_from,
            date_to=date_to,
            limit=per_source_limit,
            offset=0,
            with_items=with_items,
        )
        rows.extend(b2c_rows)
        total += b2c_total
    except Exception:
        logger.exception("OMS b2c source failed (workspace=%s)", workspace_id)
        errors[B2C] = ERROR_B2C_SOURCE_UNAVAILABLE
        if not await _reset_after_failure(session):
            # The session could not be restored (e.g. the connection is gone).
            # Do not risk a second read on a broken transaction: report both
            # sources unavailable rather than assuming isolation succeeded.
            errors[B2B] = ERROR_B2B_SOURCE_UNAVAILABLE
            return [], 0, {B2C: 0, B2B: 0}, errors, True

    try:
        b2b_rows, b2b_total = await fetch_b2b_orders(
            session,
            workspace_id=workspace_id,
            status=status,
            payment_status=payment_status,
            date_from=date_from,
            date_to=date_to,
            limit=per_source_limit,
            offset=0,
            with_items=with_items,
        )
        rows.extend(b2b_rows)
        total += b2b_total
    except Exception:
        logger.exception("OMS b2b source failed (workspace=%s)", workspace_id)
        errors[B2B] = ERROR_B2B_SOURCE_UNAVAILABLE
        await _reset_after_failure(session)

    ordered = _global_order(rows)
    page = ordered[offset : offset + limit]

    sources = {B2C: 0, B2B: 0}
    for row in page:
        sources[row.source_type] = sources.get(row.source_type, 0) + 1

    return page, total, sources, errors, bool(errors)


async def _reset_after_failure(session: AsyncSession) -> bool:
    """Roll back the read transaction so the session is usable again (R5).

    Returns ``True`` only when the rollback succeeded. A failed statement aborts
    the transaction; without this rollback the next query raises. The
    transaction is read-only, so rolling it back discards nothing.

    ``False`` means the session could not be restored (e.g. the connection is
    gone): the caller must stop using it instead of assuming isolation worked.
    """
    try:
        await session.rollback()
        return True
    except Exception:
        logger.exception("OMS failed to reset session after source error")
        return False


async def get_unified_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    source_type: str,
    source_id: UUID,
    with_items: bool = True,
) -> UnifiedOrderOut | None:
    """Read one order from its authoritative source (workspace-scoped)."""
    if source_type == B2C:
        stmt = (
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.workspace_id == workspace_id, Order.id == source_id)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        return adapt_b2c_order(row, with_items=with_items) if row is not None else None
    if source_type == B2B:
        stmt = (
            select(B2BOrder)
            .options(selectinload(B2BOrder.items))
            .where(B2BOrder.workspace_id == workspace_id, B2BOrder.id == source_id)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        return adapt_b2b_order(row, with_items=with_items) if row is not None else None
    return None


# --- B2-A: bounded CSV export prefetch -------------------------------------


async def _fetch_bounded(
    session: AsyncSession,
    *,
    fetch_fn,
    cap: int,
    batch_size: int,
    **kwargs,
) -> list[UnifiedOrderOut]:
    """Read at most ``cap`` rows from ONE source, in ``batch_size`` pages.

    Per-source candidate budget: ordering the global top N correctly across two
    independently-sorted sources requires each source to contribute up to N+1
    candidates. Reading stays bounded (``cap`` rows) and paged.
    """
    rows: list[UnifiedOrderOut] = []
    offset = 0
    while len(rows) < cap:
        take = min(batch_size, cap - len(rows))
        part, _total = await fetch_fn(session, limit=take, offset=offset, **kwargs)
        if not part:
            break
        rows.extend(part)
        offset += len(part)
        if len(part) < take:
            break
    return rows


async def collect_export_rows(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    status: str | None = None,
    payment_status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    max_rows: int,
    batch_size: int,
) -> tuple[list[UnifiedOrderOut], int, dict[str, str], bool]:
    """Bounded per-source candidate read followed by a global order.

    Each source contributes at most ``max_rows + 1`` candidates (its own
    bounded budget), so **both** sources participate in the global ordering.
    The merged candidates are ordered with the same rule as the unified list
    (``_global_order``) and the top ``max_rows + 1`` are returned.

    The caller rejects the export with 400 when the returned count reaches
    ``max_rows + 1``; otherwise the complete set (at most ``max_rows``) is
    exported. Nothing is truncated silently.

    Returns ``(rows, count, errors, partial)``.
    """
    errors: dict[str, str] = {}
    cap = max_rows + 1
    common = {
        "workspace_id": workspace_id,
        "status": status,
        "payment_status": payment_status,
        "date_from": date_from,
        "date_to": date_to,
    }
    rows: list[UnifiedOrderOut] = []

    try:
        rows.extend(
            await _fetch_bounded(
                session,
                fetch_fn=fetch_b2c_orders,
                cap=cap,
                batch_size=batch_size,
                **common,
            )
        )
    except Exception:
        logger.exception("OMS export b2c failed (workspace=%s)", workspace_id)
        errors[B2C] = ERROR_B2C_SOURCE_UNAVAILABLE
        if not await _reset_after_failure(session):
            errors[B2B] = ERROR_B2B_SOURCE_UNAVAILABLE
            return [], 0, errors, True

    try:
        rows.extend(
            await _fetch_bounded(
                session,
                fetch_fn=fetch_b2b_orders,
                cap=cap,
                batch_size=batch_size,
                **common,
            )
        )
    except Exception:
        logger.exception("OMS export b2b failed (workspace=%s)", workspace_id)
        errors[B2B] = ERROR_B2B_SOURCE_UNAVAILABLE
        await _reset_after_failure(session)

    ordered = _global_order(rows)
    top = ordered[:cap]
    return top, len(top), errors, bool(errors)
