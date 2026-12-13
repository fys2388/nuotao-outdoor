"""Supply chain intelligence service (M4.1).

Pure data + lifecycle layer for the future Supply Chain Agent. **No Supply
Chain Agent and no automatic purchasing.** Purchase orders follow an explicit
state machine (draft -> approved -> ordered -> received; cancellable from
draft/approved), inventory computes available = quantity - reserved, and every
write emits an event with trace_id.
"""

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.product import Product, ProductCost
from app.models.supplier import Supplier
from app.models.supply_chain import (
    InventorySnapshot,
    LogisticsEvent,
    PurchaseOrder,
    PurchaseOrderItem,
    ShipmentRecord,
    SupplierProfile,
    SupplyChainKnowledgeEntry,
)
from app.models.user import User
from app.schemas.supply_chain import (
    InventoryCreate,
    InventoryUpdate,
    LogisticsEventCreate,
    PurchaseOrderCreate,
    PurchaseOrderUpdate,
    ShipmentCreate,
    ShipmentUpdate,
    SupplierCreate,
    SupplierProfileCreate,
    SupplierProfileUpdate,
    SupplierUpdate,
    SupplyChainKnowledgeCreate,
)
from app.services import event_service

logger = logging.getLogger(__name__)

ZERO = Decimal("0")

# Roles authorized to approve a purchase order. Enforced at the service-layer
# choke point so authorization holds even for callers that bypass the API RBAC
# layer. Mirrors UserRole.ADMIN / UserRole.OPERATOR (app.schemas.user).
_APPROVAL_ROLES: set[str] = {"admin", "operator"}


async def _validate_approver(
    session: AsyncSession, *, caller_user_id: str | None, caller_role: str | None
) -> tuple[str, str]:
    """Validate the approver is a real, active, role-authorized human user.

    M4.2.0-R2 (R2.2): a bare ``caller_role`` string or a caller-supplied
    ``approved_by`` identity is NOT accepted as authorization proof. The service
    independently loads the User record for ``caller_user_id`` and verifies it
    exists, is active, and holds an admin/operator role in the database. The
    stable ``user.id`` (not an email) is returned and recorded as ``approved_by``.

    Raises SupplyChainError (fail-closed) if the user is unknown, inactive, or
    lacks an authorized role — so an AI Agent, automation, or a forged identity
    can never be the authorizing subject of an approval.
    """
    if not caller_user_id:
        raise SupplyChainError("approving a purchase order requires an authenticated operator user id")
    try:
        user_uuid = UUID(caller_user_id)
    except (ValueError, TypeError) as exc:
        raise SupplyChainError("approving a purchase order requires a valid operator user id") from exc
    user = (await session.execute(select(User).where(User.id == user_uuid))).scalar_one_or_none()
    if user is None:
        raise SupplyChainError(
            f"approving a purchase order requires a known operator user; user '{caller_user_id}' not found"
        )
    if not user.is_active:
        raise SupplyChainError(f"approving user '{user.username}' is inactive; approval denied")
    if user.role not in _APPROVAL_ROLES:
        raise SupplyChainError(
            "approving a purchase order requires an authorized role "
            f"({'/'.join(sorted(_APPROVAL_ROLES))}); user '{user.username}' "
            f"has role '{user.role}'"
        )
    # caller_role, if supplied, must agree with the DB record (defense in depth).
    if caller_role is not None and caller_role != user.role:
        raise SupplyChainError(
            f"caller_role '{caller_role}' does not match the authenticated user's role '{user.role}'; approval denied"
        )
    # M4.2.0-R3-F2: return the DB-verified role alongside the stable user.id so
    # the audit event records an authoritative actor_role (never a caller-supplied
    # or defaulted-None value).
    return str(user.id), user.role


async def _validate_procurement_actor(session: AsyncSession, *, caller_user_id: str | None) -> tuple[str, str]:
    """Verify a procurement-action actor is a real, active, authorized user.

    M4.2.0-R3.4: every procurement service action (order / cancel / receive /
    partial_receive) — not just approval — must be attributable to an
    authenticated human operator. Direct service calls previously bypassed the
    HTTP RBAC layer entirely; this closes that gap by applying the SAME six-step
    verification as approval (real user id, exists, active, admin/operator role)
    and returning the stable user.id for the audit event. AI Agents and
    automation have no User record and are structurally denied.

    M4.2.0-R3-F2: also returns the DB-verified role so the caller can stamp it
    into the audit event (``actor_role``), closing the "identity verified but
    role left as None" audit gap.
    """
    return await _validate_approver(session, caller_user_id=caller_user_id, caller_role=None)


# Allowed PO state transitions (draft/approved can be cancelled).
# ordered -> partial_received -> received supports split deliveries.
# pending_cost_confirmation -> draft (after cost confirmed) or cancelled.
# pending_cost_confirmation CANNOT go directly to approved/ordered.
PO_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"approved", "cancelled", "pending_cost_confirmation"},
    "pending_cost_confirmation": {"draft", "cancelled"},
    "approved": {"ordered", "cancelled"},
    "ordered": {"partial_received", "received", "shipped"},
    "partial_received": {"received"},
    "received": {"shipped"},
    # Fulfilment tail states (M4.2.0-R1): folded into the canonical machine so
    # the legacy fulfilment flow no longer needs its own parallel state machine.
    # These are post-receipt logistics states, never grant procurement authority.
    "shipped": {"delivered", "completed"},
    "delivered": {"completed"},
    "completed": set(),
    "cancelled": set(),
}


class SupplyChainError(Exception):
    """Raised when a supply chain operation cannot complete."""


async def _load_supplier(session: AsyncSession, *, workspace_id: UUID, supplier_id: UUID) -> Supplier | None:
    return (
        await session.execute(
            select(Supplier).where(
                Supplier.workspace_id == workspace_id,
                Supplier.id == supplier_id,
            )
        )
    ).scalar_one_or_none()


async def _ensure_supplier(session: AsyncSession, *, workspace_id: UUID, supplier_id: UUID | None) -> None:
    if supplier_id is None:
        return
    supplier = await _load_supplier(session, workspace_id=workspace_id, supplier_id=supplier_id)
    if supplier is None:
        raise SupplyChainError("supplier not found")


