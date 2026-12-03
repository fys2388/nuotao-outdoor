"""Product Batch Import 编排层 API（ChatGPT R1 P4 / PRODUCT-BATCH-IMPORT-MVP）。

提供：
- POST /product-import-batches              创建批次（幂等，by dedupe_key）
- GET  /product-import-batches              列批次
- GET  /product-import-batches/{id}         查批次（含商品项）
- POST /product-import-batches/{id}/run     执行批次（并发=1，逐项推 WC）
- POST /product-import-batches/{id}/resume  恢复批次（仅重试 pending/failed）
- POST /product-import-batches/{id}/cancel  取消批次

安全边界：本层**不自动 Publish、不自动建 WC Draft、不跑生产 Migration**——
真正 WC 写仍走 push_product_to_woocommerce（其内部按 ListingJob/闸门语义）。
批量 Publish / 单商品 Draft 需 Owner 单独批准，不在本编排路径默认执行。
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.auth import get_current_user, get_current_workspace_id
from app.core.database import get_db
from app.models.product_import_batch import ProductImportBatch
from app.schemas.user import UserResponse
from app.services.product_import_batch_service import (
    BatchImportError,
    create_batch,
    get_batch,
    list_batch_items,
    resume_batch,
    run_batch,
)

router = APIRouter(prefix="/product-import-batches", tags=["product-import-batches"])

DBSession = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[UserResponse, Depends(get_current_user)]
WorkspaceId = Annotated[UUID, Depends(get_current_workspace_id)]


# ---------------------------------------------------------------------------
# 请求 / 响应 schema
# ---------------------------------------------------------------------------
class BatchCreateRequest(BaseModel):
    """创建批次入参。"""

    product_ids: list[UUID] = Field(..., min_length=1, description="要导入的商品 ID 列表")
    name: str = Field(..., min_length=1, max_length=255)
    dedupe_key: str = Field(..., min_length=1, max_length=255, description="批次级幂等键")
    market: str = Field(default="US", description="目标市场：US / DE")
    note: str | None = Field(default=None, max_length=2000)
    concurrency: int = Field(default=1, ge=1, le=4, description="MVP 固定 1")


class BatchItemOut(BaseModel):
    """商品项出参。"""

    id: str
    product_id: str
    sku: str
    name: str
    status: str
    wc_product_id: int | None
    wc_action: str | None
    attempt_count: int
    last_error: str | None

    model_config = {"from_attributes": True}


class BatchOut(BaseModel):
    """批次出参。"""

    id: str
    dedupe_key: str
    name: str
    market: str
    status: str
    total_items: int
    succeeded_items: int
    failed_items: int
    skipped_items: int
    concurrency: int
    created_by: str
    note: str | None

    model_config = {"from_attributes": True}


class BatchRunRequest(BaseModel):
    """执行批次入参。"""

    dry_run: bool = Field(default=False, description="仅编排不真正推 WC")


def _batch_to_out(b: ProductImportBatch) -> BatchOut:
    return BatchOut(
        id=str(b.id),
        dedupe_key=b.dedupe_key,
        name=b.name,
        market=b.market,
        status=b.status,
        total_items=b.total_items,
        succeeded_items=b.succeeded_items,
        failed_items=b.failed_items,
        skipped_items=b.skipped_items,
        concurrency=b.concurrency,
        created_by=b.created_by,
        note=b.note,
    )


def _map_batch_error(e: BatchImportError) -> HTTPException:
    status = {
        "BATCH_NOT_FOUND": 404,
        "BATCH_CANCELLED": 409,
        "BATCH_RUNNING": 409,
        "WORKSPACE_MISMATCH": 403,
        "UNSUPPORTED_MARKET": 400,
        "EMPTY_PRODUCTS": 422,
        "INVALID_DEDUPE_KEY": 422,
    }.get(e.code, 400)
    return HTTPException(status_code=status, detail={"code": e.code, "message": e.message})


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@router.post("", response_model=BatchOut, summary="创建导入批次（幂等）")
async def create_import_batch(
    req: BatchCreateRequest,
    db: DBSession,
    workspace_id: WorkspaceId,
    _user: CurrentUser,
) -> BatchOut:
    try:
        batch, _created = await create_batch(
            db,
            workspace_id=workspace_id,
            product_ids=req.product_ids,
            name=req.name,
            dedupe_key=req.dedupe_key,
            market=req.market,
            note=req.note,
            created_by=getattr(_user, "email", "api"),
            concurrency=req.concurrency,
        )
    except BatchImportError as e:
        raise _map_batch_error(e) from e
    return _batch_to_out(batch)


@router.get("", summary="列导入批次")
async def list_import_batches(
    db: DBSession,
    workspace_id: WorkspaceId,
    _user: CurrentUser,
    status: str | None = Query(default=None, description="按 status 过滤"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    stmt = (
        select(ProductImportBatch)
        .where(ProductImportBatch.workspace_id == workspace_id)
        .order_by(ProductImportBatch.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if status:
        stmt = stmt.where(ProductImportBatch.status == status)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "code": "OK",
        "message": "ok",
        "data": {"items": [_batch_to_out(b).model_dump() for b in rows], "count": len(rows)},
        "trace_id": None,
    }


@router.get("/{batch_id}", summary="查导入批次（含商品项）")
async def get_import_batch(
    batch_id: UUID,
    db: DBSession,
    workspace_id: WorkspaceId,
    _user: CurrentUser,
) -> dict[str, Any]:
    batch = await get_batch(db, batch_id=batch_id)
    if batch is None or batch.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail={"code": "BATCH_NOT_FOUND", "message": "not found"})
    items = await list_batch_items(db, batch_id=batch.id)
    return {
        "code": "OK",
        "message": "ok",
        "data": {
            "batch": _batch_to_out(batch).model_dump(),
            "items": [
                BatchItemOut(
                    id=str(i.id),
                    product_id=str(i.product_id),
                    sku=i.sku,
                    name=i.name,
                    status=i.status,
                    wc_product_id=i.wc_product_id,
                    wc_action=i.wc_action,
                    attempt_count=i.attempt_count,
                    last_error=i.last_error,
                ).model_dump()
                for i in items
            ],
        },
        "trace_id": None,
    }


@router.post("/{batch_id}/run", response_model=BatchOut, summary="执行批次（并发=1，默认仅预检查不写 WC）")
async def run_import_batch(
    batch_id: UUID,
    db: DBSession,
    workspace_id: WorkspaceId,
    _user: CurrentUser,
    req: BatchRunRequest | None = None,
) -> BatchOut:
    dry_run = bool(req.dry_run) if req else False
    # P0-2：把 workspace_id 传入服务，在执行任何改变状态/触发外部请求的动作之前
    # 先完成 Workspace 所有权校验（run_batch 内部最先校验，不匹配抛 WORKSPACE_MISMATCH）。
    # P0-1：不通过 API 开启真实 WC 写入（allow_wc_write 恒为 False），默认仅预检查，
    # 商品项推进到 prepared，绝不调用真实 WC 写接口、绝不自动 Publish。
    try:
        batch = await run_batch(
            db,
            batch_id=batch_id,
            workspace_id=workspace_id,
            dry_run=dry_run,
            allow_wc_write=False,
        )
    except BatchImportError as e:
        raise _map_batch_error(e) from e
    return _batch_to_out(batch)


@router.post("/{batch_id}/resume", response_model=BatchOut, summary="恢复批次（默认仅预检查不写 WC）")
async def resume_import_batch(
    batch_id: UUID,
    db: DBSession,
    workspace_id: WorkspaceId,
    _user: CurrentUser,
) -> BatchOut:
    # P0-2：先校验 Workspace 所有权再执行；P0-1：默认不写 WC。
    try:
        batch = await resume_batch(
            db,
            batch_id=batch_id,
            workspace_id=workspace_id,
            allow_wc_write=False,
        )
    except BatchImportError as e:
        raise _map_batch_error(e) from e
    return _batch_to_out(batch)


@router.post("/{batch_id}/cancel", response_model=BatchOut, summary="取消批次")
async def cancel_import_batch(
    batch_id: UUID,
    db: DBSession,
    workspace_id: WorkspaceId,
    _user: CurrentUser,
) -> BatchOut:
    batch = await get_batch(db, batch_id=batch_id)
    if batch is None or batch.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail={"code": "BATCH_NOT_FOUND", "message": "not found"})
    if batch.status in ("succeeded", "partial", "failed"):
        raise HTTPException(status_code=409, detail={"code": "BATCH_TERMINAL", "message": "batch already terminal"})
    batch.status = "cancelled"
    await db.commit()
    await db.refresh(batch)
    return _batch_to_out(batch)
