"""Unified OMS read-only endpoints (R2-C Phase 1-B).

A read-only projection over the authoritative B2C (WooCommerce mirror) and B2B
order tables. GET only by construction: this module registers no write route and
calls no business write service. Nothing here touches ``orders`` /
``b2b_orders`` rows, Outbox, Inbox or EventLog.

Feature-flagged by ``oms_read_enabled`` (default False). When disabled the
routes answer 503 so an accidental enablement is impossible.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.v1.deps import CurrentPrincipal
from app.api.v1.endpoints.auth import require_role
from app.core import csv_safety
from app.core.config import get_settings
from app.core.database import get_db
from app.core.principal import PERM_OMS_BATCH_STATUS, PERM_OMS_EXPORT
from app.core.tracing import get_trace_id
from app.core.workspace import assert_workspace_access, get_workspace_id
from app.models.order import Order
from app.schemas.oms import (
    AllowedTransitionsOut,
    BatchIdempotencyOut,
    BatchOperationChildOut,
    BatchOperationItemListOut,
    BatchOperationItemOut,
    BatchOperationListOut,
    BatchOperationOut,
    BatchRetryIn,
    BatchRetryOut,
    BatchStatusIn,
    BatchStatusItemOut,
    BatchStatusOut,
    StatusDimension,
    StatusHistoryItemOut,
    StatusHistoryOut,
    StatusTransitionIn,
    StatusTransitionOut,
    UnifiedOrderListOut,
    UnifiedOrderOut,
)
from app.schemas.user import UserResponse
from app.services import (
    batch_operation_service,
    oms_service,
    order_batch_service,
    order_status_service,
)

router = APIRouter(prefix="/oms", tags=["oms 统一订单只读视图"])

DbSession = Annotated[AsyncSession, Depends(get_db)]
WorkspaceId = Annotated[UUID, Depends(get_workspace_id)]
# R9: reading the unified order view requires an order-management role; a
# plain authenticated workspace member (default ``viewer``) must not see every
# order just because they share the workspace.
OperatorUser = Annotated[UserResponse, Depends(require_role("operator"))]

SourceType = Literal["b2c_order", "b2b_order"]


def _require_enabled() -> None:
    """Fail closed: a missing/False flag disables the read model."""
    if not get_settings().oms_read_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OMS read model is disabled (OMS_READ_ENABLED=false)",
        )


def _validate_paging(limit: int, offset: int) -> None:
    settings = get_settings()
    if offset > settings.oms_read_max_offset:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"offset exceeds the maximum of {settings.oms_read_max_offset}",
        )
    if limit > settings.oms_read_max_limit:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"limit exceeds the maximum of {settings.oms_read_max_limit}",
        )


@router.get(
    "/orders",
    response_model=UnifiedOrderListOut,
    summary="统一订单列表（只读）",
)
async def list_unified_orders(
    db: DbSession,
    workspace_id: WorkspaceId,
    current_user: OperatorUser,
    status_filter: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    payment_status: Annotated[str | None, Query(max_length=32)] = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = Query(default=50, ge=1),
    offset: int = Query(default=0, ge=0),
    with_items: bool = False,
) -> UnifiedOrderListOut:
    """List B2C + B2B orders as one canonical, read-only view."""
    _require_enabled()
    assert_workspace_access(workspace_id, current_user.role)
    _validate_paging(limit, offset)

    rows, total, sources, errors, partial = await oms_service.list_unified_orders(
        db,
        workspace_id=workspace_id,
        status=status_filter,
        payment_status=payment_status,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
        with_items=with_items,
    )
    return UnifiedOrderListOut(
        items=rows,
        total=total,
        limit=limit,
        offset=offset,
        mapping_version=oms_service.mapping.MAPPING_VERSION,
        sources=sources,
        source_errors=errors,
        partial=partial,
    )


# --------------------------------------------------------------------------- #
# Phase 1-B1: order status operations
#
# The router only validates input, resolves the trusted Principal, calls the
# service and serialises the result. The state machine, the permission
# requirements, the row lock, the audit row, the operation log and the outbox
# event all live in ``order_status_service``; nothing here re-implements a
# business rule. Failures are raised as service errors and mapped to HTTP by the
# handlers registered in ``app.main``.
# --------------------------------------------------------------------------- #

_DIMENSION_FIELDS: dict[str, str] = {
    "order": "status",
    "payment": "payment_status",
    "fulfillment": "fulfillment_status",
}


@router.post(
    "/orders/batch/status",
    response_model=BatchStatusOut,
    status_code=status.HTTP_200_OK,
    summary="Apply one order status transition to many orders",
)
async def transition_order_status_batch(
    body: BatchStatusIn,
    session: DbSession,
    principal: CurrentPrincipal,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", max_length=128)
    ] = None,
) -> BatchStatusOut:
    """Apply one transition to up to 100 orders.

    Each order runs in its own session and its own transaction, so a business
    failure affects only that order. Infrastructure failures, unknown integrity
    conflicts and uncertain commits abort the batch instead of being reported as
    ordinary per-item failures.

    Identity and the audit source come from ``principal``. The batch entry needs
    ``oms.order.batch.status``; every order still passes the service's own
    permission, workspace and state-machine checks, so this gate never replaces
    them.

    ``Idempotency-Key`` is a stable seed, not a batch response cache: it derives
    the audit ``batch_id`` and the per-order keys, but per-order idempotency is
    the only replay guarantee in this phase.
    """
    try:
        order_batch_service.validate_batch_key(idempotency_key)
    except order_batch_service.BatchKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    items = [
        order_batch_service.BatchItemRequest(
            order_id=item.order_id,
            idempotency_key=item.idempotency_key,
        )
        for item in body.items
    ]

    # Reuse the request's engine so tests that override ``get_db`` still work,
    # while each item still gets an isolated session and transaction.
    factory = async_sessionmaker(session.bind, expire_on_commit=False)

    try:
        result = await order_batch_service.transition_batch(
            factory,
            principal=principal,
            items=items,
            dimension=body.dimension,
            target_status=body.target_status,
            expected_current_status=body.expected_current_status,
            reason=body.reason,
            metadata=body.metadata,
            batch_key=idempotency_key,
            trace_id=get_trace_id(),
        )
    except order_batch_service.BatchConflictError as exc:
        # The batch id already describes a different request. Refusing the
        # whole call is what stops a new order from executing under a key that
        # was issued for other content; the response is a batch-level conflict,
        # not a per-item one.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": order_batch_service.BatchConflictError.code,
                "message": str(exc),
                "batch_id": order_batch_service.derive_batch_id(
                    principal.workspace_id, idempotency_key
                )
                if idempotency_key
                else None,
            },
        ) from exc

    return BatchStatusOut(
        batch_id=result.batch_id,
        batch_key=result.batch_key,
        batch_id_stable=result.batch_id_stable,
        retry_safe=result.retry_safe,
        total=result.total,
        processed=result.processed,
        succeeded=result.succeeded,
        failed=result.failed,
        uncertain=result.uncertain,
        skipped=result.skipped,
        aborted=result.aborted,
        abort_reason=result.abort_reason.value if result.abort_reason else None,
        items=[
            BatchStatusItemOut(
                order_id=i.order_id,
                outcome=i.outcome.value,
                from_status=i.from_status,
                to_status=i.to_status,
                history_id=i.history_id,
                replayed=i.replayed,
                error_code=i.error_code,
                http_status=i.http_status,
                detail=i.detail,
                retryable=i.retryable,
            )
            for i in result.items
        ],
        idempotency=BatchIdempotencyOut(
            per_item=True,
            batch_response_cache=False,
            retry_safe=result.retry_safe,
            batch_id_stable=result.batch_id_stable,
        ),
        warnings=result.warnings,
    )

@router.post(
    "/orders/{order_id}/status",
    response_model=StatusTransitionOut,
    status_code=status.HTTP_200_OK,
    summary="Apply one order status transition",
)
async def transition_order_status(
    order_id: UUID,
    body: StatusTransitionIn,
    session: DbSession,
    principal: CurrentPrincipal,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", max_length=128)
    ] = None,
) -> StatusTransitionOut:
    """Move one status dimension of one order to ``target_status``.

    Identity, workspace and the audit ``source`` come from ``principal``; the
    body cannot carry them. The service enforces the fixed permission chain:

    * an ordinary transition needs ``oms.order.status.update``;
    * ``failed -> fulfilling`` additionally needs ``oms.order.recover_failed``;
    * resolving an ``unknown`` status additionally needs
      ``oms.order.manual_override`` and a reason.

    Repeating a request with the same ``Idempotency-Key`` returns the stored
    result instead of applying it twice, and a permission check still runs
    before the replay.
    """
    result = await order_status_service.transition(
        session,
        principal=principal,
        order_id=order_id,
        dimension=body.dimension,
        target_status=body.target_status,
        expected_current_status=body.expected_current_status,
        reason=body.reason,
        metadata=body.metadata,
        idempotency_key=idempotency_key,
        trace_id=get_trace_id(),
        request_id=idempotency_key,
    )
    await session.commit()
    return StatusTransitionOut(
        order_id=result.order_id,
        dimension=result.dimension,
        from_status=result.from_status,
        to_status=result.to_status,
        history_id=result.history_id,
        trace_id=result.trace_id,
        replayed=result.replayed,
    )


@router.get(
    "/orders/{order_id}/status-history",
    response_model=StatusHistoryOut,
    summary="List the append-only status audit for one order",
)
async def get_order_status_history(
    order_id: UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    dimension: StatusDimension | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> StatusHistoryOut:
    rows = await order_status_service.list_status_history(
        session,
        principal=principal,
        order_id=order_id,
        dimension=dimension,
        limit=limit,
    )
    return StatusHistoryOut(
        order_id=order_id,
        limit=limit,
        items=[
            StatusHistoryItemOut(
                id=row.id,
                dimension=row.dimension,
                from_status=row.from_status,
                to_status=row.to_status,
                actor_type=row.actor_type,
                actor_id=row.actor_id,
                source=row.source,
                reason=row.reason,
                request_id=row.request_id,
                trace_id=row.trace_id,
                created_at=row.created_at,
            )
            for row in rows
        ],
    )


@router.get(
    "/orders/{order_id}/allowed-transitions",
    response_model=AllowedTransitionsOut,
    summary="Advisory next states for the UI (not an authorization decision)",
)
async def get_allowed_transitions(
    order_id: UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    dimension: StatusDimension = "order",
) -> AllowedTransitionsOut:
    """Return the legal next states so the UI can render only usable buttons.

    This is advisory. Every ``POST`` re-validates the live row, the workspace,
    the permissions and the business rules; a caller must never treat this list
    as proof that an action will be accepted.
    """
    principal.require("oms.order.status.read")

    # Query with the tenant predicate instead of loading by primary key and
    # comparing afterwards: a foreign-workspace order is then never fetched at
    # all, and absent and foreign are indistinguishable to the caller.
    column = getattr(Order, _DIMENSION_FIELDS[dimension])
    row = (
        await session.execute(
            select(column).where(
                Order.id == order_id,
                Order.workspace_id == principal.workspace_id,
            )
        )
    ).first()
    if row is None:
        raise order_status_service.OrderNotFoundError(str(order_id))

    current = row[0]
    return AllowedTransitionsOut(
        order_id=order_id,
        dimension=dimension,
        current_status=current,
        allowed=order_status_service.allowed_transitions(dimension, current),
    )


@router.get(
    "/orders/{source_type}/{source_id}",
    response_model=UnifiedOrderOut,
    summary="统一订单详情（只读）",
)
async def get_unified_order(
    source_type: SourceType,
    source_id: str,
    db: DbSession,
    workspace_id: WorkspaceId,
    current_user: OperatorUser,
) -> UnifiedOrderOut:
    """Read one order from its authoritative source (workspace-scoped)."""
    _require_enabled()
    assert_workspace_access(workspace_id, current_user.role)
    try:
        parsed = UUID(source_id)
    except (ValueError, AttributeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="source_id must be a UUID",
        ) from exc

    row = await oms_service.get_unified_order(
        db,
        workspace_id=workspace_id,
        source_type=source_type,
        source_id=parsed,
        with_items=True,
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return row


# --- B2-A: bounded CSV export ----------------------------------------------

_EXPORT_COLUMNS = (
    "order_key",
    "source_type",
    "order_number",
    "channel",
    "country",
    "currency",
    "total",
    "order_status",
    "order_status_raw",
    "payment_status",
    "payment_status_raw",
    "fulfillment_status",
    "fulfillment_status_raw",
    "created_at",
    "updated_at",
    "tracking_number",
    "customer_ref",
)

# Untrusted text that begins with these (after leading whitespace) could be
# interpreted as a spreadsheet formula; a leading apostrophe neutralises it.
_FORMULA_PREFIXES = ("=", "+", "-", "@")

_CSV_CHUNK_BYTES = 64 * 1024


def _safe_text(value: object | None) -> str:
    """Neutralise spreadsheet formulas in untrusted text fields.

    Only text fields go through this; numeric fields keep their numeric
    semantics (a legitimate negative total is never prefixed).
    """
    if value is None:
        return ""
    text = str(value)
    stripped = text.lstrip()
    if stripped and stripped[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def _build_csv(
    rows: list,
    errors: dict[str, str],
    partial: bool,
) -> str:
    """Render the export as CSV: UTF-8 BOM added by the caller, CRLF rows."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    if partial:
        # Partial status is decided before streaming starts, so this marker is
        # always consistent with the X-OMS-Partial header. Each unavailable
        # source is paired with its error code (never a stack trace or PII) so
        # an operator can tell why the file is incomplete.
        markers = ",".join(f"{source}={errors[source]}" for source in sorted(errors))
        buffer.write(f"# partial: {markers}\r\n")
    writer.writerow(_EXPORT_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                row.order_key,
                row.source_type,
                _safe_text(row.order_number),
                _safe_text(row.channel),
                _safe_text(row.country),
                _safe_text(row.currency),
                f"{row.total:.2f}",
                _safe_text(row.order_status),
                _safe_text(row.order_status_raw),
                _safe_text(row.payment_status),
                _safe_text(row.payment_status_raw),
                _safe_text(row.fulfillment_status),
                _safe_text(row.fulfillment_status_raw),
                row.created_at.isoformat() if row.created_at else "",
                row.updated_at.isoformat() if row.updated_at else "",
                _safe_text(row.tracking_number),
                _safe_text(row.customer_ref),
            ]
        )
    return buffer.getvalue()