async def _ensure_product(session: AsyncSession, *, workspace_id: UUID, product_id: UUID | None) -> None:
    if product_id is None:
        return
    exists = (
        await session.execute(
            select(Product.id).where(
                Product.workspace_id == workspace_id,
                Product.id == product_id,
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise SupplyChainError("product not found")


# --------------------------------------------------------------------------- #
# Suppliers (master data)
# --------------------------------------------------------------------------- #


async def create_supplier(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    data: SupplierCreate,
    trace_id: str | None = None,
) -> Supplier:
    """Create a supplier master record (unique code per workspace)."""
    supplier = Supplier(
        workspace_id=workspace_id,
        code=data.code,
        name=data.name,
        platform=data.platform,
        shop_url=data.shop_url,
        rating=data.rating,
        status=data.status,
        contact=data.contact,
    )
    session.add(supplier)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise SupplyChainError("supplier code already exists") from exc
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.supplier_created",
        entity_type="supplier",
        entity_id=str(supplier.id),
        payload={"code": data.code, "name": data.name, "platform": data.platform},
        trace_id=trace_id,
    )
    logger.info("supplier %s (%s) created trace=%s", supplier.id, data.code, trace_id)
    return supplier


async def get_supplier(session: AsyncSession, *, workspace_id: UUID, supplier_id: UUID) -> Supplier:
    """Load one supplier or raise 404."""
    supplier = await _load_supplier(session, workspace_id=workspace_id, supplier_id=supplier_id)
    if supplier is None:
        raise SupplyChainError("supplier not found")
    return supplier


async def list_suppliers(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    status: str | None = None,
    platform: str | None = None,
    search: str | None = None,
    limit: int = 50,
) -> list[Supplier]:
    """List suppliers with optional filters, newest first."""
    query = select(Supplier).where(Supplier.workspace_id == workspace_id)
    if status:
        query = query.where(Supplier.status == status)
    if platform:
        query = query.where(Supplier.platform == platform)
    if search:
        pattern = f"%{search}%"
        query = query.where(Supplier.name.ilike(pattern) | Supplier.code.ilike(pattern))
    query = query.order_by(Supplier.created_at.desc()).limit(limit)
    result = await session.execute(query)
    return list(result.scalars().all())


async def update_supplier(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    supplier_id: UUID,
    data: SupplierUpdate,
    trace_id: str | None = None,
) -> Supplier:
    """Partially update a supplier."""
    supplier = await get_supplier(session, workspace_id=workspace_id, supplier_id=supplier_id)
    changed: dict[str, Any] = {}
    for field in ("name", "platform", "shop_url", "rating", "status", "contact"):
        value = getattr(data, field, None)
        if value is not None:
            old = getattr(supplier, field)
            setattr(supplier, field, value)
            changed[field] = {"old": old, "new": value}
    await session.flush()
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.supplier_updated",
        entity_type="supplier",
        entity_id=str(supplier.id),
        payload=changed,
        trace_id=trace_id,
    )
    logger.info("supplier %s updated trace=%s", supplier.id, trace_id)
    return supplier


async def delete_supplier(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    supplier_id: UUID,
    trace_id: str | None = None,
) -> None:
    """Delete a supplier (soft: set status=inactive; hard delete if no PO references)."""
    supplier = await get_supplier(session, workspace_id=workspace_id, supplier_id=supplier_id)
    # Check for purchase order references
    po_count = (
        (await session.execute(select(PurchaseOrder.id).where(PurchaseOrder.supplier_id == supplier_id)))
        .scalars()
        .all()
    )
    if po_count:
        # Soft delete: mark inactive
        supplier.status = "inactive"
        await session.flush()
        logger.info("supplier %s soft-deleted (inactive) due to PO references trace=%s", supplier.id, trace_id)
    else:
        await session.delete(supplier)
        await session.flush()
        logger.info("supplier %s hard-deleted trace=%s", supplier.id, trace_id)
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.supplier_deleted",
        entity_type="supplier",
        entity_id=str(supplier.id),
        payload={"soft": bool(po_count)},
        trace_id=trace_id,
    )


# --------------------------------------------------------------------------- #
# Supplier profiles
# --------------------------------------------------------------------------- #


async def create_supplier_profile(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    data: SupplierProfileCreate,
    trace_id: str | None = None,
) -> SupplierProfile:
    """Create one supplier profile (unique per supplier per workspace)."""
    await _ensure_supplier(session, workspace_id=workspace_id, supplier_id=data.supplier_id)
    profile = SupplierProfile(
        workspace_id=workspace_id,
        supplier_id=data.supplier_id,
        category=data.category,
        location=data.location,
        factory_type=data.factory_type,
        lead_time_days=data.lead_time_days,
        minimum_order_qty=data.minimum_order_qty,
        quality_score=data.quality_score,
        on_time_rate=data.on_time_rate,
        defect_rate=data.defect_rate,
        certifications=data.certifications,
        risk_level=data.risk_level,
        trace_id=trace_id,
    )
    session.add(profile)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise SupplyChainError("supplier profile already exists") from exc
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.supplier_profile_created",
        entity_type="supplier",
        entity_id=str(data.supplier_id),
        payload={
            "profile_id": str(profile.id),
            "risk_level": data.risk_level,
            "category": data.category,
        },
        trace_id=trace_id,
    )
    logger.info("supplier profile %s created trace=%s", profile.id, trace_id)
    return profile


async def _load_supplier_profile(
    session: AsyncSession, *, workspace_id: UUID, profile_id: UUID
) -> SupplierProfile | None:
    return (
        await session.execute(
            select(SupplierProfile).where(
                SupplierProfile.workspace_id == workspace_id,
                SupplierProfile.id == profile_id,
            )
        )
    ).scalar_one_or_none()


async def update_supplier_profile(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    profile_id: UUID,
    data: SupplierProfileUpdate,
    trace_id: str | None = None,
) -> SupplierProfile:
    """Partially update a supplier profile."""
    profile = await _load_supplier_profile(session, workspace_id=workspace_id, profile_id=profile_id)
    if profile is None:
        raise SupplyChainError("supplier profile not found")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(profile, key, value)
    profile.updated_at = datetime.now(UTC)
    await session.flush()
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.supplier_profile_updated",
        entity_type="supplier",
        entity_id=str(profile.supplier_id) if profile.supplier_id else str(profile.id),
        payload={"risk_level": profile.risk_level},
        trace_id=trace_id,
    )
    return profile


