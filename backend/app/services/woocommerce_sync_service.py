"""
WooCommerce 数据同步服务
从 WooCommerce API 获取订单、产品、客户数据，转换为系统内部格式
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import requests
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import consolidation_service
from app.services.customer_identity_service import (
    CustomerIdentityConflictError,
    ensure_account_for_identity,
)
from app.services.product_content_service import (
    get_approved_localization,
    localization_values,
    normalize_image_urls,
    product_media_images,
    target_language_for_market,
)

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "woocommerce_sync",
)

# WooCommerce API config.
# Prefer app.core.config settings (pydantic loads .env); os.getenv is only a
# fallback for deployments that inject real process environment variables.
# Why this matters: pydantic's env_file does NOT populate os.environ, so a
# .env-only setup left os.getenv empty and S11 WC_SYNC silently pushed without
# credentials.
from app.core.config import get_settings as _get_settings

_wc_settings = _get_settings()

WC_URL = (_wc_settings.woocommerce_base_url or "") or os.getenv("WOOCOMMERCE_URL", "") or "https://nuotaooutdoor.com"
WC_CONSUMER_KEY = (_wc_settings.woocommerce_consumer_key or "") or os.getenv("WOOCOMMERCE_CONSUMER_KEY", "")
WC_CONSUMER_SECRET = (_wc_settings.woocommerce_consumer_secret or "") or os.getenv("WOOCOMMERCE_CONSUMER_SECRET", "")


def _ensure_data_dir() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)


def _get_wc_headers() -> dict[str, str]:
    return {
        "Content-Type": "application/json",
    }


def _get_wc_auth() -> tuple[str, str]:
    return (WC_CONSUMER_KEY, WC_CONSUMER_SECRET)


def fetch_woocommerce_orders(
    per_page: int = 100,
    page: int = 1,
    status: str = "any",
    date_after: str | None = None,
    date_before: str | None = None,
) -> dict[str, Any]:
    """
    从 WooCommerce 获取订单列表

    Args:
        per_page: 每页数量（最大 100）
        page: 页码
        status: 订单状态（any/pending/processing/on-hold/completed/cancelled/refunded/failed）
        date_after: 开始日期（YYYY-MM-DD）
        date_before: 结束日期（YYYY-MM-DD）

    Returns:
        订单数据和分页信息
    """
    url = f"{WC_URL}/wp-json/wc/v3/orders"
    params = {
        "per_page": min(per_page, 100),
        "page": page,
        "status": status,
    }
    if date_after:
        params["date_after"] = date_after
    if date_before:
        params["date_before"] = date_before

    try:
        response = requests.get(
            url,
            auth=_get_wc_auth(),
            headers=_get_wc_headers(),
            params=params,
            timeout=30,
        )
        response.raise_for_status()

        orders = response.json()
        total_pages = int(response.headers.get("X-WP-TotalPages", 1))
        total_orders = int(response.headers.get("X-WP-Total", 0))

        return {
            "success": True,
            "orders": orders,
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total_pages": total_pages,
                "total_orders": total_orders,
            },
        }
    except requests.exceptions.RequestException as e:
        logger.error("Failed to fetch WooCommerce orders: %s", str(e))
        return {
            "success": False,
            "error": str(e),
            "orders": [],
            "pagination": {"page": page, "per_page": per_page, "total_pages": 0, "total_orders": 0},
        }


def fetch_woocommerce_order_by_id(order_id: int) -> dict[str, Any]:
    """
    根据订单ID从WooCommerce获取单个订单详情

    Args:
        order_id: WooCommerce订单ID

    Returns:
        订单详情数据
    """
    url = f"{WC_URL}/wp-json/wc/v3/orders/{order_id}"

    try:
        response = requests.get(
            url,
            auth=_get_wc_auth(),
            headers=_get_wc_headers(),
            timeout=30,
        )
        response.raise_for_status()

        order = response.json()
        return {
            "success": True,
            "order": order,
        }
    except requests.exceptions.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            return {
                "success": False,
                "error": f"WooCommerce订单 {order_id} 不存在",
                "order": None,
            }
        logger.error("Failed to fetch WooCommerce order %s: %s", order_id, str(e))
        return {
            "success": False,
            "error": str(e),
            "order": None,
        }
    except requests.exceptions.RequestException as e:
        logger.error("Failed to fetch WooCommerce order %s: %s", order_id, str(e))
        return {
            "success": False,
            "error": str(e),
            "order": None,
        }


def fetch_woocommerce_products(
    per_page: int = 100,
    page: int = 1,
    status: str = "any",
) -> dict[str, Any]:
    """从 WooCommerce 获取产品列表。

    ``status`` 默认 "any"：WooCommerce 的 "any" 含 draft/publish/pending，
    排除 trash 与 private。

    早期默认 "publish"，但 prod 店铺所有在售产品都还是 draft 状态
    （publish 计数为 0），导致该接口长期返回空列表 —— 产品同步和库存同步
    实际从未同步过任何产品。按 sku 映射后的 status 由
    convert_wc_product_to_internal 决定，不会把 draft 误提成 active。
    """
    url = f"{WC_URL}/wp-json/wc/v3/products"
    params = {"per_page": min(per_page, 100), "page": page, "status": status}

    try:
        response = requests.get(url, auth=_get_wc_auth(), headers=_get_wc_headers(), params=params, timeout=30)
        response.raise_for_status()
        products = response.json()
        total_pages = int(response.headers.get("X-WP-TotalPages", 1))
        total_products = int(response.headers.get("X-WP-Total", 0))

        return {
            "success": True,
            "products": products,
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total_pages": total_pages,
                "total_products": total_products,
            },
        }
    except requests.exceptions.RequestException as e:
        logger.error("Failed to fetch WooCommerce products: %s", str(e))
        return {
            "success": False,
            "error": str(e),
            "products": [],
            "pagination": {"page": page, "per_page": per_page, "total_pages": 0, "total_products": 0},
        }


def convert_wc_order_to_internal(wc_order: dict[str, Any]) -> dict[str, Any]:
    """
    将 WooCommerce 订单转换为系统内部格式

    Args:
        wc_order: WooCommerce 订单数据

    Returns:
        系统内部格式的订单数据
    """
    line_items = wc_order.get("line_items", [])
    total_items = sum(item.get("quantity", 0) for item in line_items)
    total_amount = float(wc_order.get("total", 0))
    customer_email = wc_order.get("billing", {}).get("email", "")
    customer_id = wc_order.get("customer_id", 0)
    is_new_customer = customer_id == 0  # 简化判断：guest checkout 视为新客户

    return {
        "order_id": str(wc_order.get("id", "")),
        "order_number": wc_order.get("number", ""),
        "status": wc_order.get("status", ""),
        "currency": wc_order.get("currency", "USD"),
        "total_amount": total_amount,
        "subtotal": float(wc_order.get("subtotal", 0)),
        "total_tax": float(wc_order.get("total_tax", 0)),
        "shipping_total": float(wc_order.get("shipping_total", 0)),
        "discount_total": float(wc_order.get("discount_total", 0)),
        "items_count": total_items,
        "line_items": [
            {
                "product_id": item.get("product_id"),
                "name": item.get("name"),
                "sku": item.get("sku", ""),
                "quantity": item.get("quantity", 0),
                "price": float(item.get("price", 0)),
                "total": float(item.get("total", 0)),
            }
            for item in line_items
        ],
        "customer": {
            "customer_id": customer_id,
            "email": customer_email,
            "first_name": wc_order.get("billing", {}).get("first_name", ""),
            "last_name": wc_order.get("billing", {}).get("last_name", ""),
            "phone": wc_order.get("billing", {}).get("phone", ""),
            "country": wc_order.get("billing", {}).get("country", ""),
            "city": wc_order.get("billing", {}).get("city", ""),
        },
        "shipping_address": {
            "first_name": wc_order.get("shipping", {}).get("first_name", ""),
            "last_name": wc_order.get("shipping", {}).get("last_name", ""),
            "address_1": wc_order.get("shipping", {}).get("address_1", ""),
            "city": wc_order.get("shipping", {}).get("city", ""),
            "state": wc_order.get("shipping", {}).get("state", ""),
            "postcode": wc_order.get("shipping", {}).get("postcode", ""),
            "country": wc_order.get("shipping", {}).get("country", ""),
        },
        "payment_method": wc_order.get("payment_method", ""),
        "payment_method_title": wc_order.get("payment_method_title", ""),
        "date_created": wc_order.get("date_created", ""),
        "date_modified": wc_order.get("date_modified", ""),
        "date_completed": wc_order.get("date_completed", ""),
        "is_new_customer": is_new_customer,
    }


def sync_orders_to_dashboard(
    days: int = 30,
    max_orders: int = 500,
) -> dict[str, Any]:
    """
    同步 WooCommerce 订单到经营看板格式

    Args:
        days: 同步最近多少天的订单
        max_orders: 最大同步订单数

    Returns:
        同步结果和统计数据
    """
    _ensure_data_dir()
    now = datetime.utcnow()
    date_after = (now - timedelta(days=days)).strftime("%Y-%m-%d")

    all_orders = []
    page = 1
    total_fetched = 0

    while total_fetched < max_orders:
        result = fetch_woocommerce_orders(
            per_page=100,
            page=page,
            status="completed",
            date_after=date_after,
        )

        if not result["success"]:
            break

        orders = result["orders"]
        if not orders:
            break

        all_orders.extend(orders)
        total_fetched += len(orders)
        page += 1

        if page > result["pagination"]["total_pages"]:
            break

    # 转换为内部格式
    internal_orders = [convert_wc_order_to_internal(order) for order in all_orders]

    # 计算统计数据
    total_revenue = sum(o["total_amount"] for o in internal_orders)
    total_orders_count = len(internal_orders)
    total_items = sum(o["items_count"] for o in internal_orders)
    avg_order_value = total_revenue / total_orders_count if total_orders_count > 0 else 0
    new_customers = sum(1 for o in internal_orders if o["is_new_customer"])
    refunded_orders = sum(1 for o in internal_orders if o["status"] == "refunded")

    # 按国家统计
    country_stats: dict[str, dict[str, Any]] = {}
    for order in internal_orders:
        country = order["customer"]["country"] or "Unknown"
        if country not in country_stats:
            country_stats[country] = {"orders": 0, "revenue": 0}
        country_stats[country]["orders"] += 1
        country_stats[country]["revenue"] += order["total_amount"]

    # 按产品统计
    product_stats: dict[str, dict[str, Any]] = {}
    for order in internal_orders:
        for item in order["line_items"]:
            sku = item["sku"] or item["name"]
            if sku not in product_stats:
                product_stats[sku] = {"name": item["name"], "quantity": 0, "revenue": 0}
            product_stats[sku]["quantity"] += item["quantity"]
            product_stats[sku]["revenue"] += item["total"]

    # 保存同步数据
    sync_id = str(uuid4())
    sync_data = {
        "id": sync_id,
        "sync_time": now.isoformat(),
        "date_range": {"start": date_after, "end": now.strftime("%Y-%m-%d")},
        "total_orders": total_orders_count,
        "total_revenue": round(total_revenue, 2),
        "total_items": total_items,
        "avg_order_value": round(avg_order_value, 2),
        "new_customers": new_customers,
        "refunded_orders": refunded_orders,
        "country_stats": country_stats,
        "top_products": sorted(product_stats.values(), key=lambda x: x["revenue"], reverse=True)[:10],
        "orders": internal_orders,
    }

    path = os.path.join(DATA_DIR, f"sync_{sync_id}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sync_data, f, indent=2, ensure_ascii=False, default=str)

    logger.info("WooCommerce orders synced: id=%s, orders=%d, revenue=%.2f", sync_id, total_orders_count, total_revenue)

    return {
        "success": True,
        "sync_id": sync_id,
        "total_orders": total_orders_count,
        "total_revenue": round(total_revenue, 2),
        "total_items": total_items,
        "avg_order_value": round(avg_order_value, 2),
        "new_customers": new_customers,
        "countries_count": len(country_stats),
        "products_count": len(product_stats),
        "message": f"成功同步 {total_orders_count} 个订单，总收入 ${total_revenue:,.2f}",
    }


def get_sync_status() -> dict[str, Any]:
    """获取 WooCommerce 数据同步状态"""
    return {
        "status": "ready",
        "woocommerce_url": WC_URL,
        "features": [
            "order_sync",
            "product_sync",
            "customer_sync",
            "revenue_analytics",
            "product_performance",
            "country_breakdown",
            "dashboard_integration",
        ],
        "note": "WooCommerce data sync service is ready. Syncs real order data from WooCommerce to dashboard, weekly report, and alert system.",
    }


# --------------------------------------------------------------------------- #
# 产品同步到数据库
# --------------------------------------------------------------------------- #


def convert_wc_product_to_internal(wc_product: dict[str, Any]) -> dict[str, Any]:
    """将 WooCommerce 产品转换为系统内部格式。

    Args:
        wc_product: WooCommerce 产品数据

    Returns:
        系统内部格式的产品数据
    """
    # 提取类别
    categories = wc_product.get("categories", [])
    category = categories[0].get("name", "") if categories else None

    # 提取标签
    tags = [tag.get("name", "") for tag in wc_product.get("tags", []) if tag.get("name")]

    # 提取属性
    attributes = {}
    for attr in wc_product.get("attributes", []):
        attr_name = attr.get("name", "")
        attr_options = attr.get("options", [])
        if attr_name:
            attributes[attr_name] = attr_options if len(attr_options) > 1 else attr_options[0] if attr_options else ""

    # 提取尺寸
    dimensions = wc_product.get("dimensions", {})
    dim_dict = {}
    if dimensions.get("length"):
        dim_dict["length"] = dimensions["length"]
    if dimensions.get("width"):
        dim_dict["width"] = dimensions["width"]
    if dimensions.get("height"):
        dim_dict["height"] = dimensions["height"]

    # 提取重量（WooCommerce 默认单位可能是 kg 或 g，这里假设是 kg）
    weight = wc_product.get("weight")
    weight_kg = None
    if weight:
        try:
            weight_kg = float(weight)
        except (ValueError, TypeError):
            weight_kg = None

    # 状态映射
    wc_status = wc_product.get("status", "draft")
    # 只用于新建产品的初始 status；本地已存在产品的 status 由本地审核流维护，
    # 反向同步不应把 WC 端 status 覆盖过去（否则人工在 WP 端改状态会冲掉本地
    # V3 审核结果）。WC 端的原始状态另存入 meta["woocommerce_status"] 供追溯。
    status_map = {
        "publish": "active",
        "draft": "draft",
        "pending": "draft",
        "private": "draft",
    }
    status = status_map.get(wc_status, "draft")
    wc_status_raw = wc_status

    # 元数据（价格、库存等）
    meta = {
        "woocommerce_id": wc_product.get("id"),
        "woocommerce_slug": wc_product.get("slug"),
        "price": wc_product.get("price"),
        "regular_price": wc_product.get("regular_price"),
        "sale_price": wc_product.get("sale_price"),
        "stock_quantity": wc_product.get("stock_quantity"),
        "manage_stock": wc_product.get("manage_stock"),
        "stock_status": wc_product.get("stock_status"),
        "in_stock": wc_product.get("in_stock"),
        "total_sales": wc_product.get("total_sales"),
        "average_rating": wc_product.get("average_rating"),
        "rating_count": wc_product.get("rating_count"),
        "product_type": wc_product.get("type"),
    }
    images = normalize_image_urls(wc_product.get("images"))
    if images:
        meta["media"] = {
            "images": images,
            "main_image": images[0],
            "gallery_images": images[1:],
        }

    # 清理空值
    meta = {k: v for k, v in meta.items() if v is not None}

    return {
        "sku": wc_product.get("sku", f"wc-{wc_product.get('id', '')}"),
        "name": wc_product.get("name", ""),
        "description": (wc_product.get("description") or "")[:2000],
        "category": category,
        "brand": None,  # WooCommerce 默认没有品牌字段，可从 meta_data 提取
        "status": status,
        "source": "woocommerce",
        "source_url": wc_product.get("permalink"),
        "tags": tags,
        "attributes": attributes,
        "meta": meta,
        "weight_kg": weight_kg,
        "dimensions": dim_dict if dim_dict else None,
        "target_market": "US",
        "woocommerce_status": wc_status_raw,
    }


async def _upsert_inventory_snapshot(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    product_id: UUID,
    meta: dict[str, Any],
    location: str = "cn",
) -> str:
    """把 WooCommerce 的 stock_quantity 落到 inventory_snapshots（当前状态表）。

    Returns:
        "created" / "updated" / "skipped"

    InventorySnapshot 的唯一约束是 (workspace_id, product_id, location)，
    所以按 (product, location) upsert，反复同步不会产生重复行。

    跳过条件：
    - ``manage_stock`` 为 False：WooCommerce 对该产品不跟踪库存，
      stock_quantity 无意义，写入 0 会让 agent 误报断货。
    - 缺 ``stock_quantity``：变体产品或非实物商品不给库存字段。

    位置固定写 "cn"：WooCommerce 是 storefront，它的库存即可售库存；
    当前没有仓→location 的映射数据。daily_agents 的库存查询不按 location
    过滤，所以这个默认值不会漏查。

    此前 stock_quantity 只存在 Product.meta 里，从不进 inventory_snapshots，
    那是 agent 拿不到任何产品级库存数据的直接原因（prod 上 19 行快照全部
    product_id=NULL）。
    """
    from sqlalchemy import select

    from app.models.supply_chain import InventorySnapshot

    if not meta.get("manage_stock", True):
        return "skipped"
    stock_quantity = meta.get("stock_quantity")
    if stock_quantity is None:
        return "skipped"

    quantity = max(int(stock_quantity), 0)

    existing = (
        await session.execute(
            select(InventorySnapshot).where(
                InventorySnapshot.workspace_id == workspace_id,
                InventorySnapshot.product_id == product_id,
                InventorySnapshot.location == location,
            )
        )
    ).scalar_one_or_none()

    if existing is None:
        session.add(
            InventorySnapshot(
                workspace_id=workspace_id,
                product_id=product_id,
                location=location,
                quantity=quantity,
                reserved=0,
                available=quantity,
                in_transit=0,
            )
        )
        return "created"

    existing.quantity = quantity
    existing.available = quantity
    existing.snapshot_time = datetime.utcnow()
    return "updated"


async def sync_products_to_db(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    per_page: int = 100,
    max_pages: int | None = None,
) -> dict[str, Any]:
    """从 WooCommerce 同步产品到本地数据库（upsert by workspace + sku）。

    Args:
        session: 数据库会话
        workspace_id: 工作区 ID
        per_page: 每页获取数量
        max_pages: 最大同步页数（None 表示全部同步）

    Returns:
        同步结果统计
    """
    from sqlalchemy import select

    from app.models.product import Product

    imported = 0
    updated = 0
    failed = 0
    inventory_created = 0
    inventory_updated = 0
    inventory_failed = 0
    status_drift = 0
    errors: list[str] = []
    page = 1

    while True:
        if max_pages and page > max_pages:
            break

        logger.info("同步 WooCommerce 产品: 第 %d 页", page)
        result = fetch_woocommerce_products(per_page=per_page, page=page)

        if not result.get("success"):
            error_msg = result.get("error", "未知错误")
            logger.error("获取 WooCommerce 产品失败: %s", error_msg)
            errors.append(f"第 {page} 页: {error_msg}")
            break

        products = result.get("products", [])
        if not products:
            logger.info("第 %d 页无产品，同步完成", page)
            break

        for wc_product in products:
            try:
                data = convert_wc_product_to_internal(wc_product)

                # 按 workspace + sku 查找现有产品; 忽略已软删行, 删后重传走新建
                existing = (
                    await session.execute(
                        select(Product).where(
                            Product.workspace_id == workspace_id,
                            Product.sku == data["sku"],
                            Product.deleted_at.is_(None),
                        )
                    )
                ).scalar_one_or_none()

                if existing is None:
                    # 新建产品
                    #
                    # BUG #11 (P1): WC 反向同步创建的 product 不能跳过人工审核。
                    # 原本 WC 直推会在 WC 端直接 publish，回到本地是 status='active'，
                    # candidate_status=None 表示"这不是候选"，导致整个 candidate
                    # 生命周期（draft → candidate → approved → testing → winner）
                    # 被绕过。修复：反向同步插入时，把 candidate_status 设为
                    # 'candidate'，funnel_stage 设为 'new'，让运营在"候选产品与选品"
                    # 页面能看到这条来源是 WC 的候选，决定是否纳入本地审核流。
                    # 已有的 source 字段（'woocommerce'）不变，前端按 source 过滤。
                    is_reverse_sync = data.get("source") == "woocommerce"
                    product = Product(
                        workspace_id=workspace_id,
                        sku=data["sku"],
                        name=data["name"],
                        description=data["description"],
                        category=data["category"],
                        brand=data["brand"],
                        status=data["status"],
                        source=data["source"],
                        source_url=data["source_url"],
                        tags=data["tags"],
                        attributes=data["attributes"],
                        meta=data["meta"],
                        weight_kg=data["weight_kg"],
                        dimensions=data["dimensions"],
                        target_market=data["target_market"],
                        candidate_status="candidate" if is_reverse_sync else None,
                        funnel_stage="new" if is_reverse_sync else None,
                    )
                    session.add(product)
                    # flush 生成 id —— 库存 upsert 需要它
                    await session.flush()
                    imported += 1
                    inv_product = product
                else:
                    # 更新产品。关键约束：本地 status 由本地审核流维护（V3 闸门、
                    # M5.13 candidate 生命周期），反向同步**不覆盖** status，
                    # 只把 WC 端当前 status 记进 meta["woocommerce_status"] 供
                    # 前端提示状态漂移（例如"本地 draft，WC 端已 publish"）。
                    # 其余非生命周期字段（名称/描述/标签/元数据）继续同步。
                    existing.name = data["name"]
                    existing.description = data["description"]
                    existing.category = data["category"]
                    # 不覆盖 source_url —— 保留原始选品来源（如 1688 链接）
                    # WC 的 URL 存在 meta["woocommerce_url"] 中
                    existing.tags = data["tags"]
                    existing.attributes = data["attributes"]
                    # meta 里合并 WC 端当前状态，保留原有其他键
                    merged_meta = dict(existing.meta or {})
                    merged_meta.update(data["meta"])
                    merged_meta["woocommerce_status"] = data.get("woocommerce_status")
                    existing.meta = merged_meta
                    existing.weight_kg = data["weight_kg"]
                    existing.dimensions = data["dimensions"]
                    # BUG #9 / SOP 漂移记录：如果 WC 端 status 与本地 status 不一致，
                    # 记录一条漂移事件到 event_log，供运营追溯谁在 WC 后台改了状态。
                    # WC 的 publish 对应本地 published；其余值（draft/private）同名。
                    wc_status = data.get("woocommerce_status")
                    wc_normalized = {
                        "publish": "published",
                    }.get(wc_status, wc_status)
                    if wc_normalized and existing.status and wc_normalized != existing.status:
                        status_drift += 1
                        try:
                            from app.services import event_service

                            await event_service.create_event(
                                session,
                                workspace_id=workspace_id,
                                event_type="product.wc_status_drift",
                                entity_type="product",
                                entity_id=str(existing.id),
                                payload={
                                    "sku": existing.sku,
                                    "local_status": existing.status,
                                    "wc_status": wc_normalized,
                                    "actor": "system:wc-sync",
                                },
                                commit=False,
                            )
                        except Exception as drift_err:
                            logger.warning(
                                "记录 WC 状态漂移事件失败 (sku=%s): %s",
                                existing.sku,
                                drift_err,
                            )
                        # BUG #13: WC 端已 publish 但本地仍是 draft —— 说明有人
                        # 直接登录 WP 后台把商品置为 published，绕过了本地
                        # ListingJob 人工审核闸门。记录授权审计事件供运营追溯。
                        if wc_normalized == "published" and existing.status in ("draft", "candidate"):
                            try:
                                from app.services import event_service

                                await event_service.create_event(
                                    session,
                                    workspace_id=workspace_id,
                                    event_type="product.wc_unauthorized_publish",
                                    entity_type="product",
                                    entity_id=str(existing.id),
                                    payload={
                                        "sku": existing.sku,
                                        "local_status": existing.status,
                                        "wc_status": "published",
                                        "actor": "system:wc-sync",
                                        "note": (
                                            "WC 端 status=published 但本地仍为 draft/candidate，"
                                            "疑似绕过 ListingJob 人工审核闸门。运营需人工复核"
                                            "该商品来源，考虑回滚 WC 状态或补录工单。"
                                        ),
                                    },
                                    commit=False,
                                )
                            except Exception as authz_err:
                                logger.warning(
                                    "记录 WC 未授权发布事件失败 (sku=%s): %s",
                                    existing.sku,
                                    authz_err,
                                )
                    updated += 1
                    inv_product = existing

                # 同步库存快照：agent 的低库存判断只读 inventory_snapshots，
                # 不读 Product.meta，所以库存必须单独落表。
                try:
                    state = await _upsert_inventory_snapshot(
                        session,
                        workspace_id=workspace_id,
                        product_id=inv_product.id,
                        meta=data["meta"] or {},
                    )
                    if state == "created":
                        inventory_created += 1
                    elif state == "updated":
                        inventory_updated += 1
                except Exception as inv_err:
                    inventory_failed += 1
                    logger.warning("同步产品库存失败 (sku=%s): %s", data["sku"], inv_err)

            except Exception as e:
                failed += 1
                error_msg = f"产品 ID {wc_product.get('id')}: {e!s}"
                logger.error("同步产品失败: %s", error_msg)
                errors.append(error_msg)

        # 每批提交一次
        await session.commit()

        pagination = result.get("pagination", {})
        total_pages = pagination.get("total_pages", 1)
        if page >= total_pages:
            break
        page += 1

    logger.info(
        "WooCommerce 产品同步完成: 新增 %d, 更新 %d, 失败 %d | 库存 新增 %d, 更新 %d, 失败 %d | 状态漂移 %d",
        imported,
        updated,
        failed,
        inventory_created,
        inventory_updated,
        inventory_failed,
        status_drift,
    )

    return {
        "success": failed == 0,
        "imported": imported,
        "updated": updated,
        "failed": failed,
        "inventory_created": inventory_created,
        "inventory_updated": inventory_updated,
        "inventory_failed": inventory_failed,
        "status_drift": status_drift,
        "errors": errors,
        "total_processed": imported + updated + failed,
    }


# --------------------------------------------------------------------------- #
# 订单同步到数据库
# --------------------------------------------------------------------------- #


async def sync_orders_to_db(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    days: int = 30,
    max_orders: int = 500,
    status_filter: str = "any",
) -> dict[str, Any]:
    """从 WooCommerce 同步订单到本地数据库（upsert by workspace + external_order_id）。

    Args:
        session: 数据库会话
        workspace_id: 工作区 ID
        days: 同步最近多少天的订单
        max_orders: 最大同步订单数
        status_filter: 订单状态过滤（any/pending/processing/on-hold/completed/cancelled/refunded/failed）

    Returns:
        同步结果统计
    """
    from decimal import Decimal

    from sqlalchemy import select

    from app.models.order import Order, OrderItem

    now = datetime.utcnow()
    date_after = (now - timedelta(days=days)).strftime("%Y-%m-%d")

    imported = 0
    updated = 0
    failed = 0
    errors: list[str] = []
    batch_order_ids: list[UUID] = []
    page = 1
    total_fetched = 0

    while total_fetched < max_orders:
        logger.info("同步 WooCommerce 订单: 第 %d 页", page)
        result = fetch_woocommerce_orders(
            per_page=100,
            page=page,
            status=status_filter,
            date_after=date_after,
        )

        if not result.get("success"):
            error_msg = result.get("error", "未知错误")
            logger.error("获取 WooCommerce 订单失败: %s", error_msg)
            errors.append(f"第 {page} 页: {error_msg}")
            break

        orders = result.get("orders", [])
        if not orders:
            logger.info("第 %d 页无订单，同步完成", page)
            break

        for wc_order in orders:
            try:
                external_order_id = str(wc_order.get("id", ""))
                if not external_order_id:
                    failed += 1
                    errors.append("订单缺少 ID")
                    continue

                # 按 workspace + external_order_id 查找现有订单
                existing = (
                    await session.execute(
                        select(Order).where(
                            Order.workspace_id == workspace_id,
                            Order.source == "woocommerce",
                            Order.external_order_id == external_order_id,
                        )
                    )
                ).scalar_one_or_none()

                # 提取订单数据
                wc_status = wc_order.get("status", "received")
                status_map = {
                    "pending": "pending",
                    "processing": "processing",
                    "on-hold": "on_hold",
                    "completed": "completed",
                    "cancelled": "cancelled",
                    "refunded": "refunded",
                    "failed": "failed",
                }
                status = status_map.get(wc_status, wc_status)

                billing = wc_order.get("billing", {})
                shipping = wc_order.get("shipping", {})
                country = shipping.get("country") or billing.get("country")

                # 金额字段
                def to_decimal(value, default=0):
                    try:
                        return Decimal(str(value)) if value is not None else Decimal(str(default))
                    except (ValueError, TypeError):
                        return Decimal(str(default))

                subtotal = to_decimal(wc_order.get("subtotal"))
                shipping_total = to_decimal(wc_order.get("shipping_total"))
                discount_total = to_decimal(wc_order.get("discount_total"))
                tax_total = to_decimal(wc_order.get("total_tax"))
                total = to_decimal(wc_order.get("total"))

                # Resolve to the unified account using a workspace-scoped HMAC.
                # The raw email remains in memory and is never persisted.
                customer_account_id = None
                customer_email = billing.get("email")
                if customer_email:
                    try:
                        account = await ensure_account_for_identity(
                            session,
                            workspace_id=workspace_id,
                            identity_type="email",
                            identity_value=str(customer_email),
                            channel="b2c_store",
                            external_system="woocommerce",
                            customer_type="CONSUMER",
                            business_model="B2C",
                            country=country,
                            default_currency=str(wc_order.get("currency") or "USD"),
                            source="woocommerce_sync",
                            trace_id=None,
                        )
                        customer_account_id = account.id
                    except CustomerIdentityConflictError:
                        logger.warning(
                            "customer identity conflict for order %s; manual review required",
                            external_order_id,
                        )

                # 元数据
                meta = {
                    "woocommerce_id": wc_order.get("id"),
                    "order_number": wc_order.get("number"),
                    "payment_method_title": wc_order.get("payment_method_title"),
                    "customer_id": wc_order.get("customer_id"),
                    "date_created": wc_order.get("date_created"),
                    "date_modified": wc_order.get("date_modified"),
                }
                meta = {k: v for k, v in meta.items() if v is not None}

                if existing is None:
                    # 新建订单
                    order = Order(
                        workspace_id=workspace_id,
                        external_order_id=external_order_id,
                        status=status,
                        payment_status="paid" if status == "completed" else status,
                        fulfillment_status="fulfilled" if status == "completed" else "pending",
                        currency=wc_order.get("currency", "USD"),
                        country=country,
                        payment_method=wc_order.get("payment_method"),
                        source="woocommerce",
                        business_model="B2C",
                        customer_account_id=customer_account_id,
                        subtotal=subtotal,
                        shipping_total=shipping_total,
                        discount_total=discount_total,
                        tax_total=tax_total,
                        total=total,
                        profit_snapshot=meta,
                    )
                    session.add(order)
                    await session.flush()
                    batch_order_ids.append(order.id)

                    # 创建订单项
                    for item in wc_order.get("line_items", []):
                        order_item = OrderItem(
                            workspace_id=workspace_id,
                            order_id=order.id,
                            external_item_id=(str(item.get("id")) if item.get("id") is not None else None),
                            sku=item.get("sku", ""),
                            name=item.get("name", ""),
                            quantity=int(item.get("quantity", 0)),
                            unit_price=to_decimal(item.get("price")),
                            line_total=to_decimal(item.get("total")),
                        )
                        session.add(order_item)

                    imported += 1
                else:
                    # 更新订单
                    existing.status = status
                    existing.payment_status = "paid" if status == "completed" else status
                    existing.fulfillment_status = "fulfilled" if status == "completed" else "pending"
                    existing.country = country
                    existing.subtotal = subtotal
                    existing.shipping_total = shipping_total
                    existing.discount_total = discount_total
                    existing.tax_total = tax_total
                    existing.total = total
                    existing.customer_account_id = existing.customer_account_id or customer_account_id
                    existing.profit_snapshot = meta
                    batch_order_ids.append(existing.id)
                    updated += 1

            except Exception as e:
                failed += 1
                error_msg = f"订单 ID {wc_order.get('id')}: {e!s}"
                logger.error("同步订单失败: %s", error_msg)
                errors.append(error_msg)

        # 每批提交一次
        await session.commit()
        for order_id in batch_order_ids:
            try:
                await consolidation_service.ensure_attribution(
                    session,
                    workspace_id=workspace_id,
                    entity_type="b2c_order",
                    entity_id=order_id,
                    actor="system:woocommerce-batch-sync",
                )
            except Exception:
                await session.rollback()
                logger.warning(
                    "automatic consolidation attribution failed for order %s",
                    order_id,
                    exc_info=True,
                )
        batch_order_ids = []

        total_fetched += len(orders)
        pagination = result.get("pagination", {})
        total_pages = pagination.get("total_pages", 1)
        if page >= total_pages:
            break
        page += 1

    logger.info(
        "WooCommerce 订单同步完成: 新增 %d, 更新 %d, 失败 %d",
        imported,
        updated,
        failed,
    )

    return {
        "success": failed == 0,
        "imported": imported,
        "updated": updated,
        "failed": failed,
        "errors": errors[:10],  # 只返回前10个错误
        "total_processed": imported + updated + failed,
    }


async def update_product_listing(product_id: str, updates: dict) -> dict:
    """更新产品上架信息（本地数据库）。

    执行器 listing_optimization / update_product_listing 动作调用。
    更新产品的 name/description/tags/attributes 等字段，记录到 meta.history。

    Args:
        product_id: 产品 ID
        updates: 要更新的字段字典，支持 name/description/tags/attributes

    Returns:
        更新结果字典
    """
    import sys as _sys

    if "app.core.database" not in _sys.modules:
        from app.core.database import async_session_factory
    else:
        async_session_factory = _sys.modules["app.core.database"].async_session_factory
    from datetime import datetime, timezone
    from uuid import UUID

    from app.models.product import Product

    async with async_session_factory() as session:
        product = await session.get(Product, UUID(str(product_id).replace("-", "")))
        if not product:
            # 尝试带横线的 UUID
            try:
                product = await session.get(Product, UUID(str(product_id)))
            except Exception:
                pass
        if not product:
            return {"success": False, "error": f"产品不存在: {product_id}"}

        updated_fields = []
        old_values = {}

        if updates.get("name"):
            old_values["name"] = product.name
            product.name = str(updates["name"])[:255]
            updated_fields.append("name")

        if updates.get("description"):
            old_values["description"] = product.description
            product.description = str(updates["description"])[:2000]
            updated_fields.append("description")

        if updates.get("tags"):
            old_values["tags"] = product.tags
            if isinstance(updates["tags"], list):
                product.tags = updates["tags"]
            else:
                product.tags = [str(t) for t in str(updates["tags"]).split(",")]
            updated_fields.append("tags")

        if updates.get("attributes"):
            old_values["attributes"] = product.attributes
            if isinstance(updates["attributes"], dict):
                existing = product.attributes or {}
                existing.update(updates["attributes"])
                product.attributes = existing
            updated_fields.append("attributes")

        # 记录更新历史到 meta
        meta = product.meta or {}
        history = meta.get("listing_update_history", [])
        history.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "updated_fields": updated_fields,
                "old_values": old_values,
                "source": "agent_execution",
            }
        )
        meta["listing_update_history"] = history[-20:]  # 保留最近20条
        product.meta = meta

        await session.commit()

        # ── 同步到 WooCommerce 远程商品（杜绝假成功）──
        wc_id = None
        if product.meta and isinstance(product.meta, dict):
            wc_id = product.meta.get("woocommerce_id")

        wc_result = None
        wc_error = None

        if wc_id and updated_fields:
            try:
                wc_payload = {}
                if "name" in updated_fields:
                    wc_payload["name"] = product.name
                if "description" in updated_fields:
                    wc_payload["description"] = product.description
                if "tags" in updated_fields and product.tags:
                    wc_payload["tags"] = [{"name": t} for t in product.tags if t]

                wc_url = f"{WC_URL}/wp-json/wc/v3/products/{wc_id}"
                logger.info("同步产品到 WooCommerce: PUT %s, fields=%s", wc_url, list(wc_payload.keys()))

                put_resp = requests.put(
                    wc_url, auth=_get_wc_auth(), headers=_get_wc_headers(), json=wc_payload, timeout=30
                )
                put_resp.raise_for_status()

                # 回读验证：GET /products/{id}，确认字段真的变了
                get_resp = requests.get(wc_url, auth=_get_wc_auth(), headers=_get_wc_headers(), timeout=30)
                get_resp.raise_for_status()
                wc_verified = get_resp.json()

                verification = {}
                if "name" in updated_fields:
                    verification["name"] = wc_verified.get("name") == product.name
                if "description" in updated_fields:
                    verification["description"] = wc_verified.get("description") == product.description

                all_verified = all(verification.values()) if verification else True
                wc_result = {
                    "woocommerce_id": wc_id,
                    "updated_fields": list(wc_payload.keys()),
                    "verified": all_verified,
                    "verification_detail": verification,
                }
                if not all_verified:
                    wc_error = f"WooCommerce 回读验证失败: {verification}"
                    logger.warning("WooCommerce 回读验证未全部通过: %s", verification)

            except requests.exceptions.HTTPError as e:
                wc_error = f"WooCommerce API HTTP错误: {e.response.status_code} - {e.response.text[:200]}"
                logger.error("WooCommerce 产品同步失败(HTTP): %s", wc_error)
            except requests.exceptions.RequestException as e:
                wc_error = f"WooCommerce API 请求异常: {e!s}"
                logger.error("WooCommerce 产品同步失败(请求异常): %s", wc_error)
            except Exception as e:
                wc_error = f"WooCommerce 同步未知错误: {type(e).__name__}: {e!s}"
                logger.exception("WooCommerce 产品同步异常")
        elif not wc_id:
            wc_error = "产品未关联 WooCommerce ID（meta.woocommerce_id 为空），仅更新了本地数据库"
            logger.warning("产品 %s 无 woocommerce_id，跳过远程同步", product_id)

        result = {
            "success": wc_error is None,
            "product_id": str(product_id),
            "updated_fields": updated_fields,
            "old_values": old_values,
            "local_updated": True,
            "woocommerce_synced": wc_result is not None and wc_error is None,
            "woocommerce_result": wc_result,
            "woocommerce_error": wc_error,
        }
        if wc_error:
            result["message"] = f"本地已更新，但 WooCommerce 同步失败: {wc_error}"
        elif updated_fields:
            result["message"] = f"产品上架信息已更新（本地+WooCommerce），字段: {', '.join(updated_fields)}"
        else:
            result["message"] = "无变更字段需要更新"
        return result


# ============================================================================ #
# 推送到 WooCommerce（Nuotao AI OS → WooCommerce）
# ============================================================================ #


async def push_product_to_woocommerce(
    product_id: str,
    db_session=None,
    *,
    force_status: str | None = None,
) -> dict:
    """将单个产品推送到 WooCommerce（创建或更新）。

    如果产品已有 woocommerce_id，则执行更新（PUT）；
    如果没有，则执行创建（POST），并将返回的 ID 写回本地数据库。

    Args:
        product_id: 本地产品 ID
        db_session: 可选的数据库会话（用于复用连接）
        force_status: 可选，强制写入 WC 的 status（如 "draft"）。
            - None（默认）：保持历史行为，按 ``product.status`` 映射
              （active→publish，否则 draft）。现有调用方（单商品上架管线等）不受影响。
            - "draft"：**强制 draft**，绝不 publish。批次导入编排路径（
              ``product_import_batch_service``）必须传 "draft"，
              以满足 ChatGPT R63-REMEDIATION P0-1：批次路径不得根据
              Product.status 自动 Publish。

    Returns:
        推送结果字典，包含 success、woocommerce_id、action、error 等字段
    """
    import sys as _sys

    if "app.core.database" not in _sys.modules:
        from app.core.database import async_session_factory
    else:
        async_session_factory = _sys.modules["app.core.database"].async_session_factory
    from uuid import UUID

    import requests as _requests

    from app.models.product import Product

    async def _get_session():
        if db_session:
            return db_session
        return async_session_factory()

    session = await _get_session()
    own_session = db_session is None

    try:
        # 查找产品。加行锁把同一商品的并发推送串行化：否则两个请求都可能读到
        # 「meta 里没有 woocommerce_id」，于是各自 POST，在 WC 里建出两个商品。
        try:
            from sqlalchemy import select as _select

            product = (
                (await session.execute(_select(Product).where(Product.id == UUID(str(product_id))).with_for_update()))
                .scalars()
                .first()
            )
        except Exception:
            product = None

        if not product:
            return {"success": False, "error": f"产品不存在: {product_id}", "action": "none"}

        # 获取 WooCommerce ID：meta 优先；meta 丢失时按 SKU 反查认领。
        # 上一次创建可能已经在 WooCommerce 落地、只是响应被 Cloudflare 掐断；
        # 只认 meta 就会再 POST 一次，而 SKU 一旦不同就真的建出第二个商品。
        from app.services.wc_product_link_service import (
            remember_wc_product,
            resolve_wc_product_id,
        )

        wc_id, adopted = resolve_wc_product_id(product, auth=_get_wc_auth(), headers=_get_wc_headers())
        wc_id_was_local = bool(wc_id) and not adopted

        target_language = target_language_for_market(product.target_market)
        localization = get_approved_localization(product.meta, target_language)
        localized_title, localized_description, localized_short, bullets = localization_values(localization)
        source_text = f"{product.name}\n{product.description or ''}"
        has_cjk = any("\u3400" <= char <= "\u9fff" for char in source_text)
        if not localization and has_cjk:
            return {
                "success": False,
                "product_id": str(product.id),
                "action": "blocked",
                "error": (f"缺少已审核的 {target_language} 商品文案，禁止将中文商品直接推送到 WooCommerce"),
            }

        # 构建 WooCommerce 产品数据；目标市场文案优先于来源语言字段。
        title = localized_title or product.name
        description = localized_description or product.description or ""
        short_description = localized_short or (description[:200] if description else "")
        # status 解析：force_status 优先（批次导入路径强制 "draft"，绝不自动 publish）；
        # 否则保持历史行为（active→publish，否则 draft）。
        wc_status = (
            force_status
            if force_status is not None
            else ("publish" if product.status == "active" else "draft")
        )
        wc_product = {
            "name": title,
            "sku": product.sku,
            "status": wc_status,
            "description": description,
            "short_description": short_description,
        }

        # 添加价格（从 meta 中获取）
        if product.meta and isinstance(product.meta, dict):
            if product.meta.get("regular_price"):
                wc_product["regular_price"] = str(product.meta["regular_price"])
            if product.meta.get("sale_price"):
                wc_product["sale_price"] = str(product.meta["sale_price"])
            if product.meta.get("price"):
                wc_product["price"] = str(product.meta["price"])

        # PRICE-002 guard on the low-level DB->WC push path (2026-10-06).
        # This function is the writer used by the pipeline and batch push and does
        # NOT go through the gated endpoint, so a stale/incorrect meta price could
        # silently reach the store (this is exactly how product 2230's fixed $22.99
        # could be overwritten back to $6.25 by any DB->WC push). Only a *negative*
        # margin hard-blocks; a below-target margin is logged, never vetoed, because
        # loss-leader pricing is a legitimate human decision.
        from app.services.pricing_policy import evaluate_price

        _meta = product.meta if isinstance(product.meta, dict) else {}
        _purchase = _meta.get("purchase_cost_cny") or _meta.get("purchase_cost") or _meta.get("cost_price")
        _currency = "CNY" if _meta.get("purchase_cost_cny") else str(_meta.get("purchase_cost_currency") or "USD")
        _effective_price = wc_product.get("sale_price") or wc_product.get("regular_price") or wc_product.get("price")
        _cost_row = None
        if _effective_price and _purchase:
            try:
                from sqlalchemy import select as _sel_cost

                from app.models.product import ProductCost

                _cost_row = (
                    await session.execute(
                        _sel_cost(ProductCost)
                        .where(ProductCost.product_id == product.id)
                        .order_by(
                            ProductCost.valid_from.desc().nullslast(),
                            ProductCost.version.desc(),
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
            except Exception as exc:  # cost table/column drift -> fall back to estimate
                logger.warning("push margin guard: cost row load failed for %s: %s", product.sku, exc)
                _cost_row = None

            _verdict = evaluate_price(
                _effective_price,
                _purchase,
                purchase_currency=_currency,
                cost_row=_cost_row,
            )
            if _verdict["verdict"] == "negative":
                logger.warning("PRICE-002 blocked push sku=%s: %s", product.sku, _verdict["message"])
                return {
                    "success": False,
                    "product_id": str(product.id),
                    "sku": product.sku,
                    "action": "blocked",
                    "error": f"定价低于落地成本，已阻止推送到 WooCommerce：{_verdict['message']}",
                }
            if _verdict["verdict"] == "below_target":
                logger.warning(
                    "PRICE-002 below-target margin sku=%s: %s",
                    product.sku,
                    _verdict["message"],
                )

        # 添加标签
        if product.tags and isinstance(product.tags, list):
            wc_product["tags"] = [{"name": t} for t in product.tags if t]

        # 添加分类
        if product.category:
            wc_product["categories"] = [{"name": product.category}]

        if product.attributes and isinstance(product.attributes, dict):
            wc_product["attributes"] = [
                {
                    "name": str(name),
                    "options": ([str(item) for item in value] if isinstance(value, list) else [str(value)]),
                    "visible": True,
                }
                for name, value in product.attributes.items()
                if value not in (None, "", [])
            ]

        images = product_media_images(product.meta)
        if images:
            wc_product["images"] = [{"src": url} for url in images]

        if bullets:
            meta = product.meta or {}
            meta["listing_bullets"] = bullets
            meta["listing_language"] = target_language
            product.meta = meta

        action = "update" if wc_id else "create"

        try:
            if wc_id:
                # 更新现有产品
                wc_url = f"{WC_URL}/wp-json/wc/v3/products/{wc_id}"
                logger.info("更新产品到 WooCommerce: PUT %s, sku=%s", wc_url, product.sku)

                resp = _requests.put(
                    wc_url,
                    auth=_get_wc_auth(),
                    headers=_get_wc_headers(),
                    json=wc_product,
                    timeout=30,
                )
                resp.raise_for_status()
                wc_result = resp.json()

            else:
                # 创建新产品
                wc_url = f"{WC_URL}/wp-json/wc/v3/products"
                logger.info("创建产品到 WooCommerce: POST %s, sku=%s", wc_url, product.sku)

                resp = _requests.post(
                    wc_url,
                    auth=_get_wc_auth(),
                    headers=_get_wc_headers(),
                    json=wc_product,
                    timeout=30,
                )
                resp.raise_for_status()
                wc_result = resp.json()

                new_wc_id = wc_result.get("id")
                if new_wc_id:
                    wc_id = new_wc_id

            # 回读验证
            verify_url = f"{WC_URL}/wp-json/wc/v3/products/{wc_id}"
            verify_resp = _requests.get(
                verify_url,
                auth=_get_wc_auth(),
                headers=_get_wc_headers(),
                timeout=30,
            )
            verify_resp.raise_for_status()
            verified = verify_resp.json()

            # 把关联写回本地：本次是「新建」或「按 SKU 认领」时都要记下来（同时写入
            # product_mappings）。否则 meta 永远没有 id，下次推送还得再反查一次。
            if wc_id and (action == "create" or not wc_id_was_local):
                await remember_wc_product(
                    session,
                    product=product,
                    wc_id=int(wc_id),
                    slug=wc_result.get("slug") or None,
                )
                await session.commit()

            return {
                "success": True,
                "action": action,
                "product_id": str(product.id),
                "sku": product.sku,
                "name": product.name,
                "woocommerce_id": wc_id,
                "woocommerce_url": verified.get("permalink", ""),
                "verified": verified.get("name") == product.name,
            }

        except _requests.exceptions.RequestException as e:
            logger.error("推送到 WooCommerce 失败: %s, error=%s", product.sku, str(e))
            return {
                "success": False,
                "action": action,
                "product_id": str(product.id),
                "sku": product.sku,
                "error": f"WooCommerce API 调用失败: {e!s}",
            }

    finally:
        if own_session:
            await session.close()


async def batch_push_products_to_woocommerce(product_ids: list[str], db_session=None) -> dict:
    """批量推送产品到 WooCommerce。

    Args:
        product_ids: 产品 ID 列表
        db_session: 可选的数据库会话

    Returns:
        批量推送结果，包含 total、success、failed、results 等字段
    """
    results = []
    success_count = 0
    failed_count = 0

    for product_id in product_ids:
        result = await push_product_to_woocommerce(product_id, db_session)
        results.append(result)
        if result.get("success"):
            success_count += 1
        else:
            failed_count += 1

    return {
        "total": len(product_ids),
        "success": success_count,
        "failed": failed_count,
        "results": results,
    }