def _stream_bytes(payload: bytes):
    for start in range(0, len(payload), _CSV_CHUNK_BYTES):
        yield payload[start : start + _CSV_CHUNK_BYTES]


@router.get(
    "/orders/export",
    summary="统一订单 CSV 导出（只读）",
    response_class=StreamingResponse,
)
async def export_unified_orders(
    db: DbSession,
    workspace_id: WorkspaceId,
    current_user: OperatorUser,
    status_filter: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    payment_status: Annotated[str | None, Query(max_length=32)] = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> StreamingResponse:
    """Export the unified order view as CSV (bounded, read-only).

    Rows are prefetched up to ``oms_export_max_rows`` before streaming starts so
    the partial status is known when the response begins. Exceeding the cap is a
    400 (never a silently truncated file); both sources failing is a 503 (never
    an empty file that looks successful).
    """
    _require_enabled()
    assert_workspace_access(workspace_id, current_user.role)

    settings = get_settings()
    rows, fetched, errors, partial = await oms_service.collect_export_rows(
        db,
        workspace_id=workspace_id,
        status=status_filter,
        payment_status=payment_status,
        date_from=date_from,
        date_to=date_to,
        max_rows=settings.oms_export_max_rows,
        batch_size=settings.oms_export_batch_size,
    )

    if fetched > settings.oms_export_max_rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(f"export exceeds max_rows={settings.oms_export_max_rows}; " "narrow the filters and retry"),
        )
    if not rows and errors:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="both order sources are unavailable",
        )

    payload = _build_csv(rows, errors, partial).encode("utf-8-sig")
    headers = {
        "Content-Disposition": 'attachment; filename="oms-orders.csv"',
        "X-OMS-Partial": "true" if partial else "false",
    }
    return StreamingResponse(
        _stream_bytes(payload),
        media_type="text/csv; charset=utf-8",
        headers=headers,
    )