async def list_supplier_profiles(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    risk_level: str | None = None,
    category: str | None = None,
    limit: int = 50,
) -> list[SupplierProfile]:
    """List supplier profiles, newest first."""
    stmt = select(SupplierProfile).where(SupplierProfile.workspace_id == workspace_id)
    if risk_level:
        stmt = stmt.where(SupplierProfile.risk_level == risk_level)
    if category:
        stmt = stmt.where(SupplierProfile.category == category)
    stmt = stmt.order_by(SupplierProfile.created_at.desc()).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return list(rows)


async def delete_supplier_profile(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    profile_id: UUID,
    trace_id: str | None = None,
) -> None:
    """Delete a supplier profile (audited via event)."""
    profile = await _load_supplier_profile(session, workspace_id=workspace_id, profile_id=profile_id)
    if profile is None:
        raise SupplyChainError("supplier profile not found")
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.supplier_profile_deleted",
        entity_type="supplier",
        entity_id=str(profile.supplier_id) if profile.supplier_id else str(profile.id),
        payload={"risk_level": profile.risk_level},
        trace_id=trace_id,
    )
    await session.delete(profile)
    await session.flush()


# --------------------------------------------------------------------------- #
# Purchase orders
# --------------------------------------------------------------------------- #


async def create_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    data: PurchaseOrderCreate,
    trace_id: str | None = None,
    actor_user_id: str | None = None,
) -> PurchaseOrder:
    """Create a PO in draft state; totals are computed from items."""
    # M4.2.0-R3-F2: verify the creating actor against the DB and record the
    # authoritative role in the audit event (not a caller-supplied label).
    actor_user_id, actor_role = await _validate_procurement_actor(session, caller_user_id=actor_user_id)
    await _ensure_supplier(session, workspace_id=workspace_id, supplier_id=data.supplier_id)
    for item in data.items:
        await _ensure_product(session, workspace_id=workspace_id, product_id=item.product_id)

    subtotal = sum((item.quantity * item.unit_cost for item in data.items), ZERO)
    total = subtotal + data.shipping_cost
    purchase_order = PurchaseOrder(
        workspace_id=workspace_id,
        po_number=data.po_number,
        supplier_id=data.supplier_id,
        status="draft",
        currency=data.currency,
        subtotal=subtotal,
        shipping_cost=data.shipping_cost,
        total=total,
        expected_delivery_at=data.expected_delivery_at,
        notes=data.notes,
        trace_id=trace_id,
    )
    session.add(purchase_order)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise SupplyChainError(f"purchase order '{data.po_number}' already exists") from exc
    for item in data.items:
        session.add(
            PurchaseOrderItem(
                workspace_id=workspace_id,
                purchase_order_id=purchase_order.id,
                product_id=item.product_id,
                sku=item.sku,
                name=item.name,
                quantity=item.quantity,
                unit_cost=item.unit_cost,
                line_total=item.quantity * item.unit_cost,
            )
        )
    await session.flush()
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.purchase_order_created",
        entity_type="purchase_order",
        entity_id=str(purchase_order.id),
        payload={
            "po_number": data.po_number,
            "status": "draft",
            "item_count": len(data.items),
            "total": str(total),
            "actor_user_id": actor_user_id,
            "actor_role": actor_role,
        },
        trace_id=trace_id,
    )
    logger.info("purchase order %s created (draft) trace=%s", purchase_order.id, trace_id)
    return purchase_order


async def _resolve_real_item_cost(
    session: AsyncSession, *, workspace_id: UUID, item: PurchaseOrderItem
) -> dict[str, Any] | None:
    """Resolve the authoritative ProductCost for a PO line item (M4.2.0-R3-F1).

    Returns ``None`` when no real cost exists (caller rolls back the whole PO),
    otherwise a structured, auditable record carrying the ProductCost identity
    and provenance — NOT just a bare Decimal — so the confirmation event can
    trace exactly which cost row/version produced the confirmed amount:

        {product_id, sku, product_cost_id, purchase_cost, currency,
         version, valid_from}

    ``purchase_cost`` must be > 0 to count as real. Resolution precedence:
    when ``product_id`` is present it is AUTHORITATIVE — we must resolve the cost
    through that exact Product and reject otherwise (never fall back to the SKU,
    which could pull a different product's cost). The SKU path is used ONLY when
    no product_id is present. When both identifiers are present they must agree.
    """
    if item.product_id:
        # product_id is authoritative: resolve through it, or fail closed.
        product = (
            await session.execute(
                select(Product).where(
                    Product.id == item.product_id,
                    Product.workspace_id == workspace_id,
                )
            )
        ).scalar_one_or_none()
        if product is None:
            logger.warning(
                "cost resolution rejected: product_id=%s not found (sku=%s); "
                "not falling back to SKU to avoid attributing another product's cost",
                item.product_id,
                item.sku,
            )
            return None
        # Consistency guard: a present sku must agree with the product_id.
        if item.sku and product.sku != item.sku:
            logger.warning(
                "cost resolution rejected: product_id=%s sku=%s mismatch (product.sku=%s)",
                item.product_id,
                item.sku,
                product.sku,
            )
            return None
        cost = (
            await session.execute(
                select(ProductCost).where(
                    ProductCost.product_id == product.id,
                    ProductCost.workspace_id == workspace_id,
                )
            )
        ).scalar_one_or_none()
        if cost and cost.purchase_cost > 0:
            return {
                "product_id": str(product.id),
                "sku": product.sku,
                "product_cost_id": str(cost.id),
                "purchase_cost": cost.purchase_cost,
                "currency": cost.currency,
                "version": cost.version,
                "valid_from": cost.valid_from.isoformat() if cost.valid_from else None,
            }
        return None

    # No product_id: fall back to SKU -> Product -> its cost.
    if item.sku:
        product = (
            await session.execute(
                select(Product).where(
                    Product.sku == item.sku,
                    Product.workspace_id == workspace_id,
                )
            )
        ).scalar_one_or_none()
        if product is not None:
            # Query ProductCost directly (NOT via the product.cost relationship)
            # to avoid a lazy-load outside the greenlet context (R3-F1).
            cost = (
                await session.execute(
                    select(ProductCost).where(
                        ProductCost.product_id == product.id,
                        ProductCost.workspace_id == workspace_id,
                    )
                )
            ).scalar_one_or_none()
            if cost and cost.purchase_cost > 0:
                return {
                    "product_id": str(product.id),
                    "sku": product.sku,
                    "product_cost_id": str(cost.id),
                    "purchase_cost": cost.purchase_cost,
                    "currency": cost.currency,
                    "version": cost.version,
                    "valid_from": cost.valid_from.isoformat() if cost.valid_from else None,
                }
    return None


