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
from datetime import datetime  # noqa: TC003 - FastAPI resolves query annotations at runtime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.auth import require_role
from app.core.config import get_settings
from app.core.database import get_db
from app.core.workspace import assert_workspace_access, get_workspace_id
from app.schemas.oms import UnifiedOrderListOut, UnifiedOrderOut
from app.schemas.user import UserResponse
from app.services import oms_service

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
