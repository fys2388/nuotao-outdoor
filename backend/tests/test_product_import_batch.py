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
        "prepared",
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

    async def _fake_push(product_id, db_session=None, *, force_status=None):
        # 断言：批次真实写入路径必须强制 draft（绝不自动 publish）。
        assert force_status == "draft", "batch WC write must force status=draft"
        return {"success": True, "woocommerce_id": 9000 + int(str(product_id)[:2], 16) % 100, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push)

    # 默认（不授权写 WC）：仅预检查，商品推进到 prepared，不调用真实 WC 写。
    prepared = await svc.run_batch(db_session, batch_id=batch.id, workspace_id=ws)
    assert prepared.status == "running"  # prepared 视为未终态
    items = await svc.list_batch_items(db_session, batch_id=batch.id)
    assert all(i.status == "prepared" for i in items)
    assert all(i.wc_product_id is None for i in items)

    # Owner 显式授权写 WC（allow_wc_write=True）：真实写入且强制 draft → succeeded。
    done = await svc.run_batch(db_session, batch_id=batch.id, workspace_id=ws, allow_wc_write=True)
    assert done.status == "succeeded"
    assert done.succeeded_items == 3
    assert done.failed_items == 0

    items = await svc.list_batch_items(db_session, batch_id=batch.id)
    assert all(i.status == "succeeded" for i in items)
    assert all(i.wc_action == "create" for i in items)
    # 幂等：重跑不改变已成功计数（已成功项跳过）。
    again = await svc.run_batch(db_session, batch_id=batch.id, workspace_id=ws, allow_wc_write=True)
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

    async def _fake_push(product_id, db_session=None, *, force_status=None):
        assert force_status == "draft", "batch WC write must force status=draft"
        if str(product_id) == fail_target:
            return {"success": False, "error": "WC 500 simulated"}
        return {"success": True, "woocommerce_id": 7000, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push)

    done = await svc.run_batch(db_session, batch_id=batch.id, workspace_id=ws, allow_wc_write=True)
    assert done.status == "partial"
    assert done.succeeded_items == 2
    assert done.failed_items == 1

    # resume：失败项重试成功 → 批次转 succeeded。
    async def _fake_push_fixed(product_id, db_session=None, *, force_status=None):
        assert force_status == "draft"
        return {"success": True, "woocommerce_id": 7000, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push_fixed)
    resumed = await svc.resume_batch(db_session, batch_id=done.id, workspace_id=ws, allow_wc_write=True)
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

    done = await svc.run_batch(db_session, batch_id=batch.id, workspace_id=ws, dry_run=True)
    # P1-2：预演不等于导入成功 → 商品项标记 prepared（非 succeeded），批次保持 running（未终态）。
    assert done.status == "running"
    assert called["n"] == 0
    items = await svc.list_batch_items(db_session, batch_id=batch.id)
    assert all(i.status == "prepared" for i in items)
    assert all(i.wc_action == "dry_run" for i in items)
    assert all(i.wc_product_id is None for i in items)

    # 预演之后仍可正常真实执行（prepared 项不被跳过）。
    async def _fake_push_real(product_id, db_session=None, *, force_status=None):
        assert force_status == "draft"
        return {"success": True, "woocommerce_id": 7100, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push_real)
    real = await svc.run_batch(db_session, batch_id=batch.id, workspace_id=ws, allow_wc_write=True)
    assert real.status == "succeeded"
    assert real.succeeded_items == 2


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
        await run_batch(db_session, batch_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    assert e.value.code == "BATCH_NOT_FOUND"


# ---------------------------------------------------------------------------
# ChatGPT R63-REMEDIATION 新增：跨 Workspace 隔离 + 强制 draft + 默认不写 WC
# ---------------------------------------------------------------------------
async def test_create_batch_rejects_cross_workspace_products(db_session):
    """P0-2：不属于本 workspace 的商品 ID 不得纳入批次（建 skipped 项）。"""
    from app.services.product_import_batch_service import create_batch

    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()
    # 商品属于 ws_b，但批次建在 ws_a。
    ids_b = await _seed_products(db_session, ws_b, 2)

    batch, created = await create_batch(
        db_session,
        workspace_id=ws_a,
        product_ids=ids_b,
        name="Cross",
        dedupe_key="cross-1",
        market="US",
    )
    assert created is True
    items = await db_session.execute(
        __import__("sqlalchemy")
        .select(
            __import__("app.models.product_import_batch", fromlist=["ProductImportBatchItem"]).ProductImportBatchItem
        )
        .where(
            __import__(
                "app.models.product_import_batch", fromlist=["ProductImportBatchItem"]
            ).ProductImportBatchItem.batch_id
            == batch.id
        )
    )
    rows = list(items.scalars().all())
    # 两个跨 workspace 商品都被标记 skipped，绝不进入 pending/prepared。
    assert all(r.status == "skipped" for r in rows)
    assert all("not found in this workspace" in (r.last_error or "") for r in rows)


async def test_run_batch_workspace_mismatch_raises_before_execution(db_session, monkeypatch):
    """P0-2：run/resume 在执行前校验 Workspace 归属，不匹配抛错且不写 WC。"""
    from app.services import product_import_batch_service as svc

    ws = uuid.uuid4()
    other_ws = uuid.uuid4()
    ids = await _seed_products(db_session, ws, 1)
    batch, _ = await svc.create_batch(
        db_session, workspace_id=ws, product_ids=ids, name="Iso", dedupe_key="iso-1", market="US"
    )

    called = {"n": 0}

    async def _fake_push(product_id, db_session=None, *, force_status=None):
        called["n"] += 1
        return {"success": True, "woocommerce_id": 1, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push)

    # 用错误的 workspace 执行 → 抛 WORKSPACE_MISMATCH，且从未调用 WC push。
    with pytest.raises(svc.BatchImportError) as e:
        await svc.run_batch(db_session, batch_id=batch.id, workspace_id=other_ws, allow_wc_write=True)
    assert e.value.code == "WORKSPACE_MISMATCH"
    assert called["n"] == 0

    with pytest.raises(svc.BatchImportError) as e2:
        await svc.resume_batch(db_session, batch_id=batch.id, workspace_id=other_ws, allow_wc_write=True)
    assert e2.value.code == "WORKSPACE_MISMATCH"
    assert called["n"] == 0


async def test_default_run_does_not_call_wc_push(db_session, monkeypatch):
    """P0-1：默认 run/resume（allow_wc_write=False）绝不调用真实 WC 写接口。"""
    from app.services import product_import_batch_service as svc

    ws = uuid.uuid4()
    ids = await _seed_products(db_session, ws, 2)
    batch, _ = await svc.create_batch(
        db_session, workspace_id=ws, product_ids=ids, name="NoWC", dedupe_key="nowc-1", market="US"
    )

    called = {"n": 0}

    async def _fake_push(product_id, db_session=None, *, force_status=None):
        called["n"] += 1
        return {"success": True, "woocommerce_id": 1, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push)

    # 默认 run：不传 allow_wc_write → 不写 WC。
    await svc.run_batch(db_session, batch_id=batch.id, workspace_id=ws)
    assert called["n"] == 0
    items = await svc.list_batch_items(db_session, batch_id=batch.id)
    assert all(i.status == "prepared" for i in items)
    assert all(i.wc_product_id is None for i in items)

    # 默认 resume：同样不写 WC。
    await svc.resume_batch(db_session, batch_id=batch.id, workspace_id=ws)
    assert called["n"] == 0


async def test_active_product_batch_write_forces_draft_never_publish(db_session, monkeypatch):
    """P0-1：Product.status=active 时，批次真实写入仍强制 draft，绝不自动 publish。"""
    from app.models.product import Product
    from app.services import product_import_batch_service as svc

    ws = uuid.uuid4()
    p = Product(workspace_id=ws, sku="SKU-ACTIVE", name="Active Prod", status="active")
    db_session.add(p)
    await db_session.commit()

    batch, _ = await svc.create_batch(
        db_session, workspace_id=ws, product_ids=[p.id], name="Act", dedupe_key="act-1", market="US"
    )

    seen_status = {"v": None}

    async def _fake_push(product_id, db_session=None, *, force_status=None):
        seen_status["v"] = force_status
        # 底层会用 force_status 作为 WC status；断言它绝不是 publish。
        assert force_status != "publish"
        return {"success": True, "woocommerce_id": 555, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push)

    done = await svc.run_batch(db_session, batch_id=batch.id, workspace_id=ws, allow_wc_write=True)
    assert done.status == "succeeded"
    assert seen_status["v"] == "draft"  # 即使本地 active，WC status 强制 draft


async def test_prepared_item_recoverable_after_worker_interrupt(db_session, monkeypatch):
    """P1-2 / 恢复：中断遗留 running 项可在 resume 中重跑；prepared 项可继续真实执行。"""
    from app.services import product_import_batch_service as svc

    ws = uuid.uuid4()
    ids = await _seed_products(db_session, ws, 1)
    batch, _ = await svc.create_batch(
        db_session, workspace_id=ws, product_ids=ids, name="Resume", dedupe_key="res-1", market="US"
    )

    # 模拟 Worker 中断：把项置为 running 后进程退出（此处仅置状态不推进）。
    items = await svc.list_batch_items(db_session, batch_id=batch.id)
    items[0].status = "running"
    await db_session.commit()

    async def _fake_push(product_id, db_session=None, *, force_status=None):
        assert force_status == "draft"
        return {"success": True, "woocommerce_id": 8000, "action": "create"}

    monkeypatch.setattr(svc, "push_product_to_woocommerce", _fake_push)
    resumed = await svc.resume_batch(db_session, batch_id=batch.id, workspace_id=ws, allow_wc_write=True)
    assert resumed.status == "succeeded"
    assert resumed.succeeded_items == 1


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