async def confirm_purchase_order_cost(
    session: AsyncSession,
    po_id: UUID,
    confirmed_by: str,
    workspace_id: UUID,
    trace_id: str | None = None,
    confirmer_user_id: str | None = None,
) -> PurchaseOrder:
    """Atomically confirm a PO's real cost: pending_cost_confirmation -> draft.

    M4.2.0-R3.1 (cost-truth closure). For EVERY line item this resolves the
    authoritative ``product_cost`` row, writes the real cost back into
    ``unit_cost``, recomputes ``line_total``/``subtotal``/``total``, and captures
    a cost snapshot. If ANY item lacks a real ProductCost the WHOLE confirmation
    rolls back (fail-closed) — a PO can never be marked cost_confirmed while any
    line still carries a fallback/estimate residue.

    M4.2.0-R3.2 (permission + state machine). The confirmer must be an
    authenticated operator/admin (``confirmer_user_id`` is verified against the
    users table — an AI Agent / automation, which has no user record, is
    structurally denied). The status change goes through the single canonical
    state machine (pending_cost_confirmation -> draft, never directly to
    approved/ordered), emits an auditable ``purchase_order_cost_confirmed``
    event carrying the confirmer identity, cost source and cost snapshot, and is
    idempotent — a repeat confirmation returns the PO as-is without emitting a
    duplicate event.

    ``confirmed_by`` is the display label recorded on the PO (cost_confirmed_by);
    ``confirmer_user_id`` is the verified principal used for authorization.
    """
    # R3.2: the confirmer must be a real, active, authorized operator/admin.
    verified_confirmer, verified_confirmer_role = await _validate_approver(
        session, caller_user_id=confirmer_user_id, caller_role=None
    )

    po = await _load_purchase_order(session, workspace_id=workspace_id, po_id=po_id, for_update=True)
    if po is None:
        raise SupplyChainError(f"purchase order not found: {po_id}")

    # Idempotent: already confirmed -> return as-is, emit nothing.
    if po.cost_confirmed and po.status == "draft":
        return po

    # Only pending_cost_confirmation can be cost-confirmed (state machine).
    if po.status != "pending_cost_confirmation":
        raise SupplyChainError(
            f"cannot confirm cost for PO {po.po_number}: status is '{po.status}', expected 'pending_cost_confirmation'"
        )

    items = await _load_po_items(session, workspace_id=workspace_id, po_id=po.id)

    # --- R3-F1 atomic cost write-back: resolve ALL items first (fail-closed). ---
    # Each resolved record is a structured, auditable ProductCost reference.
    resolved: list[tuple[PurchaseOrderItem, dict[str, Any]]] = []
    missing: list[str] = []
    for item in items:
        cost_record = await _resolve_real_item_cost(session, workspace_id=workspace_id, item=item)
        if cost_record is None:
            missing.append(item.sku)
            continue
        # R3-F1 currency guard (fail-closed, no auto FX conversion): the cost
        # row currency must match the PO currency, otherwise writing that number
        # into the PO would not be a real same-currency amount.
        if cost_record["currency"] != po.currency:
            raise SupplyChainError(
                f"cannot confirm cost for PO {po.po_number}: currency mismatch for item "
                f"{item.sku} — ProductCost currency={cost_record['currency']} but PO "
                f"currency={po.currency}; refusing to mark cost_confirmed (no auto FX)"
            )
        resolved.append((item, cost_record))
    if missing:
        raise SupplyChainError(
            f"cannot confirm cost for PO {po.po_number}: still missing real "
            f"ProductCost for items: {', '.join(missing[:5])}"
        )

    # Write real cost back into each line, recompute line_total, and capture a
    # full provenance snapshot (R3-F1: cost row identity + version + currency).
    cost_snapshot: list[dict[str, Any]] = []
    new_subtotal = ZERO
    for item, cost_record in resolved:
        real_cost = cost_record["purchase_cost"]
        item.unit_cost = real_cost
        item.line_total = real_cost * item.quantity
        new_subtotal += item.line_total
        cost_snapshot.append(
            {
                "product_id": cost_record["product_id"],
                "sku": item.sku,
                "product_cost_id": cost_record["product_cost_id"],
                "product_cost_version": cost_record["version"],
                "product_cost_valid_from": cost_record["valid_from"],
                "currency": cost_record["currency"],
                "quantity": item.quantity,
                "unit_cost": str(real_cost),
                "line_total": str(item.line_total),
            }
        )

    # Recompute PO-level totals from the verified line items.
    po.subtotal = new_subtotal
    po.total = po.subtotal + (po.shipping_cost or ZERO)
    po.cost_confirmed = True
    po.cost_source = "product_cost"
    po.cost_confidence = Decimal("0.95")
    po.cost_confirmed_at = datetime.now(UTC)
    po.cost_confirmed_by = confirmed_by
    po.cost_block_reason = None

    # R3.2: the status change goes through the SINGLE canonical state machine
    # (pending_cost_confirmation -> draft). Never a bare status write, and never
    # a jump to approved/ordered — approval stays behind the dedicated endpoint.
    from_status = _apply_status_transition(po, target="draft")
    await session.flush()

    # Single dedicated audit event: the status change AND the cost snapshot
    # together, so one event tells the whole cost-confirmation story.
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.purchase_order_cost_confirmed",
        entity_type="purchase_order",
        entity_id=str(po.id),
        payload={
            "po_number": po.po_number,
            "action": "cost_confirmed",
            "from_status": from_status,
            "to_status": "draft",
            "actor_user_id": verified_confirmer,
            "actor_role": verified_confirmer_role,
            "confirmed_by": confirmed_by,
            "cost_source": "product_cost",
            "cost_snapshot": cost_snapshot,
            "subtotal": str(po.subtotal),
            "shipping_cost": str(po.shipping_cost or ZERO),
            "total": str(po.total),
        },
        trace_id=trace_id,
    )
    logger.info(
        "PO cost confirmed: po=%s, by=%s, actor=%s, trace=%s",
        po.po_number,
        confirmed_by,
        verified_confirmer,
        trace_id,
    )
    return po