# --------------------------------------------------------------------------- #
# Phase 1-B3-A: batch operation queries
# --------------------------------------------------------------------------- #


def _operation_out(
    operation, children, retryable_count
) -> BatchOperationOut:
    """Serialise one operation plus its bounded retry chain."""
    return BatchOperationOut(
        operation_id=operation.id,
        batch_id=operation.batch_id,
        operation_type=operation.operation_type,
        dimension=operation.dimension,
        target_status=operation.target_status,
        expected_current_status=operation.expected_current_status,
        status=operation.status,
        total=operation.total,
        processed=operation.processed,
        succeeded=operation.succeeded,
        failed=operation.failed,
        uncertain=operation.uncertain,
        skipped=operation.skipped,
        not_executed=operation.not_executed,
        abort_reason=operation.abort_reason,
        actor_id=operation.actor_id,
        actor_type=operation.actor_type,
        source=operation.source,
        parent_operation_id=operation.parent_operation_id,
        trace_id=operation.trace_id,
        created_at=operation.created_at,
        completed_at=operation.completed_at,
        children=[
            BatchOperationChildOut(
                operation_id=child.id,
                status=child.status,
                created_at=child.created_at,
            )
            for child in children
        ],
        retryable_count=retryable_count,
    )


def _item_out(item) -> BatchOperationItemOut:
    return BatchOperationItemOut(
        item_id=item.id,
        order_id=item.order_id,
        outcome=item.outcome,
        error_code=item.error_code,
        http_status=item.http_status,
        detail=item.detail,
        retryable=item.retryable,
        from_status=item.from_status,
        to_status=item.to_status,
        history_id=item.history_id,
        replayed=item.replayed,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


@router.get(
    "/batch-operations",
    response_model=BatchOperationListOut,
    summary="List batch operations",
)
async def list_batch_operations(
    session: DbSession,
    principal: CurrentPrincipal,
    status_filter: Annotated[
        Literal["running", "completed", "aborted"] | None,
        Query(alias="status"),
    ] = None,
    operation_type: Annotated[str | None, Query(max_length=32)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> BatchOperationListOut:
    """Page through this workspace's batch operations, newest first.

    Ordering is ``(created_at desc, id desc)`` so paging is stable even when two
    operations share a timestamp.
    """
    principal.require("oms.order.batch.status")

    rows, total = await batch_operation_service.list_operations(
        session,
        workspace_id=principal.workspace_id,
        status=status_filter,
        operation_type=operation_type,
        page=page,
        page_size=page_size,
    )

    items = []
    for row in rows:
        children = await batch_operation_service.list_children(
            session,
            workspace_id=principal.workspace_id,
            operation_id=row.id,
        )
        retryable = await batch_operation_service.count_retryable(
            session,
            workspace_id=principal.workspace_id,
            operation_id=row.id,
        )
        items.append(_operation_out(row, children, retryable))

    return BatchOperationListOut(
        total=total, page=page, page_size=page_size, items=items
    )


@router.get(
    "/batch-operations/{operation_id}",
    response_model=BatchOperationOut,
    summary="Get one batch operation",
)
async def get_batch_operation(
    operation_id: UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> BatchOperationOut:
    """Fetch one operation with its bounded retry chain.

    An operation in another workspace is indistinguishable from a missing one.
    """
    principal.require("oms.order.batch.status")

    operation = await batch_operation_service.get_operation(
        session,
        workspace_id=principal.workspace_id,
        operation_id=operation_id,
    )
    if operation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="batch operation not found",
        )

    children = await batch_operation_service.list_children(
        session,
        workspace_id=principal.workspace_id,
        operation_id=operation.id,
    )
    retryable = await batch_operation_service.count_retryable(
        session,
        workspace_id=principal.workspace_id,
        operation_id=operation.id,
    )
    return _operation_out(operation, children, retryable)


@router.get(
    "/batch-operations/{operation_id}/items",
    response_model=BatchOperationItemListOut,
    summary="List per-order results of a batch operation",
)
async def list_batch_operation_items(
    operation_id: UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    outcome: Annotated[
        Literal[
            "pending",
            "succeeded",
            "failed",
            "uncertain",
            "skipped",
            "not_executed",
        ]
        | None,
        Query(),
    ] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> BatchOperationItemListOut:
    """Page through the per-order outcomes, optionally filtered by outcome.

    The parent is resolved first inside the workspace, so an unknown or foreign
    operation id returns 404 instead of an empty page.
    """
    principal.require("oms.order.batch.status")

    operation = await batch_operation_service.get_operation(
        session,
        workspace_id=principal.workspace_id,
        operation_id=operation_id,
    )
    if operation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="batch operation not found",
        )

    rows, total = await batch_operation_service.list_items(
        session,
        workspace_id=principal.workspace_id,
        operation_id=operation.id,
        outcome=outcome,
        page=page,
        page_size=page_size,
    )

    return BatchOperationItemListOut(
        operation_id=operation.id,
        total=total,
        page=page,
        page_size=page_size,
        items=[_item_out(row) for row in rows],
    )


# --- B3-C: per-item CSV export ----------------------------------------------

#: Fixed column order approved for this export. Nine fields, no more: every
#: additional column is another chance to leak something the reviewer excluded,
#: so the tuple is the single source of truth for both the header and the rows.
_EXPORT_ITEM_COLUMNS = (
    "order_id",
    "outcome",
    "from_status",
    "to_status",
    "error_code",
    "http_status",
    "replayed",
    "retryable",
    "created_at",
)

#: Flush threshold. Rows accumulate until this many bytes are buffered, so a
#: large export becomes a series of chunks instead of one allocation.
_EXPORT_ITEM_CHUNK_BYTES = 64 * 1024


def _export_timestamp(value: datetime | None) -> str:
    """Render a timestamp as ISO 8601 UTC with a ``Z`` suffix.

    A naive value is treated as UTC: the column is ``DateTime(timezone=True)``,
    so a naive value can only come from a backend that dropped the offset, and
    assuming local time would silently shift every row.
    """
    if value is None:
        return ""
    if value.tzinfo is None:
        return value.isoformat(timespec="seconds") + "Z"
    return (
        value.astimezone(UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _export_item_cells(item) -> tuple[object, ...]:
    """One CSV row, in :data:`_EXPORT_ITEM_COLUMNS` order.

    ``created_at`` is the item's own creation time, which the model does carry.
    Nothing here is customer data, the raw batch key, the request fingerprint or
    the redacted ``detail`` text: the export is an audit artefact, not a payload
    dump.
    """
    return (
        item.order_id,
        item.outcome,
        item.from_status,
        item.to_status,
        item.error_code,
        item.http_status,
        "true" if item.replayed else "false",
        "true" if item.retryable else "false",
        _export_timestamp(item.created_at),
    )


async def _stream_export_items(
    session,
    *,
    workspace_id: UUID,
    operation_id: UUID,
):
    """Yield the CSV document in chunks.

    The header is emitted first so even an empty operation produces a valid file
    with the right columns. Rows are pulled from the database in batches while
    the response is being written, so the export never materialises as a list.
    """
    buffer = io.StringIO()
    csv_safety.write_row(buffer, _EXPORT_ITEM_COLUMNS)
    yield csv_safety.UTF8_BOM + csv_safety.drain(buffer)

    async for item in batch_operation_service.iter_export_items(
        session, workspace_id=workspace_id, operation_id=operation_id
    ):
        csv_safety.write_row(buffer, _export_item_cells(item))
        if buffer.tell() >= _EXPORT_ITEM_CHUNK_BYTES:
            yield csv_safety.drain(buffer)

    tail = csv_safety.drain(buffer)
    if tail:
        yield tail


@router.get(
    "/batch-operations/{operation_id}/items/export",
    response_class=StreamingResponse,
    summary="Export the per-order results of a batch operation as CSV",
)
async def export_batch_operation_items(
    operation_id: UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> StreamingResponse:
    """Download one operation's item results as CSV.

    Two permissions are required together — ``oms.order.batch.status`` to read
    the batch and ``oms.order.export`` to take data out of the system — and
    neither substitutes for the other.

    Only a finished operation is exportable. A ``running`` one is refused with
    409 because its item rows are still being written, and a file captured
    mid-flight would look like a final result. ``completed`` and ``aborted`` are
    both final, so both are allowed.

    The row count is checked before streaming starts: an over-limit export fails
    with 413 instead of returning a truncated file that an operator might trust.
    """
    principal.require(PERM_OMS_BATCH_STATUS)
    principal.require(PERM_OMS_EXPORT)

    operation = await batch_operation_service.get_operation(
        session,
        workspace_id=principal.workspace_id,
        operation_id=operation_id,
    )
    if operation is None:
        # A foreign operation is indistinguishable from a missing one.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="batch operation not found",
        )

    if operation.status == "running":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "OPERATION_NOT_COMPLETED",
                "message": (
                    "the operation is still running; export after it reaches "
                    "completed or aborted"
                ),
            },
        )

    total = await batch_operation_service.count_export_items(
        session,
        workspace_id=principal.workspace_id,
        operation_id=operation.id,
    )
    if total > batch_operation_service.MAX_EXPORT_ROWS:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={
                "code": "EXPORT_LIMIT_EXCEEDED",
                "message": (
                    f"this operation has {total} items, above the "
                    f"{batch_operation_service.MAX_EXPORT_ROWS} row export limit"
                ),
            },
        )

    # The filename is derived from the operation id only, so no user-controlled
    # text can reach the Content-Disposition header.
    filename = f"batch-operation-{operation.id}.csv"
    return StreamingResponse(
        _stream_export_items(
            session,
            workspace_id=principal.workspace_id,
            operation_id=operation.id,
        ),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/batch-operations/{operation_id}/retry-failed",
    response_model=BatchRetryOut,
    status_code=status.HTTP_200_OK,
    summary="Retry the failed items of a batch operation",
)
async def retry_failed_batch_operation(
    operation_id: UUID,
    body: BatchRetryIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> BatchRetryOut:
    """Re-run the items that failed in a way that is safe to repeat.

    Only ``failed`` items whose ``retryable`` flag is true are eligible. An
    ``uncertain`` outcome is refused outright: the original attempt may or may
    not have committed, so it has to be verified before anything runs again. The
    same holds for a fresh ``new_batch_key`` or an explicit item list — they are
    all judged by :func:`batch_operation_service.retry_refusal`, so no path can
    talk its way past an unknown commit result.

    The retry is a **new** operation: it gets its own ``batch_id`` derived from
    ``new_batch_key`` and records ``parent_operation_id``. The parent operation
    and its items are only read, never rewritten, so the history of what actually
    happened stays intact.

    ``new_batch_key`` is required and is the request identity. Repeating the same
    key with the same parent and the same item set replays the operation that
    already exists; the same key against different content is a 409. The server
    never invents a key, because that would turn a lost response into a second
    execution of the same order.
    """
    principal.require("oms.order.batch.status")

    # Every refusal below happens before a single order transition runs.
    try:
        selection = await batch_operation_service.select_retryable(
            session,
            workspace_id=principal.workspace_id,
            operation_id=operation_id,
            item_ids=body.item_ids,
        )
    except batch_operation_service.RetrySelectionError as exc:
        if exc.code == "OPERATION_NOT_FOUND":
            # Same answer as a foreign operation: the caller cannot tell the
            # difference between "missing" and "not yours".
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="batch operation not found",
            ) from exc
        code = exc.code.split(":", 1)[0]
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": code, "message": str(exc)},
        ) from exc

    parent = selection.parent
    new_batch_key = body.new_batch_key

    # A retry has to be its own request identity. Comparing the derived batch id
    # rather than the raw string also catches a key that differs only in a way
    # that normalises to the same batch.
    try:
        order_batch_service.validate_batch_key(new_batch_key)
    except order_batch_service.BatchKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_BATCH_KEY", "message": str(exc)},
        ) from exc
    if (
        order_batch_service.derive_batch_id(principal.workspace_id, new_batch_key)
        == parent.batch_id
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "RETRY_REQUIRES_NEW_BATCH_KEY",
                "message": (
                    "a retry must use a new batch key so its audit identity "
                    "is not merged with the original attempt"
                ),
            },
        )

    items = [
        order_batch_service.BatchItemRequest(order_id=row.order_id)
        for row in selection.retryable
    ]
    factory = async_sessionmaker(session.bind, expire_on_commit=False)

    try:
        result = await order_batch_service.transition_batch(
            factory,
            principal=principal,
            items=items,
            # A retry repeats the parent's intent, so the target comes from the
            # parent rather than from the caller.
            dimension=parent.dimension,
            target_status=parent.target_status,
            expected_current_status=parent.expected_current_status,
            # The parent does not store a reason, so a retry does not invent one.
            reason=None,
            batch_key=new_batch_key,
            trace_id=get_trace_id(),
            parent_operation_id=parent.id,
        )
    except order_batch_service.BatchConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": order_batch_service.BatchConflictError.code,
                "message": str(exc),
                "batch_id": order_batch_service.derive_batch_id(
                    principal.workspace_id, new_batch_key
                ),
            },
        ) from exc

    return BatchRetryOut(
        batch_id=result.batch_id,
        batch_key=result.batch_key,
        batch_id_stable=result.batch_id_stable,
        retry_safe=result.retry_safe,
        total=result.total,
        processed=result.processed,
        succeeded=result.succeeded,
        failed=result.failed,
        uncertain=result.uncertain,
        skipped=result.skipped,
        aborted=result.aborted,
        abort_reason=result.abort_reason.value if result.abort_reason else None,
        items=[
            BatchStatusItemOut(
                order_id=i.order_id,
                outcome=i.outcome.value,
                from_status=i.from_status,
                to_status=i.to_status,
                history_id=i.history_id,
                replayed=i.replayed,
                error_code=i.error_code,
                http_status=i.http_status,
                detail=i.detail,
                retryable=i.retryable,
            )
            for i in result.items
        ],
        idempotency=BatchIdempotencyOut(
            per_item=True,
            batch_response_cache=False,
            retry_safe=result.retry_safe,
            batch_id_stable=result.batch_id_stable,
        ),
        warnings=result.warnings,
        operation_id=result.operation_id,
        parent_operation_id=parent.id,
        retried_from=parent.batch_id,
        new_batch_key=new_batch_key,
    )
