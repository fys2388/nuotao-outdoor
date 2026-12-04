"""Product Batch Import 编排层 —— 批次 / 商品项 / 市场定价快照 ORM models.

背景
----
Product Batch Import MVP（ChatGPT Owner Decision R1，P4/PRODUCT-BATCH-IMPORT-MVP）
把"多商品导入 WooCommerce"组织成可追踪、可幂等、可失败恢复的**批次**。

复用边界（不重复开发）
----------------------
* 单商品真正推 WC 的动作**复用**现有
  ``woocommerce_sync_service.push_product_to_woocommerce``（带行锁，防止同一商品
  并发 POST 出重复 WC 商品）。本模块只做**编排**：批次分组、商品级状态、幂等去重、
  失败恢复、US/DE 定价快照，不重写 WooCommerce Connector。
* 现有 ``ListingJob`` 是**单商品上架工单**（含人工终审闸门）。本模块的
  ``ProductImportBatchItem`` 是**批次内一个商品的导入记录**，与 ListingJob 职责互补：
  一个批次包含多个商品项，每个商品项可关联一个 ListingJob（走终审）或直接走
  Draft（按 ChatGPT R2：单商品 Draft 仍需单独批准，本模块默认不自动 Publish、
  不自动建 Draft，仅在显式授权下执行）。

幂等
----
* ``ProductImportBatch.dedupe_key``：批次级幂等键（同一 dedupe_key 的批次不重复创建）。
* ``ProductImportBatchItem.dedupe_key``：商品项级幂等键（同一批次内同一商品不重复导入）。

失败恢复
--------
* 批次可 ``resume``：仅重试 status ∈ {pending, failed} 的商品项，已 succeeded 项跳过。
* 每个商品项记录 attempt_count / last_error / wc_product_id，便于定位与审计。

并发
----
* MVP 阶段按 ChatGPT 授权 **concurrency = 1**（逐个串行推送），由编排服务层控制，
  本模型只存数据。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import AI_JSON, Base, TimestampMixin, WorkspaceMixin

__all__ = [
    "IMPORT_BATCH_ITEM_STATUSES",
    "IMPORT_BATCH_STATUSES",
    "IMPORT_MARKETS",
    "MarketPriceSnapshot",
    "ProductImportBatch",
    "ProductImportBatchItem",
]

# 批次状态（单向推进，failed 可 resume 回 running）。
IMPORT_BATCH_STATUSES: tuple[str, ...] = (
    "pending",  # 已创建，待启动
    "running",  # 编排进行中
    "succeeded",  # 全部商品项终态成功
    "partial",  # 部分 succeeded、部分 failed（有失败但批次结束）
    "failed",  # 全部失败
    "cancelled",  # 人工取消
)

# 商品项状态。
# 注意：`prepared` ≠ `succeeded`。预演（dry-run / 预检查）只把商品项推进到 `prepared`，
# 表示"已通过预检查、具备进入真实导入的资格"，但**尚未**发生任何真实 WooCommerce 写入。
# 真实 WC 写入成功后才标记 `succeeded`（ChatGPT R63-REMEDIATION P1-2：预演成功 ≠ 导入成功）。
IMPORT_BATCH_ITEM_STATUSES: tuple[str, ...] = (
    "pending",  # 待处理
    "running",  # 推送中
    "prepared",  # 预检查/预演通过，待真实导入（尚未写 WC）
    "succeeded",  # 导入成功（WC 已创建/更新）
    "failed",  # 在重试预算内仍失败
    "skipped",  # 跳过（如命中管制关键词 / 重复 / 不满足上架闸门）
)

# 市场（US / DE 独立定价，后续可扩展）。
IMPORT_MARKETS: tuple[str, ...] = ("US", "DE")


class ProductImportBatch(Base, TimestampMixin, WorkspaceMixin):
    """一次多商品导入批次（一行 = 一次导入运行）。"""

    __tablename__ = "product_import_batches"

    id: Mapped[UUID] = mapped_column("id", primary_key=True, default=uuid4)

    # 批次级幂等键：同一 dedupe_key 不重复创建批次（如"2026-12-03 秋冬冲锋衣 12 SKU"）。
    dedupe_key: Mapped[str] = mapped_column("dedupe_key", String(255), nullable=False)

    # 人类可读批次名 / 备注。
    name: Mapped[str] = mapped_column("name", String(255), nullable=False)
    note: Mapped[str | None] = mapped_column("note", Text, nullable=True)

    # 目标市场（US / DE），决定定价快照口径。
    market: Mapped[str] = mapped_column("market", String(8), nullable=False, default="US")

    # 批次状态机。
    status: Mapped[str] = mapped_column("status", String(16), nullable=False, default="pending", index=True)

    # 进度计数（由编排服务维护；succeeded+failed+skipped+pending = total）。
    total_items: Mapped[int] = mapped_column("total_items", Integer, nullable=False, default=0)
    succeeded_items: Mapped[int] = mapped_column("succeeded_items", Integer, nullable=False, default=0)
    failed_items: Mapped[int] = mapped_column("failed_items", Integer, nullable=False, default=0)
    skipped_items: Mapped[int] = mapped_column("skipped_items", Integer, nullable=False, default=0)

    # 并发度（MVP=1）。冗余存储便于审计当时配置。
    concurrency: Mapped[int] = mapped_column("concurrency", Integer, nullable=False, default=1)

    # 触发者 / 链路追踪。
    created_by: Mapped[str] = mapped_column("created_by", String(128), nullable=False, default="dsh")
    trace_id: Mapped[str | None] = mapped_column("trace_id", String(64), nullable=True)

    started_at: Mapped[datetime | None] = mapped_column("started_at", DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column("finished_at", DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # 批次级幂等：同一 workspace + dedupe_key 只允许一个批次。
        UniqueConstraint("workspace_id", "dedupe_key", name="uq_import_batches_ws_dedupe"),
        Index("ix_import_batches_ws_status", "workspace_id", "status"),
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "workspace_id": str(self.workspace_id),
            "dedupe_key": self.dedupe_key,
            "name": self.name,
            "note": self.note,
            "market": self.market,
            "status": self.status,
            "total_items": self.total_items,
            "succeeded_items": self.succeeded_items,
            "failed_items": self.failed_items,
            "skipped_items": self.skipped_items,
            "concurrency": self.concurrency,
            "created_by": self.created_by,
            "trace_id": self.trace_id,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ProductImportBatchItem(Base, TimestampMixin, WorkspaceMixin):
    """批次内一个商品的导入记录（商品级状态 / 幂等 / 失败恢复）。"""

    __tablename__ = "product_import_batch_items"

    id: Mapped[UUID] = mapped_column("id", primary_key=True, default=uuid4)

    batch_id: Mapped[UUID] = mapped_column("batch_id", nullable=False, index=True)
    product_id: Mapped[UUID] = mapped_column("product_id", nullable=False, index=True)

    # 商品项级幂等键：同一批次内同一商品不重复导入。
    dedupe_key: Mapped[str] = mapped_column("dedupe_key", String(255), nullable=False)

    # 提交时刻快照（批次回看不再依赖 product 存在）。
    sku: Mapped[str] = mapped_column("sku", String(64), nullable=False)
    name: Mapped[str] = mapped_column("name", String(255), nullable=False)

    status: Mapped[str] = mapped_column("status", String(16), nullable=False, default="pending", index=True)

    # 可选关联的上架工单（若该商品项走 ListingJob 终审闸门）。
    listing_job_id: Mapped[UUID | None] = mapped_column("listing_job_id", nullable=True)

    # WC 回填。
    wc_product_id: Mapped[int | None] = mapped_column("wc_product_id", nullable=True)
    wc_action: Mapped[str | None] = mapped_column("wc_action", String(16), nullable=True)

    # 重试 / 错误。
    attempt_count: Mapped[int] = mapped_column("attempt_count", Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column("last_error", Text, nullable=True)

    # 推送时刻冻结的 WC payload（审计 + 复现）。
    payload_snapshot: Mapped[dict[str, Any]] = mapped_column("payload_snapshot", AI_JSON, nullable=False, default=dict)

    processed_at: Mapped[datetime | None] = mapped_column("processed_at", DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # 商品项级幂等：同一批次 + dedupe_key 只允许一个商品项。
        UniqueConstraint("batch_id", "dedupe_key", name="uq_import_batch_items_batch_dedupe"),
        Index("ix_import_batch_items_batch_status", "batch_id", "status"),
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "workspace_id": str(self.workspace_id),
            "batch_id": str(self.batch_id),
            "product_id": str(self.product_id),
            "dedupe_key": self.dedupe_key,
            "sku": self.sku,
            "name": self.name,
            "status": self.status,
            "listing_job_id": str(self.listing_job_id) if self.listing_job_id else None,
            "wc_product_id": self.wc_product_id,
            "wc_action": self.wc_action,
            "attempt_count": self.attempt_count,
            "last_error": self.last_error,
            "payload_snapshot": self.payload_snapshot or {},
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class MarketPriceSnapshot(Base, TimestampMixin, WorkspaceMixin):
    """市场定价快照（US / DE 独立定价，决策时刻冻结）。

    US 与 DE 是两个独立站点/市场，价格、税费、运费口径不同，因此**按 (product, market)
    维度各存一行快照**，禁止用一个字段同时表达两市场。
    """

    __tablename__ = "market_price_snapshots"

    id: Mapped[UUID] = mapped_column("id", primary_key=True, default=uuid4)

    product_id: Mapped[UUID] = mapped_column("product_id", nullable=False, index=True)

    # 市场（US / DE）。同一商品可同时有 US、DE 两行快照。
    market: Mapped[str] = mapped_column("market", String(8), nullable=False, index=True)

    # 价格字段（Numeric 精确存储，避免浮点误差）。货币随市场：US=USD, DE=EUR。
    currency: Mapped[str] = mapped_column("currency", String(8), nullable=False, default="USD")
    list_price: Mapped[Decimal | None] = mapped_column("list_price", Numeric(12, 2), nullable=True)
    sale_price: Mapped[Decimal | None] = mapped_column("sale_price", Numeric(12, 2), nullable=True)
    cost_price: Mapped[Decimal | None] = mapped_column("cost_price", Numeric(12, 2), nullable=True)

    # 结构化附加信息（税费/运费/汇率/来源）。
    meta: Mapped[dict[str, Any]] = mapped_column("meta", AI_JSON, nullable=False, default=dict)

    # 快照来源（manual / rule / ai_suggestion）与备注。
    source: Mapped[str] = mapped_column("source", String(32), nullable=False, default="manual")
    note: Mapped[str | None] = mapped_column("note", Text, nullable=True)

    __table_args__ = (
        # 同一 (product, market) 唯一：US / DE 各存一行最新快照。
        # P1-4：只保留这一个唯一约束，与 Alembic 迁移 0092 一致；移除早期多余的
        # partial 唯一索引（postgresql_where=TRUE），避免 ORM 与迁移定义不一致。
        UniqueConstraint("product_id", "market", name="uq_market_price_product_market"),
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "workspace_id": str(self.workspace_id),
            "product_id": str(self.product_id),
            "market": self.market,
            "currency": self.currency,
            "list_price": str(self.list_price) if self.list_price is not None else None,
            "sale_price": str(self.sale_price) if self.sale_price is not None else None,
            "cost_price": str(self.cost_price) if self.cost_price is not None else None,
            "meta": self.meta or {},
            "source": self.source,
            "note": self.note,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