async def _load_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    for_update: bool = False,
) -> PurchaseOrder | None:
    """Load a PO; when for_update=True take a row-level lock (SELECT..FOR UPDATE).

    The approval path passes for_update=True so that on PostgreSQL two
    concurrent approvals serialize on the row lock: the second writer blocks
    until the first commits, then re-reads a status that is no longer `draft`
    and fails closed. On SQLite the lock hint is a no-op, so the degraded
    concurrency test still exercises the application-level invariant.
    """
    stmt = select(PurchaseOrder).where(
        PurchaseOrder.workspace_id == workspace_id,
        PurchaseOrder.id == po_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def _load_po_items(session: AsyncSession, *, workspace_id: UUID, po_id: UUID) -> list[PurchaseOrderItem]:
    rows = (
        (
            await session.execute(
                select(PurchaseOrderItem)
                .where(
                    PurchaseOrderItem.workspace_id == workspace_id,
                    PurchaseOrderItem.purchase_order_id == po_id,
                )
                .order_by(PurchaseOrderItem.id)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


def _apply_status_transition(purchase_order: PurchaseOrder, *, target: str) -> str:
    """Validate a PO status change against the canonical machine and apply it.

    M4.2.0-R3.2: single source of truth for "is this status change legal, and
    apply it". Returns the from_status captured BEFORE mutation so audit events
    record a correct from->to. Raises SupplyChainError if the transition is not
    in PO_TRANSITIONS. Used by both the generic transition path and the
    dedicated cost-confirmation path (pending_cost_confirmation -> draft).
    """
    from_status = purchase_order.status
    allowed = PO_TRANSITIONS.get(from_status, set())
    if target not in allowed:
        raise SupplyChainError(f"cannot transition purchase order from '{from_status}' to '{target}'")
    purchase_order.status = target
    purchase_order.updated_at = datetime.now(UTC)
    return from_status


async def get_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
) -> tuple[PurchaseOrder, list[PurchaseOrderItem]] | None:
    """Return a PO with its line items or None."""
    purchase_order = await _load_purchase_order(session, workspace_id=workspace_id, po_id=po_id)
    if purchase_order is None:
        return None
    items = await _load_po_items(session, workspace_id=workspace_id, po_id=po_id)
    return purchase_order, items


async def update_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    data: PurchaseOrderUpdate,
    trace_id: str | None = None,
    actor_user_id: str | None = None,
) -> PurchaseOrder:
    """Update a PO (draft only)."""
    # M4.2.0-R3-F2: verify the updating actor against the DB and record the
    # authoritative role in the audit event.
    actor_user_id, actor_role = await _validate_procurement_actor(session, caller_user_id=actor_user_id)
    purchase_order = await _load_purchase_order(session, workspace_id=workspace_id, po_id=po_id)
    if purchase_order is None:
        raise SupplyChainError("purchase order not found")
    if purchase_order.status != "draft":
        raise SupplyChainError("purchase order can only be updated in draft")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(purchase_order, key, value)
    purchase_order.total = purchase_order.subtotal + purchase_order.shipping_cost
    purchase_order.updated_at = datetime.now(UTC)
    await session.flush()
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.purchase_order_updated",
        entity_type="purchase_order",
        entity_id=str(purchase_order.id),
        payload={
            "status": purchase_order.status,
            "actor_user_id": actor_user_id,
            "actor_role": actor_role,
        },
        trace_id=trace_id,
    )
    return purchase_order


async def _transition_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    target: str,
    event_type: str,
    trace_id: str | None,
    received: bool = False,
    approved_by: str | None = None,
    approval_note: str | None = None,
    caller_role: str | None = None,
    caller_user_id: str | None = None,
) -> PurchaseOrder:
    """Shared PO lifecycle transition with state-machine validation.

    When ``target == "approved"`` the caller MUST pass ``caller_user_id`` (the
    authenticated human operator's stable user id). The service INDEPENDENTLY
    loads that User record and verifies it exists, is active, and holds an
    admin/operator role — a caller-supplied ``approved_by`` string or
    ``caller_role`` is NOT accepted as authorization proof (M4.2.0-R2). This is
    the single choke point guaranteeing no PO reaches ``approved`` without a
    verified human approver, and that the verified user.id is recorded as
    ``approved_by``. An AI Agent / automation / forged identity fails closed.

    Cost gate (R2.3): a PO whose real cost is not yet confirmed
    (``cost_confirmed`` false) cannot be approved.
    """
    purchase_order = await _load_purchase_order(session, workspace_id=workspace_id, po_id=po_id, for_update=True)
    if purchase_order is None:
        raise SupplyChainError("purchase order not found")
    from_status = purchase_order.status
    allowed = PO_TRANSITIONS.get(purchase_order.status, set())
    if target not in allowed:
        raise SupplyChainError(f"cannot transition purchase order from '{purchase_order.status}' to '{target}'")
    verified_approver: str | None = None
    if target == "approved":
        verified_approver, _verified_approver_role = await _validate_approver(
            session, caller_user_id=caller_user_id, caller_role=caller_role
        )
        if not purchase_order.cost_confirmed:
            raise SupplyChainError(
                "cannot approve a purchase order whose real cost is not confirmed "
                "(cost_confirmed=false); confirm the verified landed cost first"
            )
    purchase_order.status = target
    purchase_order.updated_at = datetime.now(UTC)
    if received:
        purchase_order.received_at = datetime.now(UTC)
    if target == "approved":
        purchase_order.approved_at = datetime.now(UTC)
        purchase_order.approved_by = verified_approver
        purchase_order.approval_note = approval_note
    await session.flush()
    # M4.2.0-R2 (R2.4): every state change emits a uniform audit event carrying
    # the acting user, their role, the action, and the from->to status, so the
    # full procurement audit trail is queryable from event_log alone.
    payload: dict[str, Any] = {
        "po_number": purchase_order.po_number,
        "action": target,
        "from_status": from_status,
        "to_status": target,
        "actor_user_id": caller_user_id,
        "actor_role": caller_role,
    }
    if target == "approved":
        payload["approved_by"] = verified_approver
        payload["approval_note"] = approval_note
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type=event_type,
        entity_type="purchase_order",
        entity_id=str(purchase_order.id),
        payload=payload,
        trace_id=trace_id,
    )
    logger.info("purchase order %s -> %s trace=%s", purchase_order.id, target, trace_id)
    return purchase_order


