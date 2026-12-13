"""Supply chain intelligence endpoints (M4.1): suppliers, POs, inventory, logistics, knowledge.

Data capture + lifecycle only. No Supply Chain Agent, no automatic purchasing.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.auth import get_current_user, require_role
from app.core.config import get_settings
from app.core.database import get_db
from app.core.tracing import get_trace_id
from app.core.workspace import get_workspace_id
from app.models.supplier import Supplier
from app.schemas.supply_chain import (
    GoodsReceiptCreate,
    GoodsReceiptOut,
    InventoryCreate,
    InventoryOut,
    InventoryUpdate,
    LogisticsEventCreate,
    LogisticsEventOut,
    PurchaseOrderCreate,
    PurchaseOrderDetailOut,
    PurchaseOrderItemOut,
    PurchaseOrderOut,
    PurchaseOrderUpdate,
    ShipmentCreate,
    ShipmentOut,
    ShipmentUpdate,
    SupplierCreate,
    SupplierOut,
    SupplierProfileCreate,
    SupplierProfileOut,
    SupplierProfileUpdate,
    SupplierUpdate,
    SupplyChainKnowledgeCreate,
    SupplyChainKnowledgeOut,
)
from app.schemas.user import UserResponse
from app.services import goods_receipt_service, supply_chain

router = APIRouter(tags=["supply-chain"])

DbSession = Annotated[AsyncSession, Depends(get_db)]
WorkspaceId = Annotated[UUID, Depends(get_workspace_id)]
CurrentUser = Annotated[UserResponse, Depends(get_current_user)]


def _http_error(exc: supply_chain.SupplyChainError) -> HTTPException:
    """Map service errors: missing -> 404, conflict -> 409, others -> 400."""
    message = str(exc)
    if "not found" in message:
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=message)
    if "already exists" in message:
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)


# --------------------------------------------------------------------------- #
# Suppliers (master data)
# --------------------------------------------------------------------------- #


@router.post(
    "/suppliers",
    response_model=SupplierOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a supplier",
)
async def create_supplier(
    body: SupplierCreate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> SupplierOut:
    try:
        supplier = await supply_chain.create_supplier(db, workspace_id=workspace_id, data=body, trace_id=get_trace_id())
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return SupplierOut.model_validate(supplier)


@router.get(
    "/suppliers",
    response_model=list[SupplierOut],
    summary="List suppliers",
)
async def list_suppliers(
    _current_user: CurrentUser,
    db: DbSession,
    workspace_id: WorkspaceId,
    status: str | None = Query(default=None, max_length=16),
    platform: str | None = Query(default=None, max_length=32),
    search: str | None = Query(default=None, max_length=100),
    limit: int = 50,
) -> list[SupplierOut]:
    rows = await supply_chain.list_suppliers(
        db, workspace_id=workspace_id, status=status, platform=platform, search=search, limit=limit
    )
    return [SupplierOut.model_validate(row) for row in rows]


@router.get(
    "/suppliers/{supplier_id}",
    response_model=SupplierOut,
    summary="Get a supplier",
)
async def get_supplier(
    _current_user: CurrentUser,
    supplier_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> SupplierOut:
    try:
        supplier = await supply_chain.get_supplier(db, workspace_id=workspace_id, supplier_id=supplier_id)
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return SupplierOut.model_validate(supplier)


@router.put(
    "/suppliers/{supplier_id}",
    response_model=SupplierOut,
    summary="Update a supplier",
)
async def update_supplier(
    supplier_id: UUID,
    body: SupplierUpdate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> SupplierOut:
    try:
        supplier = await supply_chain.update_supplier(
            db, workspace_id=workspace_id, supplier_id=supplier_id, data=body, trace_id=get_trace_id()
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return SupplierOut.model_validate(supplier)


@router.delete(
    "/suppliers/{supplier_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a supplier",
    response_model=None,
)
async def delete_supplier(
    supplier_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> None:
    try:
        await supply_chain.delete_supplier(
            db, workspace_id=workspace_id, supplier_id=supplier_id, trace_id=get_trace_id()
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc


# --------------------------------------------------------------------------- #
# Supplier profiles
# --------------------------------------------------------------------------- #


@router.post(
    "/supplier-profiles",
    response_model=SupplierProfileOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a supplier intelligence profile",
)
async def create_supplier_profile(
    body: SupplierProfileCreate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> SupplierProfileOut:
    """Create one profile per supplier (duplicate returns 409)."""
    try:
        profile = await supply_chain.create_supplier_profile(
            db, workspace_id=workspace_id, data=body, trace_id=get_trace_id()
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return SupplierProfileOut.model_validate(profile)


@router.get(
    "/supplier-profiles",
    response_model=list[SupplierProfileOut],
    summary="List supplier profiles",
)
async def list_supplier_profiles(
    _current_user: CurrentUser,
    db: DbSession,
    workspace_id: WorkspaceId,
    risk_level: str | None = Query(default=None, max_length=16),
    category: str | None = Query(default=None, max_length=64),
    limit: int = 50,
) -> list[SupplierProfileOut]:
    """Return profiles, newest first, with optional filters."""
    rows = await supply_chain.list_supplier_profiles(
        db, workspace_id=workspace_id, risk_level=risk_level, category=category, limit=limit
    )
    return [SupplierProfileOut.model_validate(row) for row in rows]


@router.put(
    "/supplier-profiles/{profile_id}",
    response_model=SupplierProfileOut,
    summary="Update a supplier profile",
)
async def update_supplier_profile(
    profile_id: UUID,
    body: SupplierProfileUpdate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> SupplierProfileOut:
    """Partially update quality/risk fields."""
    try:
        profile = await supply_chain.update_supplier_profile(
            db,
            workspace_id=workspace_id,
            profile_id=profile_id,
            data=body,
            trace_id=get_trace_id(),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return SupplierProfileOut.model_validate(profile)


@router.delete(
    "/supplier-profiles/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a supplier profile",
    response_model=None,
)
async def delete_supplier_profile(
    profile_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> None:
    """Delete a profile (audited via event)."""
    try:
        await supply_chain.delete_supplier_profile(
            db, workspace_id=workspace_id, profile_id=profile_id, trace_id=get_trace_id()
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc


# --------------------------------------------------------------------------- #
# Purchase orders
# --------------------------------------------------------------------------- #


@router.post(
    "/purchase-orders",
    response_model=PurchaseOrderOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a purchase order (draft)",
)
async def create_purchase_order(
    body: PurchaseOrderCreate,
    db: DbSession,
    workspace_id: WorkspaceId,
    operator: Annotated[UserResponse, Depends(require_role("operator"))],
) -> PurchaseOrderOut:
    """Create a PO in draft state; totals computed from line items.

    RBAC (M4.2.0-R3.3): creating a PO is a procurement-authority action, so it
    requires an authenticated operator/admin. Authentication is derived from the
    bearer credential (get_current_user), never from the workspace header alone.
    The acting operator id is recorded on the creation audit event.
    """
    try:
        purchase_order = await supply_chain.create_purchase_order(
            db,
            workspace_id=workspace_id,
            data=body,
            trace_id=get_trace_id(),
            actor_user_id=str(getattr(operator, "id", "")),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return PurchaseOrderOut.model_validate(purchase_order)


@router.get(
    "/purchase-orders",
    response_model=list[PurchaseOrderOut],
    summary="List purchase orders",
)
async def list_purchase_orders(
    _current_user: CurrentUser,
    db: DbSession,
    workspace_id: WorkspaceId,
    po_status: str | None = Query(default=None, alias="status", max_length=16),
    supplier_id: Annotated[UUID | None, Query()] = None,
    limit: int = 50,
    offset: int = 0,
) -> list[PurchaseOrderOut]:
    """Return purchase orders, newest first, with optional filters."""
    rows = await supply_chain.list_purchase_orders(
        db,
        workspace_id=workspace_id,
        status=po_status,
        supplier_id=supplier_id,
        limit=limit,
        offset=offset,
    )
    return [PurchaseOrderOut.model_validate(row) for row in rows]


@router.get(
    "/purchase-orders/{po_id}",
    response_model=PurchaseOrderDetailOut,
    summary="Get a purchase order with line items",
)
async def get_purchase_order(
    _current_user: CurrentUser,
    po_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> PurchaseOrderDetailOut:
    """Return a PO plus its items."""
    result = await supply_chain.get_purchase_order(db, workspace_id=workspace_id, po_id=po_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="purchase order not found")
    purchase_order, items = result
    detail = PurchaseOrderDetailOut.model_validate(purchase_order)
    detail.items = [PurchaseOrderItemOut.model_validate(item) for item in items]
    return detail


@router.put(
    "/purchase-orders/{po_id}",
    response_model=PurchaseOrderOut,
    summary="Update a purchase order (draft only)",
)
async def update_purchase_order(
    po_id: UUID,
    body: PurchaseOrderUpdate,
    db: DbSession,
    workspace_id: WorkspaceId,
    operator: Annotated[UserResponse, Depends(require_role("operator"))],
) -> PurchaseOrderOut:
    """Update notes/shipping of a draft PO.

    RBAC (M4.2.0-R3.3): modifying a PO requires an authenticated operator/admin;
    the acting operator id is recorded on the update audit event.
    """
    try:
        purchase_order = await supply_chain.update_purchase_order(
            db,
            workspace_id=workspace_id,
            po_id=po_id,
            data=body,
            trace_id=get_trace_id(),
            actor_user_id=str(getattr(operator, "id", "")),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return PurchaseOrderOut.model_validate(purchase_order)


@router.post(
    "/purchase-orders/{po_id}/approve",
    response_model=PurchaseOrderOut,
    summary="Approve a purchase order (draft -> approved)",
)
async def approve_purchase_order(
    po_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
    approver: Annotated[UserResponse, Depends(require_role("operator"))],
) -> PurchaseOrderOut:
    """Move the PO from draft to approved.

    RBAC: operator+. The approving operator's real identity is verified by the
    service layer against the users table (active + admin/operator role), and
    the verified user.id is recorded on the PO and in the audit event, so an AI
    Agent can never be the authorizing subject (M4.2.0-R2).
    """
    try:
        purchase_order = await supply_chain.approve_purchase_order(
            db,
            workspace_id=workspace_id,
            po_id=po_id,
            approved_by=getattr(approver, "email", None) or str(getattr(approver, "id", "")),
            caller_role=getattr(approver, "role", None),
            caller_user_id=str(getattr(approver, "id", "")),
            trace_id=get_trace_id(),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return PurchaseOrderOut.model_validate(purchase_order)


@router.post(
    "/purchase-orders/{po_id}/order",
    response_model=PurchaseOrderOut,
    summary="Send the purchase order (approved -> ordered)",
)
async def order_purchase_order(
    po_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
    operator: Annotated[UserResponse, Depends(require_role("operator"))],
) -> PurchaseOrderOut:
    """Move the PO from approved to ordered (sent to supplier).

    RBAC: operator+ (M4.2.0-R2). Ordering a PO is a procurement-authority action
    that commits spend with a supplier, so it requires an authenticated
    operator/admin and records the acting user in the audit event.
    """
    try:
        purchase_order = await supply_chain.order_purchase_order(
            db,
            workspace_id=workspace_id,
            po_id=po_id,
            trace_id=get_trace_id(),
            caller_user_id=str(getattr(operator, "id", "")),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return PurchaseOrderOut.model_validate(purchase_order)


def _reject_status_only_receipt() -> None:
    """Refuse legacy status-only receipt endpoints once the real flow is on.

    While ``goods_receipt_inventory_enabled`` is False the legacy endpoints keep
    their old behaviour (backwards compatible for existing callers/tests). Once
    the goods-receipt flow is enabled, stock must only change through a receipt
    with real line quantities, so the status-only paths are closed.
    """
    if get_settings().goods_receipt_inventory_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "status-only receipt is disabled while the goods-receipt flow is enabled; "
                "use POST /api/v1/supply-chain/purchase-orders/{po_id}/receipts"
            ),
        )


@router.post(
    "/purchase-orders/{po_id}/receipts",
    response_model=GoodsReceiptOut,
    status_code=status.HTTP_201_CREATED,
    summary="Book a goods receipt (the sanctioned stock-increase path)",
)
async def create_goods_receipt_endpoint(
    po_id: UUID,
    body: GoodsReceiptCreate,
    db: DbSession,
    workspace_id: WorkspaceId,
    operator: Annotated[UserResponse, Depends(require_role("operator"))],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
) -> GoodsReceiptOut:
    """Confirm a physical receipt of purchase-order lines (R2-B).

    This is the ONLY endpoint that increases warehouse stock from procurement.
    Receipt, inventory movements, snapshot, PO status, EventLog and the outbox
    row are written in a single transaction, committed here.
    """
    if not get_settings().goods_receipt_inventory_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="goods receipt flow is disabled (GOODS_RECEIPT_INVENTORY_ENABLED=false)",
        )
    try:
        result = await goods_receipt_service.create_goods_receipt(
            db,
            workspace_id=workspace_id,
            po_id=po_id,
            items=[
                goods_receipt_service.ReceiptItemInput(
                    purchase_order_item_id=item.purchase_order_item_id,
                    quantity=item.quantity,
                )
                for item in body.items
            ],
            location=body.location,
            idempotency_key=idempotency_key,
            actor_user_id=str(getattr(operator, "id", "")),
            note=body.note,
            trace_id=get_trace_id(),
            stock_ownership=body.stock_ownership,
        )
    except goods_receipt_service.GoodsReceiptNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except goods_receipt_service.GoodsReceiptConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except goods_receipt_service.GoodsReceiptValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await db.commit()
    return GoodsReceiptOut(**goods_receipt_service.serialize_result(result))


@router.post(
    "/purchase-orders/{po_id}/partial-receive",
    response_model=PurchaseOrderOut,
    summary="Receive a partial batch (ordered -> partial_received)",
)
async def partial_receive_purchase_order(
    po_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
    operator: Annotated[UserResponse, Depends(require_role("operator"))],
) -> PurchaseOrderOut:
    """Move the PO to partial_received (first delivery batch arrived).

    RBAC: operator+ (M4.2.0-R2); records the acting user in the audit event.
    """
    _reject_status_only_receipt()
    try:
        purchase_order = await supply_chain.partial_receive_purchase_order(
            db,
            workspace_id=workspace_id,
            po_id=po_id,
            trace_id=get_trace_id(),
            caller_user_id=str(getattr(operator, "id", "")),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return PurchaseOrderOut.model_validate(purchase_order)


@router.post(
    "/purchase-orders/{po_id}/receive",
    response_model=PurchaseOrderOut,
    summary="Receive goods (ordered/partial_received -> received)",
)
async def receive_purchase_order(
    po_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
    operator: Annotated[UserResponse, Depends(require_role("operator"))],
) -> PurchaseOrderOut:
    """Mark the PO as received with a received_at timestamp.

    RBAC: operator+ (M4.2.0-R2); records the acting user in the audit event.
    """
    _reject_status_only_receipt()
    try:
        purchase_order = await supply_chain.receive_purchase_order(
            db,
            workspace_id=workspace_id,
            po_id=po_id,
            trace_id=get_trace_id(),
            caller_user_id=str(getattr(operator, "id", "")),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return PurchaseOrderOut.model_validate(purchase_order)


@router.post(
    "/purchase-orders/{po_id}/cancel",
    response_model=PurchaseOrderOut,
    summary="Cancel a purchase order (draft/approved -> cancelled)",
)
async def cancel_purchase_order(
    po_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
    operator: Annotated[UserResponse, Depends(require_role("operator"))],
) -> PurchaseOrderOut:
    """Cancel the PO from draft or approved.

    RBAC: operator+ (M4.2.0-R2); cancelling a PO is a procurement action and
    records the acting user in the audit event.
    """
    try:
        purchase_order = await supply_chain.cancel_purchase_order(
            db,
            workspace_id=workspace_id,
            po_id=po_id,
            trace_id=get_trace_id(),
            caller_user_id=str(getattr(operator, "id", "")),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return PurchaseOrderOut.model_validate(purchase_order)


# --------------------------------------------------------------------------- #
# Inventory
# --------------------------------------------------------------------------- #


@router.post(
    "/inventory-snapshots",
    response_model=InventoryOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an inventory snapshot",
)
async def create_inventory(
    body: InventoryCreate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> InventoryOut:
    """Create stock for product/location; available = quantity - reserved."""
    try:
        snapshot = await supply_chain.create_inventory(
            db, workspace_id=workspace_id, data=body, trace_id=get_trace_id()
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return InventoryOut.model_validate(snapshot)


@router.get(
    "/inventory-snapshots",
    response_model=list[InventoryOut],
    summary="List inventory snapshots",
)
async def list_inventory(
    _current_user: CurrentUser,
    db: DbSession,
    workspace_id: WorkspaceId,
    location: str | None = Query(default=None, max_length=32),
    product_id: Annotated[UUID | None, Query()] = None,
    limit: int = 50,
) -> list[InventoryOut]:
    """Return inventory snapshots, newest first."""
    rows = await supply_chain.list_inventory(
        db, workspace_id=workspace_id, location=location, product_id=product_id, limit=limit
    )
    return [InventoryOut.model_validate(row) for row in rows]


@router.put(
    "/inventory-snapshots/{inventory_id}",
    response_model=InventoryOut,
    summary="Update an inventory snapshot",
)
async def update_inventory(
    inventory_id: UUID,
    body: InventoryUpdate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> InventoryOut:
    """Adjust stock; available is recomputed when omitted."""
    try:
        snapshot = await supply_chain.update_inventory(
            db,
            workspace_id=workspace_id,
            inventory_id=inventory_id,
            data=body,
            trace_id=get_trace_id(),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return InventoryOut.model_validate(snapshot)


@router.delete(
    "/inventory-snapshots/{inventory_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an inventory snapshot",
    response_model=None,
)
async def delete_inventory(
    inventory_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> None:
    """Delete a snapshot (audited via event)."""
    try:
        await supply_chain.delete_inventory(
            db, workspace_id=workspace_id, inventory_id=inventory_id, trace_id=get_trace_id()
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc


# --------------------------------------------------------------------------- #
# Shipments + logistics events
# --------------------------------------------------------------------------- #


@router.post(
    "/shipments",
    response_model=ShipmentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a shipment record",
)
async def create_shipment(
    body: ShipmentCreate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> ShipmentOut:
    """Record a shipment with carrier/tracking."""
    try:
        shipment = await supply_chain.create_shipment(db, workspace_id=workspace_id, data=body, trace_id=get_trace_id())
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return ShipmentOut.model_validate(shipment)


@router.get(
    "/shipments",
    response_model=list[ShipmentOut],
    summary="List shipments",
)
async def list_shipments(
    _current_user: CurrentUser,
    db: DbSession,
    workspace_id: WorkspaceId,
    status_filter: str | None = Query(default=None, alias="status", max_length=16),
    carrier: str | None = Query(default=None, max_length=64),
    limit: int = 50,
) -> list[ShipmentOut]:
    """Return shipments, newest first, with optional filters."""
    rows = await supply_chain.list_shipments(
        db, workspace_id=workspace_id, status=status_filter, carrier=carrier, limit=limit
    )
    return [ShipmentOut.model_validate(row) for row in rows]


@router.put(
    "/shipments/{shipment_id}",
    response_model=ShipmentOut,
    summary="Update a shipment",
)
async def update_shipment(
    shipment_id: UUID,
    body: ShipmentUpdate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> ShipmentOut:
    """Update status/tracking/delay fields."""
    try:
        shipment = await supply_chain.update_shipment(
            db,
            workspace_id=workspace_id,
            shipment_id=shipment_id,
            data=body,
            trace_id=get_trace_id(),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return ShipmentOut.model_validate(shipment)


@router.post(
    "/shipments/{shipment_id}/events",
    response_model=LogisticsEventOut,
    status_code=status.HTTP_201_CREATED,
    summary="Append a logistics tracking event",
)
async def add_logistics_event(
    shipment_id: UUID,
    body: LogisticsEventCreate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> LogisticsEventOut:
    """Append a tracking event to the shipment."""
    try:
        event = await supply_chain.add_logistics_event(
            db,
            workspace_id=workspace_id,
            shipment_id=shipment_id,
            data=body,
            trace_id=get_trace_id(),
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return LogisticsEventOut.model_validate(event)


@router.get(
    "/shipments/{shipment_id}/events",
    response_model=list[LogisticsEventOut],
    summary="List logistics events for a shipment",
)
async def list_logistics_events(
    _current_user: CurrentUser,
    shipment_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
    limit: int = 100,
) -> list[LogisticsEventOut]:
    """Return tracking events, newest first."""
    rows = await supply_chain.list_logistics_events(db, workspace_id=workspace_id, shipment_id=shipment_id, limit=limit)
    return [LogisticsEventOut.model_validate(row) for row in rows]


@router.delete(
    "/shipments/{shipment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a shipment",
    response_model=None,
)
async def delete_shipment(
    shipment_id: UUID,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> None:
    """Delete a shipment (audited via event)."""
    try:
        await supply_chain.delete_shipment(
            db, workspace_id=workspace_id, shipment_id=shipment_id, trace_id=get_trace_id()
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc


# --------------------------------------------------------------------------- #
# Supply chain knowledge memory
# --------------------------------------------------------------------------- #


@router.post(
    "/supply-chain-knowledge-entries",
    response_model=SupplyChainKnowledgeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a supply chain knowledge entry",
)
async def create_knowledge_entry(
    body: SupplyChainKnowledgeCreate,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> SupplyChainKnowledgeOut:
    """Record a supplier/logistics/delay/quality/risk pattern."""
    try:
        entry = await supply_chain.create_knowledge_entry(
            db, workspace_id=workspace_id, data=body, trace_id=get_trace_id()
        )
    except supply_chain.SupplyChainError as exc:
        raise _http_error(exc) from exc
    return SupplyChainKnowledgeOut.model_validate(entry)


@router.get(
    "/supply-chain-knowledge-entries",
    response_model=list[SupplyChainKnowledgeOut],
    summary="Query supply chain knowledge entries",
)
async def list_knowledge_entries(
    _current_user: CurrentUser,
    db: DbSession,
    workspace_id: WorkspaceId,
    category: str | None = Query(default=None, max_length=64),
    entry_type: str | None = Query(default=None, max_length=32),
    supplier_id: Annotated[UUID | None, Query()] = None,
    product_id: Annotated[UUID | None, Query()] = None,
    limit: int = 100,
) -> list[SupplyChainKnowledgeOut]:
    """Return matching entries, newest first."""
    rows = await supply_chain.list_knowledge_entries(
        db,
        workspace_id=workspace_id,
        category=category,
        entry_type=entry_type,
        supplier_id=supplier_id,
        product_id=product_id,
        limit=limit,
    )
    return [SupplyChainKnowledgeOut.model_validate(row) for row in rows]


# --------------------------------------------------------------------------- #
# Purchase order statistics
# --------------------------------------------------------------------------- #


@router.get(
    "/purchase-orders/stats",
    summary="Get purchase order statistics by supplier",
)
async def get_purchase_order_stats(
    _current_user: CurrentUser,
    db: DbSession,
    workspace_id: WorkspaceId,
) -> dict:
    """Return purchase order statistics grouped by supplier."""
    from sqlalchemy import select

    # 查询所有供应商
    suppliers = (await db.execute(select(Supplier).where(Supplier.workspace_id == workspace_id))).scalars().all()

    # 查询采购订单统计(使用原生SQL)
    result = await db.execute(
        """
        SELECT
            s.id as supplier_id,
            s.code as supplier_code,
            s.name as supplier_name,
            COUNT(po.id) as order_count,
            COALESCE(SUM(po.total), 0) as total_amount,
            COUNT(CASE WHEN po.status = 'received' THEN 1 END) as received_count,
            COUNT(CASE WHEN po.status = 'shipped' THEN 1 END) as shipped_count,
            COUNT(CASE WHEN po.status = 'ordered' THEN 1 END) as ordered_count
        FROM suppliers s
        LEFT JOIN purchase_orders po ON po.supplier_id = s.id
        WHERE s.workspace_id = :workspace_id
        GROUP BY s.id, s.code, s.name
        ORDER BY total_amount DESC
    """,
        {"workspace_id": str(workspace_id)},
    )

    rows = result.fetchall()

    stats = []
    for row in rows:
        stats.append(
            {
                "supplier_id": str(row[0]),
                "supplier_code": row[1],
                "supplier_name": row[2],
                "order_count": row[3],
                "total_amount": float(row[4]) if row[4] else 0,
                "received_count": row[5],
                "shipped_count": row[6],
                "ordered_count": row[7],
            }
        )

    return {
        "total_suppliers": len(suppliers),
        "total_orders": sum(s["order_count"] for s in stats),
        "total_amount": sum(s["total_amount"] for s in stats),
        "by_supplier": stats,
    }


@router.patch(
    "/purchase-orders/{po_id}/status",
    summary="Update purchase order status (canonical state machine only)",
)
async def update_purchase_order_status(
    po_id: str,
    db: DbSession,
    workspace_id: WorkspaceId,
    operator: Annotated[UserResponse, Depends(require_role("operator"))],
    body: dict = Body(...),
) -> dict:
    """Update a purchase order status via the canonical M4.1 state machine.

    Governance (M4.2.0 T0.2): this endpoint no longer performs raw SQL writes.
    Every transition is routed through ``app.services.supply_chain`` so that the
    PO state machine is validated, an audit event is emitted, and the operator
    identity is recorded. ``approved`` is intentionally NOT settable here — it
    must go through the explicit, RBAC-protected approve endpoint so an AI Agent
    can never authorize its own purchase order.
    """
    operator_id = getattr(operator, "email", None) or str(getattr(operator, "id", ""))
    new_status = body.get("status")

    # approved is gated behind the dedicated approve endpoint (explicit approval).
    if new_status == "approved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "状态 'approved' 不能通过此端点设置。请调用 "
                "POST /purchase-orders/{po_id}/approve 走显式审批(记录操作者与审计)。"
            ),
        )

    # Map requested target to the canonical transition functions.
    transitions = {
        "cancelled": supply_chain.cancel_purchase_order,
        "ordered": supply_chain.order_purchase_order,
        "partial_received": supply_chain.partial_receive_purchase_order,
        "received": supply_chain.receive_purchase_order,
    }

    if not new_status or new_status not in transitions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"无效的状态: {new_status}。此端点仅支持 {', '.join(transitions)};"
                f"'approved' 须走 approve 端点。规范状态机见 supply_chain.PO_TRANSITIONS。"
            ),
        )

    transition_fn = transitions[new_status]
    try:
        purchase_order = await transition_fn(
            db,
            workspace_id=workspace_id,
            po_id=UUID(po_id),
            trace_id=get_trace_id(),
            caller_user_id=str(getattr(operator, "id", "")),
        )
    except supply_chain.SupplyChainError as exc:
        # fail-closed: any illegal jump is rejected, never silently applied.
        raise _http_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return {
        "success": True,
        "po_number": purchase_order.po_number,
        "status": purchase_order.status,
        "updated_by": operator_id,
        "message": f"状态已更新为: {purchase_order.status}",
    }
