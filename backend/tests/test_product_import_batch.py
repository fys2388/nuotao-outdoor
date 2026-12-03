"""Product Batch Import 编排层测试（ChatGPT R1 P4 / PRODUCT-BATCH-IMPORT-MVP）。

覆盖：
- 模型形状（表名 / 状态枚举 / 市场）
- 批次创建幂等（同一 dedupe_key 不重复建批次）
- 商品项建项 + 重复 product 去重
- run_batch 逐项状态推进（mock WC 推送，不真连 WooCommerce）
- 部分失败不阻塞整批 + resume 仅重试失败项
- dry_run 不触发真实 WC 写
- US/DE 独立定价快照
- 参数校验异常（空商品 / 不支持市场 / 空 dedupe_key）

注意：单商品 WC 推送通过 monkeypatch 替换，避免任何生产 WooCommerce POST/PUT。
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# 模型形状
# ---------------------------------------------------------------------------
def test_batch_models_shape_and_enums():
    from app.models.product_import_batch import (
        IMPORT_BATCH_ITEM_STATUSES,
        IMPORT_BATCH_STATUSES,
        IMPORT_MARKETS,
        MarketPriceSnapshot,
        ProductImportBatch,
        ProductImportBatchItem,
    )

    assert ProductImportBatch.__tablename__ == "product_import_batches"
    assert ProductImportBatchItem.__tablename__ == "product_import_batch_items"
    assert MarketPriceSnapshot.__tablename__ == "market_price_snapshots"
    assert set(IMPORT_BATCH_STATUSES) == {
        "pending",
        "running",
        "succeeded",
        "partial",
        "failed",
        "cancelled",
    }
    assert set(IMPORT_BATCH_ITEM_STATUSES) == {
        "pending",
        "running",
        "succeeded",
        "failed",
        "skipped",
    }
    assert set(IMPORT_MARKETS) == {"US", "DE"}


def test_batch_models_exported():
    import app.models as models_pkg

    assert hasattr(models_pkg, "ProductImportBatch")
    assert hasattr(models_pkg, "ProductImportBatchItem")
    assert hasattr(models_pkg, "MarketPriceSnapshot")
    assert "ProductImportBatch" in models_pkg.__all__
    assert "ProductImportBatchItem" in models_pkg.__all__
    assert "MarketPriceSnapshot" in models_pkg.__all__


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
async def _seed_products(db, ws, n: int = 3):
    from app.models.product import Product

    ids = []
    for i in range(n):
        p = Product(
            workspace_id=ws,
            sku=f"SKU-{i:03d}",
            name=f"Product {i}",
            status="draft",
        )
        db.add(p)
        await db.flush()
        ids.append(p.id)
    await db.commit()
    return ids


# ---------------------------------------------------------------------------
# 创建幂等
# ---------------------------------------------------------------------------
async def test_create_batch_idempotent_by_dedupe_key(db_session):
    from app.services.product_import_batch_service import create_batch

    ws = uuid.uuid4()
    ids = await _seed_products(db_session, ws, 2)

    b1, created1 = await create_batch(
        db_session,
        workspace_id=ws,
        product_ids=ids,
        name="Batch A",
        dedupe_key="batch-a-2026-12-03",
        market="US",
    )
    assert created1 is True
    assert b1.total_items == 2

    # 同 dedupe_key 再创建 → 返回已有批次，不重复。
    b2, created2 = await create_batch(
        db_session,
        workspace_id=ws,
        product_ids=ids,
        name="Batch A dup",
        dedupe_key="batch-a-2026-12-03",
        market="US",
    )
    assert created2 is False
    assert b2.id == b1.id


async def test_create_batch_dedupes_duplicate_product_ids(db_session):
    from app.services.product_import_batch_service import create_batch

    ws = uuid.uuid4()
    ids = await _seed_products(db_session, ws, 2)
    duplicated = ids + [ids[0]]  # 重复第一个

    batch, created = await create_batch(
        db_session,
        workspace_id=ws,
        product_ids=duplicated,
        name="B",
        dedupe_key="k1",
        market="US",
    )
    assert created is True
    # 重复 product 去重：2 个唯一商品 → 2 项。
    assert batch.total_items == 2


async def test_create_batch_validation_errors(db_session):
    from app.services.product_import_batch_service import BatchImportError, create_batch

    ws = uuid.uuid4()
    with pytest.raises(BatchImportError) as ei:
        await create_batch(db_session, workspace_id=ws, product_ids=[], name="x", dedupe_key="k", market="US")
    assert ei.value.code == "EMPTY_PRODUCTS"

    with pytest.raises(BatchImportError) as em:
        await create_batch(
            db_session, workspace_id=ws, product_ids=[uuid.uuid4()], name="x", dedupe_key="k", market="FR"
        )
    assert em.value.code == "UNSUPPORTED_MARKET"

    with pytest.raises(BatchImportError) as ek:
        await create_batch(
            db_session, workspace_id=ws, product_ids=[uuid.uuid4()], name="x", dedupe_key="   ", market="US"
        )
    assert ek.value.code == "INVALID_DEDUPE_KEY"


# ---------------------------------------------------------------------------
# run_batch 状态推进（mock WC 推送）
# ---------------------------------------------------------------------------
async def test_run_batch_all_succeed(db_session, monkeypatch):
    from app.services import product_import_batch_service as svc

    ws = uuid.uuid4()
    ids = await _seed_products(db_session, ws, 3)
    batch, _ = await svc.create_batch(
        db_session,
        workspace_id=ws,
        product_ids=ids,
        name="OK",
        dedupe_key="ok-1",
        market="US",
    )

    async def _fake_push(product_id, db_session=None):
        return {"success": True, "woocommerce_id": 9000 + int(str(product_id)[:2], 16) % 100, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push)

    done = await svc.run_batch(db_session, batch_id=batch.id)
    assert done.status == "succeeded"
    assert done.succeeded_items == 3
    assert done.failed_items == 0

    items = await svc.list_batch_items(db_session, batch_id=batch.id)
    assert all(i.status == "succeeded" for i in items)
    assert all(i.wc_action == "create" for i in items)
    # 幂等：重跑不改变已成功计数（已成功项跳过）。
    again = await svc.run_batch(db_session, batch_id=batch.id)
    assert again.succeeded_items == 3


async def test_run_batch_partial_failure_then_resume(db_session, monkeypatch):
    from app.services import product_import_batch_service as svc

    ws = uuid.uuid4()
    ids = await _seed_products(db_session, ws, 3)
    batch, _ = await svc.create_batch(
        db_session,
        workspace_id=ws,
        product_ids=ids,
        name="Mix",
        dedupe_key="mix-1",
        market="US",
    )

    # 第 2 个商品（索引 1）固定失败。
    fail_target = str(ids[1])

    async def _fake_push(product_id, db_session=None):
        if str(product_id) == fail_target:
            return {"success": False, "error": "WC 500 simulated"}
        return {"success": True, "woocommerce_id": 7000, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push)

    done = await svc.run_batch(db_session, batch_id=batch.id)
    assert done.status == "partial"
    assert done.succeeded_items == 2
    assert done.failed_items == 1

    # resume：失败项重试成功 → 批次转 succeeded。
    async def _fake_push_fixed(product_id, db_session=None):
        return {"success": True, "woocommerce_id": 7000, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push_fixed)
    resumed = await svc.resume_batch(db_session, batch_id=done.id)
    assert resumed.status == "succeeded"
    assert resumed.succeeded_items == 3


async def test_run_batch_dry_run_does_not_push_wc(db_session, monkeypatch):
    from app.services import product_import_batch_service as svc

    ws = uuid.uuid4()
    ids = await _seed_products(db_session, ws, 2)
    batch, _ = await svc.create_batch(
        db_session,
        workspace_id=ws,
        product_ids=ids,
        name="Dry",
        dedupe_key="dry-1",
        market="US",
    )

    called = {"n": 0}

    async def _fake_push(product_id, db_session=None):
        called["n"] += 1
        raise AssertionError("dry_run must not call the WC push executor")

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push)

    done = await svc.run_batch(db_session, batch_id=batch.id, dry_run=True)
    assert done.status == "succeeded"
    assert called["n"] == 0
    items = await svc.list_batch_items(db_session, batch_id=batch.id)
    assert all(i.wc_action == "dry_run" for i in items)


async def test_run_batch_missing_product_marked_skipped(db_session, monkeypatch):
    from app.services import product_import_batch_service as svc

    ws = uuid.uuid4()
    ghost = uuid.uuid4()  # 不存在的商品
    batch, _ = await svc.create_batch(
        db_session,
        workspace_id=ws,
        product_ids=[ghost],
        name="Ghost",
        dedupe_key="ghost-1",
        market="US",
    )
    items = await svc.list_batch_items(db_session, batch_id=batch.id)
    assert len(items) == 1
    assert items[0].status == "skipped"


async def test_run_batch_nonexistent_batch_raises(db_session):
    from app.services.product_import_batch_service import BatchImportError, run_batch

    with pytest.raises(BatchImportError) as e:
        await run_batch(db_session, batch_id=uuid.uuid4())
    assert e.value.code == "BATCH_NOT_FOUND"


# ---------------------------------------------------------------------------
# US/DE 独立定价快照
# ---------------------------------------------------------------------------
async def test_market_price_snapshot_us_de_independent(db_session):
    from app.services.product_import_batch_service import upsert_market_price_snapshot

    ws = uuid.uuid4()
    pid = uuid.uuid4()

    us = await upsert_market_price_snapshot(
        db_session,
        workspace_id=ws,
        product_id=pid,
        market="US",
        currency="USD",
        list_price=59.99,
        sale_price=49.99,
        cost_price=18.0,
        meta={"channel": "dtc"},
        source="manual",
    )
    de = await upsert_market_price_snapshot(
        db_session,
        workspace_id=ws,
        product_id=pid,
        market="DE",
        currency="EUR",
        list_price=64.99,
        sale_price=None,
        cost_price=18.0,
        meta={"vat_incl": True},
        source="rule",
    )
    assert us.market == "US" and us.currency == "USD"
    assert str(us.list_price) == "59.99"
    assert de.market == "DE" and de.currency == "EUR"
    assert de.sale_price is None
    # 同 (product, market) upsert 更新而非新增。
    us2 = await upsert_market_price_snapshot(
        db_session,
        workspace_id=ws,
        product_id=pid,
        market="US",
        currency="USD",
        list_price=54.99,
    )
    assert us2.id == us.id
    assert str(us2.list_price) == "54.99"


async def test_market_price_snapshot_unsupported_market(db_session):
    from app.services.product_import_batch_service import (
        BatchImportError,
        upsert_market_price_snapshot,
    )

    with pytest.raises(BatchImportError) as e:
        await upsert_market_price_snapshot(
            db_session,
            workspace_id=uuid.uuid4(),
            product_id=uuid.uuid4(),
            market="JP",
            currency="JPY",
            list_price=1000,
        )
    assert e.value.code == "UNSUPPORTED_MARKET"