async def approve_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    approved_by: str | None = None,
    approval_note: str | None = None,
    caller_role: str | None = None,
    caller_user_id: str | None = None,
    trace_id: str | None = None,
) -> PurchaseOrder:
    """draft -> approved.

    Requires an authenticated human approver (``caller_user_id``). The service
    independently verifies that user exists, is active, and holds an
    admin/operator role, and records the verified user.id as ``approved_by``
    (M4.2.0-R2). A caller-supplied ``approved_by`` email or ``caller_role``
    string is not sufficient. Also enforces the cost-confirmation gate.
    """
    return await _transition_purchase_order(
        session,
        workspace_id=workspace_id,
        po_id=po_id,
        target="approved",
        event_type="supply.purchase_order_approved",
        trace_id=trace_id,
        approved_by=approved_by,
        approval_note=approval_note,
        caller_role=caller_role,
        caller_user_id=caller_user_id,
    )


async def order_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    trace_id: str | None = None,
    caller_user_id: str | None = None,
) -> PurchaseOrder:
    """approved -> ordered (PO sent to supplier)."""
    verified_actor, verified_actor_role = await _validate_procurement_actor(session, caller_user_id=caller_user_id)
    return await _transition_purchase_order(
        session,
        workspace_id=workspace_id,
        po_id=po_id,
        target="ordered",
        event_type="supply.purchase_order_ordered",
        trace_id=trace_id,
        caller_role=verified_actor_role,
        caller_user_id=verified_actor,
    )


# Non-approval status changes routed through the canonical machine (M4.2.0-R1).
# The legacy fulfilment endpoint delegates here so there is exactly ONE PO state
# machine. `approved` is intentionally absent: it must go through the dedicated,
# RBAC-protected approve_purchase_order so no parallel path can authorize a PO.


async def transition_purchase_order_status(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    target: str,
    operator_id: str,
    caller_role: str,
    caller_user_id: str | None = None,
    trace_id: str | None = None,
) -> PurchaseOrder:
    """Route a non-approval PO status change through the canonical state machine.

    Governance (M4.2.0-R1/R2): this is the single delegate for the legacy
    fulfilment status endpoint. It validates the transition against
    PO_TRANSITIONS, verifies the operator is a real active admin/operator user
    (R2.2), emits an auditable event carrying the operator identity + trace_id
    (R2.4), and refuses `approved` outright (409 at the API layer) so the
    approval invariant — only the dedicated approve path can authorize a PO —
    cannot be bypassed.
    """
    if target == "approved":
        raise SupplyChainError(
            "approved cannot be set here; use the dedicated approval endpoint "
            "(POST /purchase-orders/{po_id}/approve) which records the approver "
            "identity, role and time"
        )
    # R2.2: verify the operator is a real, active, role-authorized user.
    verified_actor, verified_actor_role = await _validate_approver(
        session, caller_user_id=caller_user_id, caller_role=caller_role
    )
    caller_role = verified_actor_role
    if target == "ordered":
        return await order_purchase_order(
            session,
            workspace_id=workspace_id,
            po_id=po_id,
            trace_id=trace_id,
            caller_user_id=verified_actor,
        )
    if target == "cancelled":
        return await cancel_purchase_order(
            session,
            workspace_id=workspace_id,
            po_id=po_id,
            trace_id=trace_id,
            caller_user_id=verified_actor,
        )
    if target == "partial_received":
        return await partial_receive_purchase_order(
            session,
            workspace_id=workspace_id,
            po_id=po_id,
            trace_id=trace_id,
            caller_user_id=verified_actor,
        )
    if target == "received":
        return await receive_purchase_order(
            session,
            workspace_id=workspace_id,
            po_id=po_id,
            trace_id=trace_id,
            caller_user_id=verified_actor,
        )
    # Fulfilment-tail states (shipped/delivered/completed) use the shared
    # transition with a fulfilment event type; the verified operator is recorded.
    return await _transition_purchase_order(
        session,
        workspace_id=workspace_id,
        po_id=po_id,
        target=target,
        event_type=f"supply.purchase_order_{target}",
        trace_id=trace_id,
        approved_by=None,
        caller_role=caller_role,
        caller_user_id=verified_actor,
    )


def _reject_status_only_receipt_in_service() -> None:
    """Close the legacy status-only receipt paths when the real flow is on.

    Guards service-layer callers (other services, workflows, schedulers, agent
    tools) that bypass the HTTP endpoint.
    """
    if get_settings().goods_receipt_inventory_enabled:
        raise SupplyChainError(
            "status-only receipt is disabled while the goods-receipt flow is enabled; "
            "use goods_receipt_service.create_goods_receipt"
        )


async def partial_receive_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    trace_id: str | None = None,
    caller_user_id: str | None = None,
) -> PurchaseOrder:
    """ordered -> partial_received (first delivery batch arrived)."""
    _reject_status_only_receipt_in_service()
    verified_actor, verified_actor_role = await _validate_procurement_actor(session, caller_user_id=caller_user_id)
    return await _transition_purchase_order(
        session,
        workspace_id=workspace_id,
        po_id=po_id,
        target="partial_received",
        event_type="supply.purchase_order_partial_received",
        trace_id=trace_id,
        caller_role=verified_actor_role,
        caller_user_id=verified_actor,
    )


async def receive_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    trace_id: str | None = None,
    caller_user_id: str | None = None,
) -> PurchaseOrder:
    """ordered -> received (goods arrived)."""
    _reject_status_only_receipt_in_service()
    verified_actor, verified_actor_role = await _validate_procurement_actor(session, caller_user_id=caller_user_id)
    return await _transition_purchase_order(
        session,
        workspace_id=workspace_id,
        po_id=po_id,
        target="received",
        event_type="supply.purchase_order_received",
        trace_id=trace_id,
        received=True,
        caller_role=verified_actor_role,
        caller_user_id=verified_actor,
    )


async def cancel_purchase_order(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    po_id: UUID,
    trace_id: str | None = None,
    caller_user_id: str | None = None,
) -> PurchaseOrder:
    """draft/approved -> cancelled."""
    verified_actor, verified_actor_role = await _validate_procurement_actor(session, caller_user_id=caller_user_id)
    return await _transition_purchase_order(
        session,
        workspace_id=workspace_id,
        po_id=po_id,
        target="cancelled",
        event_type="supply.purchase_order_cancelled",
        trace_id=trace_id,
        caller_role=verified_actor_role,
        caller_user_id=verified_actor,
    )


async def list_purchase_orders(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    status: str | None = None,
    supplier_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[PurchaseOrder]:
    """List purchase orders, newest first."""
    stmt = select(PurchaseOrder).where(PurchaseOrder.workspace_id == workspace_id)
    if status:
        stmt = stmt.where(PurchaseOrder.status == status)
    if supplier_id is not None:
        stmt = stmt.where(PurchaseOrder.supplier_id == supplier_id)
    stmt = stmt.order_by(PurchaseOrder.created_at.desc()).limit(limit).offset(offset)
    rows = (await session.execute(stmt)).scalars().all()
    return list(rows)


# --------------------------------------------------------------------------- #
# Inventory
# --------------------------------------------------------------------------- #


def _compute_available(quantity: int, reserved: int, available: int | None) -> int:
    """available = quantity - reserved unless explicitly provided."""
    if available is not None:
        return available
    return max(quantity - reserved, 0)


async def create_inventory(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    data: InventoryCreate,
    trace_id: str | None = None,
) -> InventorySnapshot:
    """Create an inventory snapshot (one per product/location)."""
    await _ensure_product(session, workspace_id=workspace_id, product_id=data.product_id)
    snapshot = InventorySnapshot(
        workspace_id=workspace_id,
        product_id=data.product_id,
        location=data.location,
        quantity=data.quantity,
        reserved=data.reserved,
        available=_compute_available(data.quantity, data.reserved, data.available),
        in_transit=data.in_transit,
        snapshot_time=data.snapshot_time,
        trace_id=trace_id,
    )
    session.add(snapshot)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise SupplyChainError(f"inventory for product/location '{data.location}' already exists") from exc
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.inventory_created",
        entity_type="product",
        entity_id=str(data.product_id) if data.product_id else str(snapshot.id),
        payload={
            "location": data.location,
            "quantity": data.quantity,
            "reserved": data.reserved,
            "available": snapshot.available,
        },
        trace_id=trace_id,
    )
    logger.info("inventory snapshot %s created at %s trace=%s", snapshot.id, data.location, trace_id)
    return snapshot


async def _load_inventory(session: AsyncSession, *, workspace_id: UUID, inventory_id: UUID) -> InventorySnapshot | None:
    return (
        await session.execute(
            select(InventorySnapshot).where(
                InventorySnapshot.workspace_id == workspace_id,
                InventorySnapshot.id == inventory_id,
            )
        )
    ).scalar_one_or_none()


async def update_inventory(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    inventory_id: UUID,
    data: InventoryUpdate,
    trace_id: str | None = None,
) -> InventorySnapshot:
    """Partially update inventory; available is recomputed when omitted."""
    snapshot = await _load_inventory(session, workspace_id=workspace_id, inventory_id=inventory_id)
    if snapshot is None:
        raise SupplyChainError("inventory snapshot not found")
    updates = data.model_dump(exclude_unset=True)
    provided_available = updates.pop("available", None)
    for key, value in updates.items():
        setattr(snapshot, key, value)
    snapshot.available = _compute_available(snapshot.quantity, snapshot.reserved, provided_available)
    snapshot.updated_at = datetime.now(UTC)
    await session.flush()
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.inventory_updated",
        entity_type="product",
        entity_id=str(snapshot.product_id) if snapshot.product_id else str(snapshot.id),
        payload={
            "location": snapshot.location,
            "quantity": snapshot.quantity,
            "available": snapshot.available,
        },
        trace_id=trace_id,
    )
    return snapshot


async def list_inventory(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    location: str | None = None,
    product_id: UUID | None = None,
    limit: int = 50,
) -> list[InventorySnapshot]:
    """List inventory snapshots, newest first."""
    stmt = select(InventorySnapshot).where(InventorySnapshot.workspace_id == workspace_id)
    if location:
        stmt = stmt.where(InventorySnapshot.location == location)
    if product_id is not None:
        stmt = stmt.where(InventorySnapshot.product_id == product_id)
    stmt = stmt.order_by(InventorySnapshot.updated_at.desc()).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return list(rows)


async def delete_inventory(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    inventory_id: UUID,
    trace_id: str | None = None,
) -> None:
    """Delete an inventory snapshot (audited via event)."""
    snapshot = await _load_inventory(session, workspace_id=workspace_id, inventory_id=inventory_id)
    if snapshot is None:
        raise SupplyChainError("inventory snapshot not found")
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.inventory_deleted",
        entity_type="product",
        entity_id=str(snapshot.product_id) if snapshot.product_id else str(snapshot.id),
        payload={"location": snapshot.location},
        trace_id=trace_id,
    )
    await session.delete(snapshot)
    await session.flush()
    # NB: create_event() commits the event row and ends its own transaction.
    # The subsequent delete+flush needs its own commit, otherwise the row
    # disappears at context-manager exit before the DELETE ever reaches the DB.
    await session.commit()


# --------------------------------------------------------------------------- #
# Shipments + logistics events
# --------------------------------------------------------------------------- #


async def create_shipment(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    data: ShipmentCreate,
    trace_id: str | None = None,
) -> ShipmentRecord:
    """Create a shipment record."""
    if data.purchase_order_id is not None:
        purchase_order = await _load_purchase_order(session, workspace_id=workspace_id, po_id=data.purchase_order_id)
        if purchase_order is None:
            raise SupplyChainError("purchase order not found")
    shipment = ShipmentRecord(
        workspace_id=workspace_id,
        purchase_order_id=data.purchase_order_id,
        carrier=data.carrier,
        origin=data.origin,
        destination=data.destination,
        tracking_number=data.tracking_number,
        status=data.status,
        ship_date=data.ship_date,
        delivery_time_days=data.delivery_time_days,
        delay_reason=data.delay_reason,
        trace_id=trace_id,
    )
    session.add(shipment)
    await session.flush()
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.shipment_created",
        entity_type="shipment",
        entity_id=str(shipment.id),
        payload={
            "carrier": data.carrier,
            "tracking_number": data.tracking_number,
            "status": data.status,
        },
        trace_id=trace_id,
    )
    logger.info("shipment %s created (%s) trace=%s", shipment.id, data.carrier, trace_id)
    return shipment


async def _load_shipment(session: AsyncSession, *, workspace_id: UUID, shipment_id: UUID) -> ShipmentRecord | None:
    return (
        await session.execute(
            select(ShipmentRecord).where(
                ShipmentRecord.workspace_id == workspace_id,
                ShipmentRecord.id == shipment_id,
            )
        )
    ).scalar_one_or_none()


async def update_shipment(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    shipment_id: UUID,
    data: ShipmentUpdate,
    trace_id: str | None = None,
) -> ShipmentRecord:
    """Partially update a shipment (status/tracking/delay)."""
    shipment = await _load_shipment(session, workspace_id=workspace_id, shipment_id=shipment_id)
    if shipment is None:
        raise SupplyChainError("shipment not found")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(shipment, key, value)
    shipment.updated_at = datetime.now(UTC)
    await session.flush()
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.shipment_updated",
        entity_type="shipment",
        entity_id=str(shipment.id),
        payload={"status": shipment.status, "delay_reason": shipment.delay_reason},
        trace_id=trace_id,
    )
    return shipment


async def add_logistics_event(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    shipment_id: UUID,
    data: LogisticsEventCreate,
    trace_id: str | None = None,
) -> LogisticsEvent:
    """Append a tracking event to a shipment."""
    shipment = await _load_shipment(session, workspace_id=workspace_id, shipment_id=shipment_id)
    if shipment is None:
        raise SupplyChainError("shipment not found")
    event = LogisticsEvent(
        workspace_id=workspace_id,
        shipment_id=shipment_id,
        event_type=data.event_type,
        location=data.location,
        description=data.description,
        occurred_at=data.occurred_at,
        trace_id=trace_id,
    )
    session.add(event)
    await session.flush()
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.logistics_event_added",
        entity_type="shipment",
        entity_id=str(shipment_id),
        payload={
            "logistics_event_id": str(event.id),
            "event_type": data.event_type,
            "location": data.location,
        },
        trace_id=trace_id,
    )
    logger.info("logistics event %s added to shipment %s trace=%s", event.id, shipment_id, trace_id)
    return event


async def list_logistics_events(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    shipment_id: UUID,
    limit: int = 100,
) -> list[LogisticsEvent]:
    """List shipment tracking events, newest first."""
    rows = (
        (
            await session.execute(
                select(LogisticsEvent)
                .where(
                    LogisticsEvent.workspace_id == workspace_id,
                    LogisticsEvent.shipment_id == shipment_id,
                )
                .order_by(LogisticsEvent.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def list_shipments(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    status: str | None = None,
    carrier: str | None = None,
    limit: int = 50,
) -> list[ShipmentRecord]:
    """List shipments, newest first."""
    stmt = select(ShipmentRecord).where(ShipmentRecord.workspace_id == workspace_id)
    if status:
        stmt = stmt.where(ShipmentRecord.status == status)
    if carrier:
        stmt = stmt.where(ShipmentRecord.carrier == carrier)
    stmt = stmt.order_by(ShipmentRecord.created_at.desc()).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return list(rows)


async def delete_shipment(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    shipment_id: UUID,
    trace_id: str | None = None,
) -> None:
    """Delete a shipment (audited via event)."""
    shipment = await _load_shipment(session, workspace_id=workspace_id, shipment_id=shipment_id)
    if shipment is None:
        raise SupplyChainError("shipment not found")
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.shipment_deleted",
        entity_type="shipment",
        entity_id=str(shipment.id),
        payload={"carrier": shipment.carrier},
        trace_id=trace_id,
    )
    await session.delete(shipment)
    await session.flush()
    # Same pattern as delete_inventory: create_event() commits its own
    # transaction, so the subsequent delete+flush needs its own commit or
    # the DELETE is lost at session close.
    await session.commit()


# --------------------------------------------------------------------------- #
# Supply chain knowledge memory
# --------------------------------------------------------------------------- #


async def create_knowledge_entry(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    data: SupplyChainKnowledgeCreate,
    trace_id: str | None = None,
) -> SupplyChainKnowledgeEntry:
    """Create one supply chain knowledge entry."""
    if data.supplier_id is not None:
        await _ensure_supplier(session, workspace_id=workspace_id, supplier_id=data.supplier_id)
    await _ensure_product(session, workspace_id=workspace_id, product_id=data.product_id)
    entry = SupplyChainKnowledgeEntry(
        workspace_id=workspace_id,
        supplier_id=data.supplier_id,
        product_id=data.product_id,
        category=data.category,
        entry_type=data.entry_type,
        title=data.title,
        content=data.content,
        tags=data.tags,
        source=data.source,
        confidence=data.confidence,
        trace_id=trace_id,
    )
    session.add(entry)
    await session.flush()
    await event_service.create_event(
        session,
        workspace_id=workspace_id,
        event_type="supply.knowledge_created",
        entity_type="supplier",
        entity_id=str(data.supplier_id) if data.supplier_id else str(workspace_id),
        payload={
            "knowledge_id": str(entry.id),
            "entry_type": data.entry_type,
            "category": data.category,
        },
        trace_id=trace_id,
    )
    logger.info(
        "supply chain knowledge entry %s created (%s) trace=%s",
        entry.id,
        data.entry_type,
        trace_id,
    )
    return entry


async def list_knowledge_entries(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    category: str | None = None,
    entry_type: str | None = None,
    supplier_id: UUID | None = None,
    product_id: UUID | None = None,
    limit: int = 100,
) -> list[SupplyChainKnowledgeEntry]:
    """Query supply chain knowledge entries, newest first."""
    stmt = select(SupplyChainKnowledgeEntry).where(SupplyChainKnowledgeEntry.workspace_id == workspace_id)
    if category:
        stmt = stmt.where(SupplyChainKnowledgeEntry.category == category)
    if entry_type:
        stmt = stmt.where(SupplyChainKnowledgeEntry.entry_type == entry_type)
    if supplier_id is not None:
        stmt = stmt.where(SupplyChainKnowledgeEntry.supplier_id == supplier_id)
    if product_id is not None:
        stmt = stmt.where(SupplyChainKnowledgeEntry.product_id == product_id)
    stmt = stmt.order_by(SupplyChainKnowledgeEntry.created_at.desc()).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return list(rows)
