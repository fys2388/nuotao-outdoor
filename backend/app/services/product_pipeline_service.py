"""
产品端到端工作流服务（P2-2）

串联选品→产品分析→主图生产→生图Prompt→上架WooCommerce的一键流转。

工作流步骤：
Step 1: 商品信息输入（从牛顿选品结果导入或手动输入）
Step 2: AI产品分析（10字段识别 + 17字段产品报告）
Step 3: 主图生产（3套方向 + 短文案 + 10个变体）
Step 4: 生图Prompt生成（主图Prompt + 详情页Prompt）
Step 5: 上架数据生成（名称/描述/价格/SKU/分类/标签）
Step 6: 上架WooCommerce（可选，人工确认后执行）

遵循AGENTS.md规范：
- 业务规则集中在服务层
- Agent禁止直连数据库，通过services层访问
- 全链路可审计
- Human-in-the-loop：上架前必须人工确认
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import traceback
import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

from app.services.image_wc_pipeline import format_pipeline_report, upload_images_to_wc
from app.services.llm_gateway import (
    LLMRequest,
    complete as llm_complete,
)
from app.services.main_image_service import (
    run_complete_workflow as run_main_image_workflow,
)
from app.services.product_analysis_service import (
    analyze_and_generate_report,
)
from app.services.product_listing_service import (
    REQUIRED_DETAIL_IMAGES,
    REQUIRED_MAIN_IMAGES,
    check_image_gate,
    is_restricted,
    list_to_woocommerce,
    map_category_to_wc,
)
from app.services.product_readiness_gate import check_readiness, format_readiness_report
from app.services.prompt_generator_service import generate_full_prompt
from app.services.vision_image_quality_checker import (
    check_image_quality,
    format_quality_report,
)

logger = logging.getLogger(__name__)

# 服务配置
SERVICE_NAME = "product_pipeline"
SERVICE_VERSION = "1.0.0"

# 工作流状态
PIPELINE_STATUS = {
    "PENDING": "pending",
    "RUNNING": "running",
    "COMPLETED": "completed",
    "FAILED": "failed",
    "PARTIAL": "partial",
}

# 步骤定义
PIPELINE_STEPS = [
    {"id": "input", "name": "商品信息输入", "description": "从牛顿选品结果导入或手动输入商品信息"},
    {"id": "analysis", "name": "AI产品分析", "description": "10字段AI识别 + 17字段产品信息报告"},
    {
        "id": "readiness",
        "name": "数据就绪门禁",
        "description": "SOP Step 1.5: 检查重量/尺寸/材质/充电口等上架关键字段完整性",
    },
    {"id": "main_image", "name": "主图生产", "description": "3套主图方向 + 短文案 + 10个变体"},
    {"id": "prompt", "name": "生图Prompt生成", "description": "主图Prompt + 详情页Prompt"},
    {"id": "listing_data", "name": "上架数据生成", "description": "名称/描述/价格/SKU/分类/标签"},
    {"id": "v3_gate", "name": "V3.0选品闸门", "description": "Nuotao Score 六维评分 + V1-V12 一票否决 + 漏斗阶段判定"},
    {"id": "listing", "name": "上架WooCommerce", "description": "人工确认后上架到WooCommerce"},
]

# V3.0 闸门判定阈值：11 维运营分覆盖率低于此值时，多数品牌维度取的是中性
# 默认分，此时算出的 Reject 等级是「数据不足」的产物而非真实低分，转人工
# 复核而不是硬阻断，避免闸门在缺数据阶段误杀全部候选。
GATE_MIN_COVERAGE_RATIO = 0.30

# 闸门三种结论：blocked 有一票否决的确定性证据，必须阻断上架；needs_review
# 无否决但评分不足以自动放行；passed 可自动放行。
GATE_BLOCKED = "blocked"
GATE_NEEDS_REVIEW = "needs_review"
GATE_PASSED = "passed"

# 漏斗阶段取值（与 nuotao_selection_service 写入 products.funnel_stage 一致）。
FUNNEL_REJECTED = "rejected"


class PipelineError(Exception):
    """工作流异常"""


def get_pipeline_status() -> dict[str, Any]:
    """获取工作流服务状态"""
    return {
        "service": SERVICE_NAME,
        "version": SERVICE_VERSION,
        "status": "operational",
        "steps": PIPELINE_STEPS,
        "statuses": PIPELINE_STATUS,
    }


def _safe_get(data: dict[str, Any], key: str, default: str = "") -> str:
    """安全获取字典值"""
    value = data.get(key, default)
    if isinstance(value, list):
        return "、".join(str(v) for v in value)
    return str(value) if value else default


def _safe_get_list(data: dict[str, Any], key: str, default: list[str] | None = None) -> list[str]:
    """安全获取列表值"""
    value = data.get(key, default or [])
    if isinstance(value, list):
        return [str(v) for v in value]
    return [str(value)] if value else (default or [])


def _generate_sku(product_name: str, category: str = "", offer_id: str | None = None) -> str:
    """生成纯 ASCII 的 SKU（跨境渠道要求：无中文、无空格、无空段）。

    规则：

    - **有 1688 offer id**：``NT-<offer_id>``。完全由来源决定，**刻意不含标题词**
      ——标题来自 LLM，措辞会漂移。SKU 里一旦掺进会漂移的文本，同一个 offer 在
      不同运行里就会得到不同 SKU，于是 SKU 查重失效，WooCommerce 侧的 SKU 唯一性
      也拦不住重复建商品。
    - **无 offer id**：``NT-<关键词>-<MMDDHHMM>``。没有稳定标识时只能靠时间戳，
      此时保留标题词至少还有可读性。

    非 ASCII 字符（含中文）整体剔除；若剔除后没有可用拉丁词（纯中文名），退回到
    英文类目词或 OUTDOOR，最后统一清洗连续连字符与空段，杜绝双连字符。
    """
    if offer_id:
        # 确定性 SKU：同一个 1688 offer 永远映射到同一个 SKU，且与 LLM 标题无关。
        return f"NT-{offer_id}"

    # 只保留 ASCII 字母/数字，其余全部转成分隔符
    ascii_only = re.sub(r"[^A-Za-z0-9]+", "-", product_name or "")
    tokens = [tok for tok in ascii_only.split("-") if tok]
    # 取前两个有意义的英文词，每词最多 6 字符，避免过长
    stop = {"THE", "AND", "FOR", "WITH", "HIGH", "BACK", "PORTABLE", "FOLDING", "CHAIR"}
    picked: list[str] = []
    for tok in tokens:
        up = tok.upper()
        if up in stop and picked:
            continue
        picked.append(up[:6])
        if len(picked) >= 2:
            break
    core = "-".join(picked) if picked else ""

    if not core:
        # 纯中文名等无拉丁词场景：用英文类目或固定前缀
        cat_ascii = re.sub(r"[^A-Za-z0-9]+", "-", category or "")
        cat_tokens = [t.upper()[:6] for t in cat_ascii.split("-") if t]
        core = "-".join(cat_tokens[:2]) if cat_tokens else "OUTDOOR"

    timestamp = datetime.now().strftime("%m%d%H%M")
    sku = f"NT-{core}-{timestamp}"
    # 兜底：再次压缩连续连字符、去掉首尾连字符，保证无空段
    sku = re.sub(r"-+", "-", sku).strip("-")
    return sku


def _dedupe_real_image_urls(raw: Any) -> list[str]:
    """Flatten mixed image shapes to unique, publishable HTTP(S) URLs.

    Accepts plain strings or ``{"src"/"url"/"image_url": ...}`` entries.
    Anything that is not an absolute HTTP(S) URL is dropped rather than
    published: WooCommerce downloads listing images at sync time, so a
    ``data:`` URI, a local path or a mock placeholder cannot be delivered.
    The P0-3 mock backend's SVG placeholder is excluded by the same rule.
    """
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    urls: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = str(item.get("src") or item.get("url") or item.get("image_url") or "").strip()
        else:
            continue
        if not text.startswith(("http://", "https://")):
            continue
        if text.lower().find("mock") >= 0:
            continue
        if text not in seen:
            seen.add(text)
            urls.append(text)
    return urls


def _collect_approved_media_urls(product_info: dict[str, Any]) -> list[str]:
    """Read approved creative assets written by ``attach_approved_image``.

    ``attach_approved_image`` stores approved, generated images under
    ``product.meta["media"]["images"]``. That location was never read when
    building listing data, so an approved real image could not satisfy the
    5-main + 6-detail image gate. The legacy flat keys are read as a
    fallback for backwards compatibility.
    """
    if not isinstance(product_info, dict):
        return []
    meta = product_info.get("meta")
    meta = meta if isinstance(meta, dict) else {}
    media = meta.get("media")
    media = media if isinstance(media, dict) else {}

    urls: list[str] = []
    for source in (media.get("images"), meta.get("main_images"), meta.get("images")):
        for url in _dedupe_real_image_urls(source):
            if url not in urls:
                urls.append(url)
    return urls


def _generate_listing_data(
    product_info: dict[str, Any],
    product_report: dict[str, Any],
    main_image_result: dict[str, Any],
) -> dict[str, Any]:
    """
    生成上架数据

    Args:
        product_info: 商品信息
        product_report: 产品报告
        main_image_result: 主图生产结果

    Returns:
        上架数据
    """
    # 产品名称（优化后的电商名称）
    # FIX: AI 分析可能返回中文名，但商品源数据是英文（如 1688 硬编码兜底），
    # 若报告名含中文且源名为英文，优先用源名，避免 V3.0 闸门 cjk_without_localization 拦截。
    reported_name = _safe_get(product_report, "product_name", "")
    source_name = _safe_get(product_info, "name", "")
    if _has_cjk(reported_name) and source_name and not _has_cjk(source_name):
        product_name = source_name
    else:
        product_name = reported_name or source_name or "产品"

    # 产品描述（长描述）
    # 同样优先使用英文源描述，避免中文描述被 V3.0 闸门拦截。
    product_description = _safe_get(product_report, "product_description", "")
    source_description = _safe_get(product_info, "description", "")
    if (
        product_description
        and _has_cjk(product_description)
        and source_description
        and not _has_cjk(source_description)
    ):
        product_description = source_description
    elif not product_description:
        # 从卖点和功能拼接描述
        selling_points = _safe_get_list(product_report, "core_selling_points", [])
        features = _safe_get_list(product_report, "product_features", [])
        desc_parts = []
        if selling_points:
            desc_parts.append("【核心卖点】\n" + "\n".join(f"• {sp}" for sp in selling_points))
        if features:
            desc_parts.append("【产品功能】\n" + "\n".join(f"• {f}" for f in features))
        product_description = "\n\n".join(desc_parts)

    # 短描述
    short_description = _safe_get(product_info, "description", "")
    if not short_description:
        short_description = product_description[:100] + "..." if len(product_description) > 100 else product_description

    # 价格（从1688价格推算，使用 Nuotao 定价策略）
    # 策略：采购价(CNY) / 汇率 × 倍数 = 美元售价
    # 默认汇率 7.2，默认倍数 6.0（保证全成本利润率 > 60%）
    def _safe_float(raw: Any, fallback: float, label: str) -> float:
        """定价参数来自前端输入框，非法值不能让 Step 5 崩掉（上架链会整条中断）。"""
        try:
            value = float(raw)
        except (TypeError, ValueError):
            logger.warning("Illegal %s=%r, falling back to %s", label, raw, fallback)
            return fallback
        if value <= 0:
            logger.warning("Non-positive %s=%s, falling back to %s", label, value, fallback)
            return fallback
        return value

    PRICE_MARKUP_MULTIPLIER = _safe_float(_safe_get(product_info, "price_markup", "6.0"), 6.0, "price_markup")
    USD_CNY_RATE = _safe_float(_safe_get(product_info, "usd_cny_rate", "7.2"), 7.2, "usd_cny_rate")

    price_str = _safe_get(product_info, "price", "")
    regular_price = ""
    try:
        import re

        price_match = re.search(r"[\d.]+", price_str)
        if price_match:
            source_price_cny = float(price_match.group())
            # CNY → USD，再乘以定价倍数
            regular_price = f"{source_price_cny / USD_CNY_RATE * PRICE_MARKUP_MULTIPLIER:.2f}"
            logger.info(
                "Price calculated: CNY %.2f / %.2f * %.1f = USD %s",
                source_price_cny,
                USD_CNY_RATE,
                PRICE_MARKUP_MULTIPLIER,
                regular_price,
            )
    except Exception:
        pass

    # SKU：有 1688 offer id 时用确定性 SKU，同一个链接不会因导入时间不同而换 SKU。
    from app.services.product_source_identity import resolve_source_offer_id

    sku = _generate_sku(
        product_name,
        offer_id=resolve_source_offer_id(
            source_url=_safe_get(product_info, "source_url", ""),
            source_id=_safe_get(product_info, "source_id", ""),
            meta=product_info if isinstance(product_info, dict) else None,
        ),
    )

    # 分类：按商品名 + 内部类目映射到 WooCommerce 真实分类 term id
    # （旧逻辑硬编码内部 id 15，恰好等于 WC 的 Uncategorized，导致全部归到未分类）
    category = _safe_get(product_info, "category", "")
    categories = map_category_to_wc(product_name, category)

    # 标签：保留完整文本。旧实现截断到 10 字符，中文标签入库即残缺，
    # 直接影响 WooCommerce 端搜索与过滤；长度上限放宽到 60 字符防极端长句。
    tags = []
    selling_points = _safe_get_list(product_report, "core_selling_points", [])
    for sp in selling_points[:3]:
        tags.append({"name": sp.strip()[:60]})
    usage_scenarios = _safe_get_list(product_report, "usage_scenarios", [])
    for scenario in usage_scenarios[:2]:
        tags.append({"name": scenario.strip()[:60]})

    # 上架优先使用已导入的 1688 原图；AI 生图结果需审核后写回商品媒体字段。
    # A-3 fix (2026-09-18): 把图片拆成 main_images / detail_images 两个字段，
    # 与 check_image_gate 的主图 5 + 详情图 6 语义对齐。1688 原图默认归入
    # main_images（取前 5 张），detail_images 留空由批量生图填充；
    # images 保留扁平合并数组做向后兼容（WC API 与旧前端仍读此字段）。
    # P0-6: 已审批的 Creative Asset 由 attach_approved_image 写入
    # product.meta["media"]["images"]，此前从未进入 listing data，导致
    # check_image_gate 的 5+6 门禁永远无法通过。审批后的真实图片现在并入
    # 图片集，且全部过滤为可抓取的真实 HTTP(S) URL —— data: URI / mock 占位图 /
    # 本地路径一律丢弃。
    #
    # 图片优先级（2026-10-15 修复）：AI 生成图 > 1688 原图 > 审批图。
    # 此前 1688 原图排在最前导致主图永远是 1688 拍摄图（低质、带水印/中文），
    # AI 生成的电商级主图被挤到后面。现在 AI 生成图优先，1688 原图作为补充
    # 细节图，审批图兜底。跨来源全局去重保持。
    approved_images = _collect_approved_media_urls(product_info)
    all_1688_images = [{"src": url} for url in _dedupe_real_image_urls(product_info.get("images"))]

    # BUG #5 fix: 合并 AI 生成图片。跨来源全局去重 —— 同一 URL 出现在
    # 1688 原图与生成结果中时只保留首次出现，避免 WC 重复图片与虚增计数。
    generated_images: list[dict[str, str]] = []
    if isinstance(main_image_result, dict):
        generated_images = [{"src": url} for url in _dedupe_real_image_urls(main_image_result.get("generated_images"))]

    # 优先级：AI 生成图 > 1688 原图 > 审批图
    all_images = []
    seen_urls: set[str] = set()
    for image in [
        *generated_images,
        *all_1688_images,
    ]:
        if image["src"] in seen_urls:
            continue
        seen_urls.add(image["src"])
        all_images.append(image)
    for url in approved_images:
        if url in seen_urls:
            continue
        seen_urls.add(url)
        all_images.append({"src": url})

    main_images = all_images[:5]  # 最多取 5 张作为主图
    detail_images: list[dict[str, str]] = all_images[5:]  # 剩余作为详情图
    images = main_images + detail_images  # 扁平合并，向后兼容

    logger.info(
        "Listing: %d generated + %d 1688 + %d approved = %d total (generated first)",
        len(generated_images),
        len(all_1688_images),
        len(approved_images),
        len(all_images),
    )

    # 检查是否有 SKU 变体（用于 WooCommerce 变量产品）
    variations = product_info.get("variations") or []
    has_variations = isinstance(variations, list) and len(variations) > 0

    # BUG-16 (2026-10-12): 1688 变体价格是人民币（如 "12.0"），而 WC 售价是美元。
    # 变体价必须走与主价完全相同的换算（CNY ÷ 汇率 × 倍数），否则 WooCommerce
    # 会收到 "12.00" 这种人民币数字当美元卖，价格错约 5 倍。
    def _to_usd(raw: Any) -> str:
        parsed = _parse_decimal(raw)
        if parsed is None or parsed <= 0:
            return ""
        return f"{float(parsed) / USD_CNY_RATE * PRICE_MARKUP_MULTIPLIER:.2f}"

    if has_variations:
        # 变量产品：主 SKU 落在外层商品，变体各自带自己的 SKU 与美元价。
        wc_variations: list[dict[str, Any]] = []
        for idx, var in enumerate(variations):
            if not isinstance(var, dict):
                continue
            var_price_usd = _to_usd(var.get("price"))
            var_sku = str(var.get("sku") or "").strip()
            # 变体必须有属性值，否则 WooCommerce 直接拒绝该变体
            # （product_invalid_variation_attribute）。1688 偶有个别变体名缺失，
            # 依次用 SKU、序号兜底，保证每个变体都可用且互不重复。
            var_name = str(var.get("name") or "").strip() or var_sku or f"Option {idx + 1}"
            wc_variations.append(
                {
                    "sku": var_sku or f"{sku}-{idx + 1}",
                    "name": var_name,
                    "regular_price": var_price_usd,
                    # 源价保留人民币，便于对账与后续重算
                    "source_price_cny": str(var.get("price") or ""),
                    "manage_stock": True,
                    "stock_quantity": int(var.get("stock_quantity") or 100),
                }
            )

        priced = [v for v in wc_variations if v["regular_price"]]
        # 主价取变体中的最低美元价：显示价与实际可购价一致，避免搜索列表虚高。
        base_price = min((v["regular_price"] for v in priced), key=float) if priced else regular_price
        first_var = variations[0] if isinstance(variations[0], dict) else {}
        base_sku = str(first_var.get("sku") or "").strip() or sku
        base_stock = int(first_var.get("stock_quantity") or 100)

        return {
            "name": product_name,
            "type": "variable",  # 变量产品
            "regular_price": base_price,
            "description": product_description,
            "short_description": short_description,
            "sku": base_sku,
            "manage_stock": True,
            "stock_quantity": base_stock,
            "status": "draft",
            "categories": categories,
            "tags": tags,
            "images": images,
            "main_images": main_images,
            "detail_images": detail_images,
            # D8-F(C5): 透传来源标记供 V3.0 闸门 unauthentic_source 判定，防 fallback 上架
            "data_source": _safe_get(product_info, "data_source", ""),
            "is_authentic": _safe_get(product_info, "is_authentic", None),
            # F-2(DEF-1): 透传 candidate_status 供 V3.0 闸门 unapproved_candidate 判定。
            # 权威来源是 Product.candidate_status。fail-closed: 缺失/None 不默认 approved，
            # 交由 Gate 端按既有规则处理 (不触发 candidate 检查)，绝不伪造审批状态。
            "candidate_status": _safe_get(product_info, "candidate_status", None),
            # G3 (2026-10-12): 显式给出可变属性轴，交由上架层直接使用。
            # 英文店铺不允许出现中文属性名；选项顺序即前台展示顺序，故去重且保序。
            "attributes": [
                {
                    "name": "Style",
                    "position": 0,
                    "visible": True,
                    "variation": True,
                    "options": list(dict.fromkeys(v["name"] for v in wc_variations if v.get("name"))),
                }
            ],
            "variations": wc_variations,  # 所有 SKU 变体（美元价）
            "meta_data": [
                {"key": "source", "value": "1688"},
                {"key": "source_price", "value": price_str},
                {
                    "key": "pricing_formula",
                    "value": f"CNY {price_str} / {USD_CNY_RATE} × {PRICE_MARKUP_MULTIPLIER}" if price_str else "",
                },
                {"key": "pipeline_id", "value": str(uuid.uuid4())},
                {"key": "variation_count", "value": str(len(wc_variations))},
            ],
        }
    else:
        return {
            "name": product_name,
            "type": "simple",
            "regular_price": regular_price,
            "description": product_description,
            "short_description": short_description,
            "sku": sku,
            "manage_stock": True,
            "stock_quantity": 100,  # 默认库存
            "status": "draft",  # 默认草稿，人工确认后发布
            "categories": categories,
            "tags": tags,
            "images": images,
            # D8-F(C5): 透传来源标记供 V3.0 闸门 unauthentic_source 判定
            "data_source": _safe_get(product_info, "data_source", ""),
            "is_authentic": _safe_get(product_info, "is_authentic", None),
            # F-2(DEF-1): 透传 candidate_status 供 V3.0 闸门 unapproved_candidate 判定。
            # fail-closed: 缺失/None 不默认 approved，交由 Gate 端按既有规则处理。
            "candidate_status": _safe_get(product_info, "candidate_status", None),
            "main_images": main_images,
            "detail_images": detail_images,
            "meta_data": [
                {"key": "source", "value": "1688"},
                {"key": "source_price", "value": price_str},
                {
                    "key": "pricing_formula",
                    "value": f"CNY {price_str} / {USD_CNY_RATE} × {PRICE_MARKUP_MULTIPLIER} = USD {regular_price}"
                    if regular_price
                    else "",
                },
                {"key": "pipeline_id", "value": str(uuid.uuid4())},
            ],
        }


# 目标市场默认美国——上架 WooCommerce 的商品文案必须为英文。
# 该函数把 Step 5 生成的中文/中英混排 listing 交给 LLM 做一次英文本地化，
# 失败时降级保留原文并在 warnings 里标注，不阻塞主流程。
def _has_cjk(text: str) -> bool:
    """粗判文本是否含中文字符。"""
    if not text:
        return False
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


async def _english_localize_listing_data(listing_data: dict[str, Any]) -> dict[str, Any]:
    """把上架数据中的 name / short_description / description / tags 本地化到英文。

    G1 (2026-10-12): 同时本地化变体（规格）名。此前只翻译了标题/描述/标签，
    18 个变体名仍是中文（「黑色折叠椅」「小方桌三件套（黑色）」），
    在英文店铺前台会直接暴露成中文规格选项 —— 可见的上架质量缺陷。
    """
    try:
        name = listing_data.get("name", "") or ""
        short_desc = listing_data.get("short_description", "") or ""
        long_desc = listing_data.get("description", "") or ""
        tags = [t.get("name", "") for t in listing_data.get("tags", []) if isinstance(t, dict)]
        # 变体名（规格选项）：数组顺序必须与 variations 严格对齐
        variations = listing_data.get("variations") or []
        variation_names = [str(v.get("name") or "") for v in variations if isinstance(v, dict)]
        needs_variation_localization = any(_has_cjk(n) for n in variation_names)

        # 不需要本地化就跳过
        if not (
            _has_cjk(name)
            or _has_cjk(short_desc)
            or _has_cjk(long_desc)
            or any(_has_cjk(t) for t in tags)
            or needs_variation_localization
        ):
            listing_data.setdefault("_localization", {"status": "skipped", "reason": "no CJK content"})
            return listing_data

        keys = [
            "name (max 80 chars, NO Chinese characters allowed)",
            "short_description (max 300 chars plain text, NO Chinese characters)",
            "description (HTML allowed, 200-600 words, NO Chinese characters)",
            "tags (array of 5-8 short English keywords)",
        ]
        if needs_variation_localization:
            keys.append(
                "variation_names (array of strings, EXACTLY the same length and order as "
                "SOURCE_VARIANTS; each entry is the English spec/variant option label, "
                "max 60 chars, NO Chinese characters, keep size/number and color wording, "
                'e.g. "Black Folding Chair", "Small Square Table (Beige)", '
                '"95cm Long Table 5-Piece Set (Black)")'
            )

        # BUG-30 (2026-10-12): 真机前台核对发现，同一个 1688 商品三次本地化分别
        # 得到 Lightwild / TuoTu / Wild Fun 三个不同的品牌名，而且标题里没有品牌、
        # 描述正文里却出现 "Wild Fun ..." —— 前台看起来像另一个商品，也让品牌资产
        # 无法沉淀。源头是 AI 分析提示词要求「没有明确品牌就自己起一个」，现已改为
        # 固定自有品牌；这里再兜一层，保证商标名唯一且标题/描述一致。
        house_brand = ""
        try:
            from app.core.config import settings as _app_settings

            house_brand = (_app_settings.house_brand or "").strip()
        except Exception:
            house_brand = ""

        if house_brand:
            brand_rule = (
                f'The store\'s own brand is EXACTLY "{house_brand}". '
                "Use this exact brand name and no other. Never invent, transliterate or "
                "anglicize an additional brand. Do NOT add 'outdoor', 'gear', or any other "
                "suffix to the brand name — it is just the brand, nothing more. "
                "When you refer to the product inside the description, use exactly the same "
                "product name as the 'name' value you return. "
            )
        else:
            brand_rule = (
                "The store has no brand name. OMIT any brand entirely - do NOT invent, "
                "transliterate or anglicize a brand. When you mention the product inside the "
                "description, use exactly the same product name as the 'name' value you return. "
            )

        prompt = (
            "You are an e-commerce localization expert for a US outdoor gear DTC brand. "
            "Translate and adapt the following Chinese product listing into natural, SEO-friendly "
            "American English. Keep model numbers as-is. "
            + brand_rule
            + "Do NOT add marketing fluff not supported by the source. "
            "Return ONLY a JSON object with keys: " + ", ".join(keys) + ".\n\n"
            f"SOURCE_NAME: {name}\n"
            f"SOURCE_SHORT: {short_desc}\n"
            f"SOURCE_LONG: {long_desc}\n"
            f"SOURCE_TAGS: {', '.join(tags)}\n"
        )
        if needs_variation_localization:
            import json as _json_src

            prompt += f"SOURCE_VARIANTS: {_json_src.dumps(variation_names, ensure_ascii=False)}\n"

        resp = await llm_complete(
            LLMRequest(
                messages=[{"role": "user", "content": prompt}],
                task_type="listing_localization",
                temperature=0.3,
                max_tokens=12000,
                response_format="json_object",
            ),
        )
        import json as _json

        localized = _json.loads(resp.content)

        if isinstance(localized, dict):
            # === 翻译后验证：确保没有中文残留 ===
            localized_name = str(localized.get("name", ""))[:120]
            localized_short = str(localized.get("short_description", ""))[:500]
            localized_long = str(localized.get("description", ""))
            localized_tags = localized.get("tags", [])

            # 检查翻译结果是否还有中文
            if _has_cjk(localized_name):
                logger.warning("Localized name still contains CJK: %s", localized_name)
                # 尝试移除中文，只保留 ASCII 字符
                localized_name = re.sub(r"[\u4e00-\u9fff]+", "", localized_name).strip()
                # 如果移除后为空，使用原始名称的 ASCII 部分
                if not localized_name:
                    localized_name = re.sub(r"[^A-Za-z0-9\s\-]", "", name).strip()[:120]

            if _has_cjk(localized_short):
                logger.warning("Localized short_description still contains CJK")
                localized_short = re.sub(r"[\u4e00-\u9fff]+", "", localized_short).strip()

            if _has_cjk(localized_long):
                logger.warning("Localized description still contains CJK")
                localized_long = re.sub(r"[\u4e00-\u9fff]+", "", localized_long).strip()

            if isinstance(localized_tags, list) and localized_tags:
                # 过滤掉包含中文的标签
                localized_tags = [t for t in localized_tags if not _has_cjk(str(t))]

            # 应用翻译结果
            if localized_name:
                listing_data["name"] = localized_name
                # 英文标题确定后，重新生成纯 ASCII SKU，覆盖 Step5 基于中文名生成的 SKU
                try:
                    from app.services.product_source_identity import (
                        resolve_source_offer_id,
                    )

                    offer_id = resolve_source_offer_id(
                        source_url=str(listing_data.get("source_url") or ""),
                        meta=listing_data if isinstance(listing_data, dict) else None,
                    )
                    if offer_id:
                        listing_data["sku"] = _generate_sku(
                            listing_data["name"],
                            listing_data.get("categories_label", ""),
                            offer_id=offer_id,
                        )
                    else:
                        old_sku = str(listing_data.get("sku") or "")
                        ts_match = re.search(r"(\d{6,})$", old_sku)
                        new_sku = _generate_sku(listing_data["name"], listing_data.get("categories_label", ""))
                        if ts_match:
                            new_sku = re.sub(r"\d{6,}$", ts_match.group(1), new_sku)
                        listing_data["sku"] = new_sku
                except Exception:
                    pass

            if localized_short:
                listing_data["short_description"] = localized_short
            if localized_long:
                listing_data["description"] = localized_long
            if isinstance(localized_tags, list) and localized_tags:
                listing_data["tags"] = [{"name": str(t)[:80]} for t in localized_tags[:10]]

            # G1: 回填英文变体名。长度必须与源一致 —— 不一致说明模型漏项或多项，
            # 此时宁可保留中文也不能错位（错位会把 A 规格的英文名安到 B 规格上，
            # 变成价格与规格对不上的错误商品）。
            localized_variants = localized.get("variation_names")
            if needs_variation_localization and isinstance(localized_variants, list):
                if len(localized_variants) == len(variation_names):
                    applied = 0
                    for i, var in enumerate(variations):
                        if not isinstance(var, dict):
                            continue
                        new_label = str(localized_variants[i] or "").strip()
                        if _has_cjk(new_label):
                            new_label = re.sub(r"[\u4e00-\u9fff]+", "", new_label).strip()
                        if new_label:
                            var["name"] = new_label[:80]
                            applied += 1
                    logger.info(
                        "Localized %d/%d variation labels for %s",
                        applied,
                        len(variation_names),
                        localized_name or name,
                    )
                else:
                    logger.warning(
                        "variation_names length mismatch (%d returned vs %d source); "
                        "keeping source labels to avoid price/spec mismatch",
                        len(localized_variants),
                        len(variation_names),
                    )
            elif needs_variation_localization:
                logger.warning("Localization response missing variation_names; labels stay CJK")

            # G3b: 父商品的属性 options 必须与变体 option 完全一致。
            # WooCommerce 只接受 option 已存在于父商品 attributes[].options 的变体，
            # 否则报 product_invalid_variation_attribute 并丢掉该变体。
            # 变体名刚被换成英文，若 options 仍留中文，18 个变体将被全部拒绝。
            # 因此用本地化后的变体重建 options：去重且保持原顺序。
            for attr in listing_data.get("attributes") or []:
                if not isinstance(attr, dict):
                    continue
                attr["options"] = list(
                    dict.fromkeys(
                        str(v.get("name")).strip()
                        for v in variations
                        if isinstance(v, dict) and str(v.get("name") or "").strip()
                    )
                )

            listing_data.setdefault(
                "_localization",
                {
                    "status": "localized",
                    "provider": resp.provider,
                    "model": resp.model,
                },
            )
        else:
            listing_data.setdefault("_localization", {"status": "degraded", "reason": "LLM returned non-object"})
    except Exception as e:
        logger.warning("English localization failed, keeping source text: %s", e)
        listing_data.setdefault("_localization", {"status": "failed", "reason": str(e)[:300]})
    return listing_data


# 主图方向 → 英文背景/画面描述（生图 prompt 必须英文化，主体不允许保留中文名）
_EN_BG_BY_KEY: dict[str, str] = {
    "white_background": "pure white background, clean and minimal e-commerce studio shot, soft even lighting, product centered",
    "real_scene": "realistic outdoor lifestyle scene in nature, natural daylight, immersive usage context, product clearly visible",
    "promotion_conversion": "vibrant promotional background with strong visual impact, sale campaign mood, bold composition",
}
_EN_BG_BY_NAME: dict[str, str] = {
    "白底清爽": _EN_BG_BY_KEY["white_background"],
    "真实场景": _EN_BG_BY_KEY["real_scene"],
    "促销转化": _EN_BG_BY_KEY["promotion_conversion"],
}


def _english_subject_prompt(english_name: str) -> str:
    return f"{english_name}, premium quality, accurate product appearance, high detail, e-commerce product photography"


def localize_main_image_prompts(main_image_data: dict[str, Any], english_name: str) -> dict[str, Any]:
    """把主图生产结果里用于生图的方向 prompt 主体/背景改写为英文。

    Step3 主图生产在 Step5 英文化之前运行，方向 prompt 的主体原本是中文名。
    在拿到英文 listing 标题后回填，保证最终送进生图模型的 prompt 全英文。
    就地更新并返回 main_image_data。
    """
    if not main_image_data or not english_name:
        return main_image_data
    subject_en = _english_subject_prompt(english_name)
    try:
        # 1) 顶层扁平 directions 数组（前端直接读取/用于生图）
        for d in main_image_data.get("directions", []) or []:
            if not isinstance(d, dict):
                continue
            bg_en = _EN_BG_BY_NAME.get(str(d.get("name", ""))) or _EN_BG_BY_KEY["white_background"]
            d["prompt"] = f"Subject: {subject_en} | Background: {bg_en}"
            prompt_block = d.get("prompt")
        # 2) 底层 step02 三方向结构
        workflow = main_image_data.get("workflow", {}) or {}
        step02 = workflow.get("step02_three_directions", {}) or {}
        for key, d in (step02.get("directions", {}) or {}).items():
            if not isinstance(d, dict):
                continue
            bg_en = _EN_BG_BY_KEY.get(key, _EN_BG_BY_KEY["white_background"])
            p = d.get("prompt")
            if isinstance(p, dict):
                p["subject"] = subject_en
                p["background"] = bg_en
        if main_image_data.get("product_name"):
            main_image_data["product_name"] = english_name
    except Exception as e:
        logger.warning("Localize main image prompts failed (non-blocking): %s", e)
    return main_image_data


def evaluate_v3_gate(evaluation: dict[str, Any]) -> dict[str, Any]:
    """把一次 V3.0 评估结果判定为闸门结论（纯函数，无副作用）。

    闸门只对「有一票否决确定性证据」的产品硬阻断。评分等级为 Reject 但 11 维
    覆盖率不足时，多数维度取的是中性默认分，这种 Reject 是数据缺失的产物而非
    真实低分，按 needs_review 交人工处理，不能据此误杀候选
    （docs/nuotao_product_score_v3.0.md §2.3、§3）。
    """
    veto = evaluation.get("veto") or {}
    failed = [str(item) for item in (veto.get("failed") or [])]
    pending = [str(item) for item in (veto.get("pending") or [])]
    grade = evaluation.get("grade")
    total = evaluation.get("nuotao_total")
    coverage = (evaluation.get("evidence") or {}).get("operational_v2_coverage") or {}
    coverage_ratio = coverage.get("coverage_ratio")

    if failed:
        verdict = GATE_BLOCKED
        reason = f"触发一票否决：{'、'.join(failed)}"
    elif grade == "reject" and (coverage_ratio is None or float(coverage_ratio) < GATE_MIN_COVERAGE_RATIO):
        verdict = GATE_NEEDS_REVIEW
        reason = (
            f"Nuotao Score {total} 为 Reject，但 11 维运营分覆盖率仅 {coverage_ratio}"
            f"（阈值 {GATE_MIN_COVERAGE_RATIO}），多数维度为中性默认分；"
            "需补全成本/供应商等数据后重评，或人工复核放行"
        )
    elif grade == "reject":
        verdict = GATE_NEEDS_REVIEW
        reason = f"Nuotao Score {total} 低于 65（Reject 等级），不建议上架"
    else:
        verdict = GATE_PASSED
        reason = f"无一票否决，Nuotao Score {total}（{grade}）"

    return {
        "verdict": verdict,
        "reason": reason,
        "blocked": verdict == GATE_BLOCKED,
        "auto_list_allowed": verdict == GATE_PASSED,
        "nuotao_total": total,
        "grade": grade,
        "funnel_stage": evaluation.get("funnel_stage"),
        "veto_failed": failed,
        "veto_pending": pending,
        "coverage_ratio": coverage_ratio,
    }


async def check_product_push_gate(
    session: AsyncSession,
    product_id: str,
    *,
    workspace_id: UUID | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """上架推送前的 V3.0 闸门检查（对已落库商品）。

    与 run_v3_gate 的区别：那里为流水线阶段的商品建档并评估，这里直接评估
    既有 Product 行，用于渠道与上架页的推送通道（docs/sop_audit_selection_to_
    listing.md §3.1 记录的「通道②裸奔」）。

    判定规则：
    - blocked（触发一票否决）：硬阻断，force 也不放行；
    - needs_review（低分 / 覆盖率不足 / 评估失败）：需人工显式确认后 force 放行，
      符合 AGENTS.md 3.1「AI 只建议、关键动作人审」；
    - passed：直接放行。

    评估异常（LLM 网关不可用等）按 needs_review 处理，绝不静默放行。
    """
    from app.core.workspace import DEFAULT_WORKSPACE_ID
    from app.models.product import Product
    from app.services.nuotao_selection_service import evaluate_product

    workspace_id = workspace_id or DEFAULT_WORKSPACE_ID
    product = (await session.execute(select(Product).where(Product.id == product_id))).scalar_one_or_none()
    if product is None:
        return {
            "verdict": GATE_NEEDS_REVIEW,
            "blocked": True,
            "force_required": True,
            "reason": f"产品不存在: {product_id}",
        }

    try:
        evaluation = await evaluate_product(
            session,
            product.id,
            workspace_id=workspace_id,
        )
        gate = evaluate_v3_gate(evaluation)
    except Exception as e:
        # 评估不可用时不阻断也不放行，转人工确认
        logger.warning("V3.0 闸门评估失败，转人工确认: product=%s, error=%s", product_id, e)
        return {
            "verdict": GATE_NEEDS_REVIEW,
            "blocked": False,
            "force_required": True,
            "reason": f"V3.0 选品闸门评估失败（{e}），需人工复核确认后继续",
            "product_id": str(product.id),
            "sku": product.sku,
        }

    gate["product_id"] = str(product.id)
    gate["sku"] = product.sku
    gate["blocked"] = bool(gate["blocked"])
    gate["force_required"] = (gate["verdict"] == GATE_NEEDS_REVIEW) and not force
    return gate


def _parse_weight_kg(raw: Any) -> Decimal | None:
    """从 '500g' / '0.5kg' / '1.2 千克' 解析公斤数；解析不出返回 None。"""
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        return raw
    matches = re.findall(r"(\d+(?:\.\d+)?)\s*(kg|kgs|千克|公斤|g|克)?", str(raw).strip().lower())
    if not matches:
        return None
    unit = next((m[1] for m in reversed(matches) if m[1]), "kg")
    # ROUND-4D: 范围值（如 "1462-2100g"）按上界计费，取首数字会低估运费。
    # 仅在明确的数字-数字范围内取上界，避免误伤 "1800g 型号X2" 这类值。
    text = str(raw).strip().lower()
    try:
        if re.search(r"\d\s*[-~–—]\s*\d", text):
            value = max(Decimal(m[0]) for m in matches)
        else:
            value = Decimal(matches[0][0])
    except (ArithmeticError, ValueError):
        return None
    return (value / Decimal("1000")).quantize(Decimal("0.001")) if unit in ("g", "克") else value


def _parse_decimal(raw: Any) -> Decimal | None:
    """从 '¥6.7' / '6.7-19.7' 取第一个数值；取不到返回 None。"""
    if raw is None:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(raw))
    if not match:
        return None
    try:
        return Decimal(match.group())
    except (ArithmeticError, ValueError):
        return None


async def run_v3_gate(
    session: AsyncSession,
    product_info: dict[str, Any],
    listing_data: dict[str, Any],
    *,
    workspace_id: UUID | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """落库候选产品并执行 V3.0 评估，返回闸门结论。

    流水线阶段产品尚未落库，而 V3.0 评估以 Product 行为输入，因此闸门先用上架
    数据创建 candidate 行（同 SKU 已存在则复用，避免重复建档），再评估。产品由
    此进入 V3.0 漏斗，后续可在候选页补全成本/供应商数据重评。

    闸门不伪造成本数据：流水线阶段没有真实落地成本，宁缺勿造，因此不写
    ProductCost，V9/V10 保持 pending（AGENTS.md §1.2.5、§2.1 显式空值处理）。
    """
    from app.core.workspace import DEFAULT_WORKSPACE_ID
    from app.models.product import Product
    from app.services.nuotao_selection_service import evaluate_product
    from app.services.product_source_identity import (
        get_or_create_by_source,
        resolve_source_offer_id,
    )

    workspace_id = workspace_id or DEFAULT_WORKSPACE_ID
    # 来源键先算出来：SKU 生成与幂等建档都要用它。
    source_offer_id = resolve_source_offer_id(
        source_url=product_info.get("source_url"),
        source_id=product_info.get("source_id"),
        meta=product_info if isinstance(product_info, dict) else None,
    )
    # 有来源键时 SKU 由 offer id 确定性派生；listing_data 已带 SKU 则沿用。
    sku = str(listing_data.get("sku") or _generate_sku(str(listing_data.get("name") or ""), offer_id=source_offer_id))
    name = str(listing_data.get("name") or product_info.get("name") or "未命名商品")

    source_price = _parse_decimal(product_info.get("price"))
    sale_price = _parse_decimal(listing_data.get("regular_price"))
    meta = {
        "source": "product_pipeline",
        "source_url": product_info.get("source_url") or None,
        "source_id": product_info.get("source_id") or None,
        "source_price": str(source_price) if source_price is not None else None,
        "sale_price": str(sale_price) if sale_price is not None else None,
        "pipeline_trace_id": trace_id,
    }

    # 「同一个 1688 链接只能有一条活候选」由 source_offer_id 保证，不再只靠 SKU。

    # 自有品牌：固定取配置（默认 nuotao，配置为空则不写）。品牌归因与品牌维度
    # 报表都依赖 Product.brand，此前候选行从不写该字段，导致全部商品「未绑定品牌」。
    house_brand = ""
    try:
        from app.core.config import settings as _app_settings

        house_brand = (_app_settings.house_brand or "").strip()
    except Exception:
        house_brand = ""

    def _build_candidate() -> Product:
        return Product(
            workspace_id=workspace_id,
            sku=sku,
            name=name,
            description=str(listing_data.get("short_description") or "")[:2000] or None,
            category=product_info.get("category") or None,
            status="draft",
            candidate_status="candidate",
            source="1688" if product_info.get("source_url") else "pipeline",
            source_url=product_info.get("source_url") or None,
            source_offer_id=source_offer_id,
            weight_kg=_parse_weight_kg(product_info.get("weight")),
            target_market=str(product_info.get("target_market") or "US"),
            brand=house_brand or None,
            meta=meta,
        )

    product, created = await get_or_create_by_source(
        session,
        workspace_id=workspace_id,
        source_offer_id=source_offer_id,
        build=_build_candidate,
        fallback_sku=sku,
    )
    if not created:
        # 命中已有候选（按来源键或历史 SKU）：同步本次运行的最新信息，不重复建档。
        product.name = name
        product.category = product.category or product_info.get("category") or None
        if house_brand:
            product.brand = house_brand
        product.meta = {
            **(product.meta or {}),
            **{key: value for key, value in meta.items() if value is not None},
        }
        if product.weight_kg is None:
            product.weight_kg = _parse_weight_kg(product_info.get("weight"))

    # BUG-13 (2026-09-20): listing_data already carries the media and taxonomy
    # this pipeline produced - 1688 originals + AI-generated images, tags - and
    # product_info carries the parsed weight / dimensions / attributes. None of
    # it was persisted here, so every product reached the store without a main
    # image, tags or attributes. listing_data only went back to the caller in
    # the pipeline result; it never reached the product row.
    from sqlalchemy.orm.attributes import flag_modified

    from app.services.listing_gate import (
        collect_attributes,
        normalise_listing_images,
        normalise_listing_tags,
        parse_dimensions,
    )

    listing_media = normalise_listing_images(listing_data.get("main_images") or listing_data.get("images"))
    listing_tag_names = normalise_listing_tags(listing_data.get("tags"))
    listing_attrs = collect_attributes(product_info)
    listing_dims = parse_dimensions(product_info.get("dimensions"))

    if listing_media and not (product.meta or {}).get("main_images"):
        product.meta = {**(product.meta or {}), "main_images": listing_media}
    if listing_tag_names and not product.tags:
        product.tags = listing_tag_names
    if listing_attrs and not product.attributes:
        product.attributes = listing_attrs
    if listing_dims and not product.dimensions:
        product.dimensions = listing_dims

    # BUG-15: 把本次进入管线的原始商品输入（价格/SKU 变体/属性/原图）随产品行落库。
    # 此前只留了 source_url/source_id，导致从候选池重跑管线时拿不到变体，
    # 多规格商品退化成单 SKU；只能靠重新抓 1688 补救（1-2 分钟且依赖上游可用）。
    # 落库后回填是纯本地读取，稳定且瞬时。
    pipeline_input_snapshot = {
        "price": product_info.get("price"),
        "variations": product_info.get("variations") or [],
        "attributes": product_info.get("attributes") or [],
        "images": product_info.get("images") or [],
        "dimensions": product_info.get("dimensions"),
        "weight": product_info.get("weight"),
    }
    has_snapshot_value = bool(pipeline_input_snapshot["variations"] or pipeline_input_snapshot["price"])
    if has_snapshot_value:
        product.meta = {
            **(product.meta or {}),
            "pipeline_input": pipeline_input_snapshot,
        }
        flag_modified(product, "meta")

    # The products JSON columns are plain JSON with no MutableDict, so plain
    # reassignment is not reliably flushed. Flag each column we actually touched
    # - this is the pattern that verifiably persisted in production.
    if listing_media:
        flag_modified(product, "meta")
    if listing_tag_names:
        flag_modified(product, "tags")
    if listing_attrs:
        flag_modified(product, "attributes")
    if listing_dims:
        flag_modified(product, "dimensions")
    if product.weight_kg is None:
        product.weight_kg = _parse_weight_kg(product_info.get("weight"))

    await session.flush()

    evaluation = await evaluate_product(session, product.id, workspace_id=workspace_id, trace_id=trace_id)
    gate = evaluate_v3_gate(evaluation)
    gate["product_id"] = str(product.id)
    gate["sku"] = sku
    gate["dimensions"] = evaluation.get("dimensions")
    await session.flush()
    return gate


async def _remember_listed_product(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    sku: str | None,
    wc_id: Any,
) -> None:
    """上架成功后把 WooCommerce 商品 ID 写回本地主数据（幂等）。

    Step 7 ``auto_list`` 此前**不回写**：只有 ``/product-pipeline/confirm-list`` 会通过
    ``upsert_local_listed_product`` 写。于是这条路径上架的本地商品永远没有
    ``meta.woocommerce_id``，之后任何一次推送都会把它当成新商品再 POST 一次。

    回写失败不影响流水线结果——商品确实已经在 WooCommerce 上架了，这里只补本地关联。
    """
    from app.models.product import Product
    from app.services.wc_product_link_service import remember_wc_product

    normalized = str(sku or "").strip()
    if not normalized or not wc_id:
        return
    try:
        product = (
            (
                await session.execute(
                    select(Product).where(
                        Product.workspace_id == workspace_id,
                        Product.sku == normalized,
                        Product.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .first()
        )
        if product is None:
            logger.warning("上架成功但本地找不到对应商品，跳过关联回写 sku=%s", normalized)
            return
        await remember_wc_product(session, product=product, wc_id=int(wc_id))
        await session.flush()
    except Exception as exc:
        logger.warning("回写 WooCommerce 关联失败 sku=%s: %s", normalized, exc)


def _is_blank(value: Any) -> bool:
    """判断 product_info 字段是否「未提供」：None/空串/空列表都算空。"""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) == 0
    return False


def _variation_price_profile(variations: Any) -> tuple[int, int]:
    """变体价格画像：(有价格的变体数, 不同价格值的个数)。"""
    if not isinstance(variations, list):
        return (0, 0)
    prices = [
        str(v.get("price")).strip() for v in variations if isinstance(v, dict) and str(v.get("price") or "").strip()
    ]
    return (len(prices), len(set(prices)))


def _variations_look_degenerate(variations: Any) -> bool:
    """多变体却只有一个价格（或全部无价），视为抓取退化的可疑数据。

    BUG-27 (2026-10-12): 真机实测同一个 1688 offer 的两次抓取质量差异极大——
    一次返回各 SKU 真实价（¥12/¥20/¥34…），另一次把 18 个变体全填成基准价 ¥12。
    后者会让「小方桌五件套」和「折叠椅」卖同一个价，是直接的定价事故。
    """
    if not isinstance(variations, list) or len(variations) < 2:
        return False
    _priced, distinct = _variation_price_profile(variations)
    # distinct==0 表示一个价都没抓到，==1 表示多个变体共用同一个价，两者都不可信。
    return distinct <= 1


def _prefer_richer_variations(merged: dict[str, Any], snapshot_variations: Any) -> tuple[dict[str, Any], int]:
    """当本次传入的变体价格退化、而落库快照更丰富时，用快照逐条修正。

    只在「长度一致」且「快照确实更丰富（有多个不同价）」时生效，并按变体名对齐
    （名字完全对不上则退回按下标对齐）——宁可少修也不能错位，错位会把 A 规格的
    价格安到 B 规格上，比价格塌缩更难发现。
    """
    current = merged.get("variations")
    if not _variations_look_degenerate(current):
        return merged, 0
    if not isinstance(snapshot_variations, list) or len(snapshot_variations) != len(current):
        return merged, 0
    snap_priced, snap_distinct = _variation_price_profile(snapshot_variations)
    if snap_distinct <= 1:
        return merged, 0

    # 按名字建立快照索引；名字对不上的条目退化为下标对齐。
    by_name: dict[str, dict[str, Any]] = {}
    for item in snapshot_variations:
        if isinstance(item, dict) and str(item.get("name") or "").strip():
            by_name.setdefault(str(item["name"]).strip(), item)

    fixed: list[dict[str, Any]] = []
    repaired = 0
    for idx, var in enumerate(current):
        if not isinstance(var, dict):
            fixed.append(var)
            continue
        src = by_name.get(str(var.get("name") or "").strip())
        if src is None:
            candidate = snapshot_variations[idx]
            src = candidate if isinstance(candidate, dict) else None
        if src is None:
            fixed.append(var)
            continue
        updated = dict(var)
        snap_price = str(src.get("price") or "").strip()
        if snap_price and snap_price != str(updated.get("price") or "").strip():
            updated["price"] = snap_price
            repaired += 1
        # 补齐本此抓取缺失的标识字段，但不覆盖已有值
        for key in ("sku", "name", "stock_quantity"):
            if _is_blank(updated.get(key)) and not _is_blank(src.get(key)):
                updated[key] = src.get(key)
        fixed.append(updated)

    if repaired:
        merged = {**merged, "variations": fixed}
    return merged, repaired


async def _hydrate_product_info(
    product_info: dict[str, Any],
    *,
    session: AsyncSession | None,
    workspace_id: UUID | None,
) -> dict[str, Any]:
    """补齐 ``product_info`` 中缺失的价格与 SKU 变体。

    BUG-15 (2026-10-12): 前端「管线执行」页从**既有候选行**运行时，请求体只是
    按产品行拼出的薄壳（name/category/sku/source_url），``price`` 为空且没有
    ``variations``。结果多规格 1688 商品退化成单 SKU 简单商品、售价为空。

    回填分两级，先便宜后昂贵：

    1. 读产品行 ``meta.pipeline_input`` 快照（首次跑管线时落库），纯本地读取；
    2. 快照缺失时才按来源键重抓 1688（带缓存，1-2 分钟且依赖上游可用）。

    无论如何都**只补空字段**：调用方显式传入的值优先，人工改过的价格或规格
    不会被回填冲掉。任何失败都降级返回原值，绝不阻塞主管线。
    """
    needs_price = _is_blank(product_info.get("price"))
    needs_variations = _is_blank(product_info.get("variations"))

    source_url = str(product_info.get("source_url") or "").strip()
    source_id = str(product_info.get("source_id") or "").strip()
    # 前端选中候选时带上的本地产品行主键，定位最可靠（来源键/SKU 都可能漂移）。
    explicit_id = str(product_info.get("product_id") or "").strip()

    # 定位产品行，优先级：显式主键 → 来源键 → SKU。
    row = None
    if session is not None:
        from sqlalchemy import select as sa_select

        from app.core.workspace import DEFAULT_WORKSPACE_ID
        from app.models.product import Product as ProductModel
        from app.services.product_source_identity import (
            find_live_by_source,
            resolve_source_offer_id,
        )

        ws = workspace_id or DEFAULT_WORKSPACE_ID
        if explicit_id:
            try:
                row = (
                    (
                        await session.execute(
                            sa_select(ProductModel)
                            .where(
                                ProductModel.id == uuid.UUID(explicit_id),
                                ProductModel.deleted_at.is_(None),
                            )
                            .limit(1)
                        )
                    )
                    .scalars()
                    .first()
                )
            except (ValueError, AttributeError, TypeError):
                logger.warning("Ignoring non-UUID product_id=%r in hydrate", explicit_id)

        if row is None:
            offer_id = resolve_source_offer_id(
                source_url=product_info.get("source_url"),
                source_id=product_info.get("source_id"),
                meta=product_info if isinstance(product_info, dict) else None,
            )
            if offer_id:
                row = await find_live_by_source(session, workspace_id=ws, source_offer_id=offer_id)
        if row is None:
            sku = str(product_info.get("sku") or "").strip()
            if sku:
                row = (
                    (
                        await session.execute(
                            sa_select(ProductModel)
                            .where(
                                ProductModel.workspace_id == ws,
                                ProductModel.sku == sku,
                                ProductModel.deleted_at.is_(None),
                            )
                            .limit(1)
                        )
                    )
                    .scalars()
                    .first()
                )

    merged = dict(product_info)
    if row is not None:
        row_meta = row.meta if isinstance(row.meta, dict) else {}
        source_url = source_url or str(row.source_url or row_meta.get("source_url") or "").strip()
        source_id = source_id or str(row.source_offer_id or row_meta.get("source_id") or "").strip()
        # 记下这一行是谁：随后的「同链接只能上架一次」去重必须排除它自己，
        # 否则对既有候选重跑管线会被自己的记录判为重复而直接失败。
        merged["_hydrated_product_id"] = str(row.id)

        # 一级：用落库快照直接补，不再打扰 1688
        snapshot = row_meta.get("pipeline_input")
        if isinstance(snapshot, dict):
            snap_filled: list[str] = []
            for key, value in snapshot.items():
                if _is_blank(merged.get(key)) and not _is_blank(value):
                    merged[key] = value
                    snap_filled.append(key)
            if snap_filled:
                logger.info(
                    "Hydrated product_info for %s from meta.pipeline_input; filled=%s " "(variations=%d, price=%s)",
                    product_info.get("name"),
                    ",".join(snap_filled),
                    len(merged.get("variations") or []),
                    merged.get("price"),
                )

            # BUG-27: 快照补空只解决「没有」，解决不了「有但错」。
            # 本次抓取把 18 个变体全填成同一个价时，快照里各 SKU 的真实价
            # 必须覆盖回来，否则多规格商品会统一定价。
            merged, repaired = _prefer_richer_variations(merged, snapshot.get("variations"))
            if repaired:
                logger.warning(
                    "Variation prices looked degenerate for %s; restored %d price(s) "
                    "from meta.pipeline_input snapshot",
                    product_info.get("name"),
                    repaired,
                )

    # BUG-23 (2026-10-12): 「定位自己是哪一行」必须在「是否需要回填」判断之前完成。
    # 导入链路传入的 product_info 已带齐 price 与 variations，原先函数开头的提前
    # 返回让 _hydrated_product_id 从未写入，紧接着的「同一链接只能上架一次」去重
    # 就把本次导入刚建/刚更新的那一行当成重复记录并抛 PipelineError —— 前端表现
    # 为「导入成功、表单已填，但工作流毫无反应」。自我识别与回填是两件事，不能耦合。
    if not needs_price and not needs_variations:
        return merged

    # 二级：快照仍不足以回答问题时才重抓 1688
    if not _is_blank(merged.get("price")) and not _is_blank(merged.get("variations")):
        return merged

    lookup = source_url or source_id
    if not lookup:
        logger.info(
            "Hydrate skipped: no 1688 source for product %s (price=%s, variations=%s)",
            product_info.get("name"),
            needs_price,
            needs_variations,
        )
        return merged

    try:
        fetched = await _cached_fetch_1688_product(lookup)
    except Exception as exc:  # 回填是尽力而为，绝不能拖垮主管线
        logger.warning("Hydrate fetch failed for %s: %s", lookup, exc)
        return merged

    if not fetched.get("success"):
        logger.warning("Hydrate fetch unsuccessful for %s: %s", lookup, fetched.get("error"))
        return merged

    fresh = (fetched.get("data") or {}).get("product_info") or {}
    if not fresh:
        return merged

    filled: list[str] = []
    for key, value in fresh.items():
        if _is_blank(merged.get(key)) and not _is_blank(value):
            merged[key] = value
            filled.append(key)

    if filled:
        logger.info(
            "Hydrated product_info for %s from %s (network); filled=%s " "(variations=%d, price=%s)",
            product_info.get("name"),
            lookup,
            ",".join(filled),
            len(merged.get("variations") or []),
            merged.get("price"),
        )
    return merged


async def run_pipeline(
    product_info: dict[str, Any],
    *,
    auto_list: bool = False,
    include_images: bool = False,
    session: AsyncSession | None = None,
    workspace_id: UUID | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """
    运行完整的产品端到端工作流

    Args:
        product_info: 商品信息
        auto_list: 是否自动上架（默认False，需要人工确认）
        include_images: 是否包含图片生成（需要数据库session，默认False）
        session: 数据库会话。传入时执行 V3.0 选品闸门（落库候选并评估否决），
            为 None 时闸门标记 skipped、不评估也不阻断，保持旧调用方行为不变。
        workspace_id: 工作空间 ID，闸门落库使用；缺省用默认工作空间
        trace_id: 全链路追踪 ID

    Returns:
        工作流结果
    """
    pipeline_id = str(uuid.uuid4())
    start_time = time.time()
    steps_result: dict[str, Any] = {}
    errors: list[str] = []

    logger.info("Pipeline %s started for product: %s", pipeline_id, product_info.get("name", "unknown"))

    # BUG-15: 从既有候选行运行时请求体是薄壳（无价格/无变体），先按来源键回填，
    # 否则多规格商品会退化成单 SKU 简单商品、售价为空。
    product_info = await _hydrate_product_info(product_info, session=session, workspace_id=workspace_id)

    # ===== 1688链接去重检查（业务规则：同一链接只能上架一次） =====
    if session is not None:
        source_url = product_info.get("source_url", "").strip()
        source_offer_id = product_info.get("source_id", "").strip()
        if source_url or source_offer_id:
            from sqlalchemy import select as sa_select

            from app.core.workspace import DEFAULT_WORKSPACE_ID
            from app.models.product import Product as ProductModel

            conditions = [
                ProductModel.workspace_id == (workspace_id or DEFAULT_WORKSPACE_ID),
                (ProductModel.source_url == source_url) if source_url else False,
                ProductModel.status.notin_(["deleted", "trash"]),
            ]
            # 对既有候选重跑管线时，这一行就是来源本身，必须排除自己，
            # 否则「同一链接只能上架一次」会把自己的记录判为重复而阻断重跑。
            hydrated_id = str(product_info.get("_hydrated_product_id") or "").strip()
            current_sku = str(product_info.get("sku") or "").strip()
            if hydrated_id:
                try:
                    conditions.append(ProductModel.id != uuid.UUID(hydrated_id))
                except (ValueError, AttributeError, TypeError):
                    logger.warning("Invalid _hydrated_product_id=%r, skipping self-exclusion", hydrated_id)
            existing = await session.execute(sa_select(ProductModel).where(*conditions).limit(1))
            duplicate = existing.scalar_one_or_none()
            if duplicate and current_sku and duplicate.sku == current_sku:
                # 同一个 SKU 的自身记录（历史运行的幂等重跑），不是重复上架
                duplicate = None
            if duplicate:
                raise PipelineError(
                    f"该1688商品已存在系统中（ID: {duplicate.id}，SKU: {duplicate.sku}，状态: {duplicate.status}）。"
                    f"同一链接禁止重复上架。如需重新上架，请先删除原有记录。"
                )
            logger.info(
                "Pipeline %s passed duplicate check: source_url=%s source_offer_id=%s",
                pipeline_id,
                source_url,
                source_offer_id,
            )

    try:
        # Step 1: 商品信息输入
        steps_result["input"] = {
            "status": "completed",
            "data": product_info,
            "timestamp": datetime.now().isoformat(),
        }
        logger.info("Pipeline %s Step 1 (input) completed", pipeline_id)

        # Step 2: AI产品分析
        try:
            analysis_result = await analyze_and_generate_report(product_info)
            if analysis_result["success"]:
                steps_result["analysis"] = {
                    "status": "completed",
                    "data": {
                        "ai_recognition": analysis_result["data"]["ai_recognition"],
                        "product_report": analysis_result["data"]["product_report"],
                    },
                    "timestamp": datetime.now().isoformat(),
                }
                logger.info("Pipeline %s Step 2 (analysis) completed", pipeline_id)
            else:
                raise PipelineError(analysis_result.get("error", "Analysis failed"))
        except Exception as e:
            errors.append(f"Analysis failed: {e!s}")
            steps_result["analysis"] = {"status": "failed", "error": str(e)}
            logger.error("Pipeline %s Step 2 (analysis) failed: %s", pipeline_id, str(e))

        # 获取产品报告（如果分析成功）
        product_report = steps_result.get("analysis", {}).get("data", {}).get("product_report", {})

        # Step 2.5: 产品数据就绪门禁 (SOP Step 1.5)
        # Validates weight, dimensions, material, etc. before image generation.
        # Does NOT block — logs warnings and continues, but marks readiness in result.
        try:
            readiness = check_readiness(product_info, trace_id=trace_id or pipeline_id)
            steps_result["readiness"] = {
                "status": "completed",
                "ready": readiness.ready,
                "score": str(readiness.score),
                "missing_fields": readiness.missing_fields,
                "present_fields": readiness.present_fields,
                "recommendations": readiness.recommendations,
                "report": format_readiness_report(readiness),
                "timestamp": datetime.now().isoformat(),
            }
            if not readiness.ready:
                logger.warning(
                    "Pipeline %s Step 2.5 (readiness) WARNING: score=%.1f missing=%s",
                    pipeline_id,
                    float(readiness.score),
                    readiness.missing_fields,
                )
            else:
                logger.info(
                    "Pipeline %s Step 2.5 (readiness) passed: score=%.1f",
                    pipeline_id,
                    float(readiness.score),
                )
        except Exception as e:
            steps_result["readiness"] = {"status": "skipped", "error": str(e)}
            logger.warning("Pipeline %s Step 2.5 (readiness) skipped: %s", pipeline_id, str(e))

        # Step 3: 主图生产
        try:
            main_image_result = run_main_image_workflow(product_info)
            if main_image_result["success"]:
                main_image_data = main_image_result["data"]

                # BUG #5 fix: 生成实际图片（使用 Pollinations.ai 免费模型）
                if session and main_image_data.get("directions"):
                    try:
                        from app.services.image_generation_service import generate_image_and_save

                        generated_images = []
                        directions = main_image_data.get("directions", [])

                        # 为每个方向生成一张图片（最多 3 张）
                        for i, direction in enumerate(directions[:3]):
                            direction_name = direction.get("direction", "")
                            description = direction.get("description", "")

                            # 构建英文 Prompt（将中文翻译为英文，用于 AI 图片生成）
                            # 简单翻译：移除中文，保留英文关键词
                            name_en = product_info.get("name", "product")
                            # 尝试提取英文部分（如果有）
                            import re

                            en_parts = re.findall(r"[a-zA-Z]+", name_en)
                            if en_parts:
                                name_en = " ".join(en_parts[:10])
                            else:
                                name_en = "outdoor folding chair"  # 默认英文描述

                            direction_en = direction_name
                            # 翻译常见方向名称
                            direction_map = {
                                "白底清爽": "white background clean",
                                "真实场景": "realistic outdoor scene",
                                "促销转化": "promotional sale",
                                "生活方式": "lifestyle scene",
                                "细节展示": "product detail closeup",
                            }
                            direction_en = direction_map.get(direction_name, "product photography")

                            description_en = description
                            # 简单移除中文字符，保留英文
                            description_en = re.sub(r"[\u4e00-\u9fff]+", " ", description_en)
                            description_en = " ".join(description_en.split())  # 清理多余空格

                            prompt = f"{name_en}, {direction_en}, {description_en}, premium quality, e-commerce photography, high detail"

                            # 使用 Pollinations.ai 免费模型
                            gen_task = await generate_image_and_save(
                                session,
                                prompt=prompt,
                                use_case="main_image",
                                model=None,
                                width=1024,
                                height=1024,
                            )

                            if gen_task and gen_task.image_url:
                                generated_images.append(gen_task.image_url)
                                logger.info(
                                    "Pipeline %s Step 3: generated image %d/%d: %s",
                                    pipeline_id,
                                    i + 1,
                                    min(3, len(directions)),
                                    gen_task.image_url,
                                )

                        if generated_images:
                            main_image_data["generated_images"] = generated_images
                            logger.info(
                                "Pipeline %s Step 3: successfully generated %d images",
                                pipeline_id,
                                len(generated_images),
                            )
                    except Exception as img_err:
                        logger.warning("Pipeline %s Step 3: image generation failed: %s", pipeline_id, str(img_err))

                steps_result["main_image"] = {
                    "status": "completed",
                    "data": main_image_data,
                    "timestamp": datetime.now().isoformat(),
                }
                logger.info("Pipeline %s Step 3 (main_image) completed", pipeline_id)
            else:
                raise PipelineError(main_image_result.get("error", "Main image generation failed"))
        except Exception as e:
            errors.append(f"Main image generation failed: {e!s}")
            steps_result["main_image"] = {"status": "failed", "error": str(e)}
            logger.error("Pipeline %s Step 3 (main_image) failed: %s", pipeline_id, str(e))

        # Step 4: 生图Prompt生成
        try:
            if product_report:
                # 生成主图Prompt（白底清爽方向）
                main_prompt_result = generate_full_prompt(product_report, page_type="brand_scene")
                # 生成详情页Prompt
                detail_prompt_result = generate_full_prompt(product_report, page_type="feature_selling")

                steps_result["prompt"] = {
                    "status": "completed",
                    "data": {
                        "main_image_prompt": main_prompt_result["data"]["full_prompt"]
                        if main_prompt_result["success"]
                        else "",
                        "detail_image_prompt": detail_prompt_result["data"]["full_prompt"]
                        if detail_prompt_result["success"]
                        else "",
                        "prompt_parts": main_prompt_result["data"]["parts"] if main_prompt_result["success"] else {},
                    },
                    "timestamp": datetime.now().isoformat(),
                }
                logger.info("Pipeline %s Step 4 (prompt) completed", pipeline_id)
            else:
                steps_result["prompt"] = {"status": "skipped", "reason": "No product report available"}
        except Exception as e:
            errors.append(f"Prompt generation failed: {e!s}")
            steps_result["prompt"] = {"status": "failed", "error": str(e)}
            logger.error("Pipeline %s Step 4 (prompt) failed: %s", pipeline_id, str(e))

        # Step 5: 上架数据生成（含英文本地化，目标市场默认 US）
        try:
            main_image_data = steps_result.get("main_image", {}).get("data", {})
            listing_data = _generate_listing_data(product_info, product_report, main_image_data)
            listing_data = await _english_localize_listing_data(listing_data)
            # 用英文标题回填主图方向 prompt 的主体/背景，保证送生图模型全英文
            try:
                english_name = listing_data.get("name", "")
                if english_name and not _has_cjk(english_name):
                    localized_mi = localize_main_image_prompts(main_image_data, english_name)
                    steps_result["main_image"]["data"] = localized_mi
            except Exception as loc_err:
                logger.warning("Backfill English main-image prompt failed: %s", loc_err)
            steps_result["listing_data"] = {
                "status": "completed",
                "data": listing_data,
                "timestamp": datetime.now().isoformat(),
            }
            logger.info(
                "Pipeline %s Step 5 (listing_data) completed; localization=%s",
                pipeline_id,
                listing_data.get("_localization", {}).get("status", "n/a"),
            )
        except Exception as e:
            errors.append(f"Listing data generation failed: {e!s}")
            steps_result["listing_data"] = {"status": "failed", "error": str(e)}
            logger.error("Pipeline %s Step 5 (listing_data) failed: %s", pipeline_id, str(e))

        # Step 6: V3.0 选品闸门（六维评分 + V1-V12 一票否决 + 漏斗阶段）
        # 闸门必须在上架之前：被一票否决的产品不允许进入 WooCommerce，否则
        # 「主动拒绝不适合 Nuotao 的商品」这条 V3.0 核心策略形同虚设。
        gate: dict[str, Any] | None = None
        if session is not None:
            try:
                gate_listing_data = steps_result.get("listing_data", {}).get("data", {})
                if not gate_listing_data:
                    raise PipelineError("无上架数据，无法执行 V3.0 闸门")
                gate = await run_v3_gate(
                    session,
                    product_info,
                    gate_listing_data,
                    workspace_id=workspace_id,
                    trace_id=trace_id or f"pipeline-{pipeline_id}",
                )
                steps_result["v3_gate"] = {
                    "status": "completed",
                    "data": gate,
                    "timestamp": datetime.now().isoformat(),
                }
                logger.info(
                    "Pipeline %s Step 6 (v3_gate) completed: verdict=%s, nuotao=%s, failed=%s",
                    pipeline_id,
                    gate.get("verdict"),
                    gate.get("nuotao_total"),
                    gate.get("veto_failed"),
                )
            except Exception as e:
                errors.append(f"V3.0 gate failed: {e!s}")
                steps_result["v3_gate"] = {"status": "failed", "error": str(e)}
                logger.error("Pipeline %s Step 6 (v3_gate) failed: %s", pipeline_id, str(e))
        else:
            steps_result["v3_gate"] = {
                "status": "skipped",
                "reason": "未提供数据库会话，V3.0 选品闸门未执行",
            }
            logger.warning("Pipeline %s Step 6 (v3_gate) skipped: no DB session supplied", pipeline_id)

        # Step 7: 上架WooCommerce（可选，需要人工确认；被闸门否决则阻断）
        # 闸门否决要在人工确认前就暴露：若仍提示「请确认上架」，被否决的产品
        # 会被人工放行，闸门等于没装。
        gate_blocked = bool(gate and gate.get("blocked"))
        gate_needs_review = bool(gate and gate.get("verdict") == GATE_NEEDS_REVIEW)

        if gate_blocked:
            steps_result["listing"] = {
                "status": "blocked",
                "error": f"V3.0 闸门否决，禁止上架：{(gate or {}).get('reason')}",
                "gate": gate,
                "message": "产品触发一票否决，不允许上架；如需上架须人工复核并留档",
            }
            logger.warning(
                "Pipeline %s Step 7 (listing) blocked by V3.0 gate: %s",
                pipeline_id,
                (gate or {}).get("veto_failed"),
            )
        elif gate_needs_review:
            # Needs-review is checked BEFORE auto_list: with auto_list ahead, this
            # branch was unreachable and a flagged product would be pushed to
            # WooCommerce anyway - the gate degraded to a footnote. Review is a
            # business decision and must win over an automation flag.
            steps_result["listing"] = {
                "status": "pending_review",
                "gate": gate,
                "message": f"V3.0 闸门待人工复核：{(gate or {}).get('reason')}",
            }
        elif auto_list:
            try:
                listing_data = steps_result.get("listing_data", {}).get("data", {})
                if listing_data:
                    # 检查是否管制物品
                    restricted, reason = is_restricted(listing_data.get("name", ""), listing_data.get("sku", ""))
                    if restricted:
                        raise PipelineError(f"Product is restricted: {reason}")

                    listing_result = list_to_woocommerce(listing_data, status="draft")
                    steps_result["listing"] = {
                        "status": "completed" if listing_result.get("success") else "failed",
                        "data": listing_result,
                        "timestamp": datetime.now().isoformat(),
                    }
                    if listing_result.get("success"):
                        logger.info(
                            "Pipeline %s Step 7 (listing) completed: WC ID=%s",
                            pipeline_id,
                            listing_result.get("woocommerce_id"),
                        )
                        # 上架成功必须回写本地关联，否则本地行永远没有
                        # meta.woocommerce_id，后续任何一次推送都会重新 POST 建新商品。
                        if session is not None and listing_result.get("woocommerce_id"):
                            from app.core.workspace import DEFAULT_WORKSPACE_ID

                            # FIX: 先 upsert 本地商品主数据（若不存在），保证 products 表有记录，
                            # 否则 _remember_listed_product 会因「本地找不到对应商品」跳过关联回写。
                            try:
                                up = await upsert_local_listed_product(
                                    session,
                                    listing_data=listing_data,
                                    wc_result=listing_result,
                                    workspace_id=workspace_id or DEFAULT_WORKSPACE_ID,
                                    source_url=str((product_info or {}).get("source_url") or ""),
                                )
                                if up.get("product_id"):
                                    logger.info(
                                        "Pipeline %s local product upserted: product_id=%s created=%s",
                                        pipeline_id,
                                        up.get("product_id"),
                                        up.get("created"),
                                    )
                            except Exception as upsert_exc:
                                logger.warning(
                                    "Pipeline %s local product upsert failed: %s",
                                    pipeline_id,
                                    upsert_exc,
                                )

                            await _remember_listed_product(
                                session,
                                workspace_id=workspace_id or DEFAULT_WORKSPACE_ID,
                                sku=listing_data.get("sku"),
                                wc_id=listing_result.get("woocommerce_id"),
                            )
                    else:
                        errors.append(f"Listing failed: {listing_result.get('error')}")
                        logger.error(
                            "Pipeline %s Step 7 (listing) failed: %s", pipeline_id, listing_result.get("error")
                        )
            except Exception as e:
                errors.append(f"Listing failed: {e!s}")
                steps_result["listing"] = {"status": "failed", "error": str(e)}
                logger.error("Pipeline %s Step 7 (listing) failed: %s", pipeline_id, str(e))
        else:
            steps_result["listing"] = {
                "status": "pending_confirmation",
                "gate": gate,
                "message": "上架数据已生成，请人工确认后执行上架",
            }

        # 计算总体状态。闸门否决是明确的业务结论，不是技术错误：单独给出
        # blocked 状态，让调用方能区分「跑失败了」和「被选品策略拒绝了」。
        completed_steps = sum(1 for s in steps_result.values() if s.get("status") == "completed")
        total_steps = len(PIPELINE_STEPS)
        gate_verdict = (gate or {}).get("verdict")
        if gate_blocked:
            overall_status = "blocked"
        elif errors:
            overall_status = "partial" if completed_steps > 0 else "failed"
        else:
            overall_status = "completed"

        elapsed_time = time.time() - start_time

        result = {
            "success": overall_status in ["completed", "partial"],
            "data": {
                "pipeline_id": pipeline_id,
                "status": overall_status,
                "completed_steps": completed_steps,
                "total_steps": total_steps,
                "progress": round(completed_steps / total_steps * 100, 1),
                "elapsed_time_seconds": round(elapsed_time, 2),
                "steps": steps_result,
                "errors": errors,
                "product_name": _safe_get(product_info, "name", ""),
                "sku": steps_result.get("listing_data", {}).get("data", {}).get("sku", ""),
                # V3.0 闸门结论：调用方据此决定是否允许确认上架
                "v3_gate": gate,
                "gate_verdict": gate_verdict,
                "gate_blocked": gate_blocked,
                "gate_needs_review": gate_needs_review,
            },
            "error": None if not errors else f"{len(errors)} errors occurred",
        }
        if gate_blocked:
            result["error"] = f"V3.0 选品闸门否决，禁止上架：{(gate or {}).get('reason')}"

        logger.info(
            "Pipeline %s finished: status=%s, completed=%d/%d, errors=%d",
            pipeline_id,
            overall_status,
            completed_steps,
            total_steps,
            len(errors),
        )

        return result

    except Exception as e:
        logger.error("Pipeline %s unexpected error: %s", pipeline_id, str(e))
        return {
            "success": False,
            "data": {
                "pipeline_id": pipeline_id,
                "status": "failed",
                "steps": steps_result,
                "errors": [str(e)],
            },
            "error": str(e),
        }


# ============ 自动补齐图片 ============

_MAIN_IMG_PROMPTS = [
    "pure white background, professional e-commerce product photography, {product_name}, front view, studio lighting, high detail",
    "pure white background, clean e-commerce hero shot, {product_name}, angled front view, soft shadows, sharp focus",
    "lifestyle outdoor scene, {product_name} in use at a camping site, golden hour lighting, natural setting",
    "detail closeup shot, {product_name}, highlighting premium build quality, macro photography style",
    "lifestyle scene, {product_name} on a picnic table in a forest clearing, warm natural light",
]

_DETAIL_IMG_PROMPTS = [
    "product specification diagram, {product_name}, showing dimensions and features, clean infographic style, white background",
    "folded state showcase, {product_name} compactly folded, portability feature highlight, clean background",
    "assembly instructions, {product_name} being set up step by step, clear and simple visual guide",
    "scale comparison, {product_name} next to common outdoor items for size reference, studio lighting",
    "weather resistance demo, {product_name} in outdoor rain, water-resistant feature showcase",
    "weight demonstration, {product_name} being carried easily by one hand, ultralight feature highlight",
]


async def _auto_generate_missing_images(
    session: AsyncSession,
    listing_data: dict[str, Any],
    pipeline_result: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """当图片齐套门禁未通过时，自动调用 AI 生图补齐缺失的主图和详情图。

    Returns:
        (updated_listing_data, gen_stats)
        gen_stats: {"generated_main": int, "generated_detail": int, "total_generated": int, "errors": list}
    """
    from app.services.image_generation_service import generate_image_and_save

    product_name = listing_data.get("name", "")
    short_desc = listing_data.get("short_description", "") or listing_data.get("description", "")
    selling_points = listing_data.get("selling_points", [])

    gen_stats = {"generated_main": 0, "generated_detail": 0, "total_generated": 0, "errors": []}

    # 收集已有图片
    existing_main = _dedupe_real_image_urls(listing_data.get("main_images"))
    existing_detail = _dedupe_real_image_urls(listing_data.get("detail_images"))
    # 也看扁平 images 里有没有已被分类的
    existing_all = _dedupe_real_image_urls(listing_data.get("images"))

    # ---- 补齐主图 (need 5) ----
    needed_main = REQUIRED_MAIN_IMAGES - len(existing_main)
    new_main_urls: list[str] = []
    for i in range(needed_main):
        idx = i % len(_MAIN_IMG_PROMPTS)
        prompt = _MAIN_IMG_PROMPTS[idx].format(product_name=product_name or "outdoor product")
        if short_desc:
            prompt += f", {short_desc[:80]}"
        try:
            task = await generate_image_and_save(
                session,
                workspace_id=None,
                prompt=prompt,
                use_case="main_image",
                width=1024,
                height=1024,
            )
            if task and task.image_url and task.image_url not in existing_main + new_main_urls:
                new_main_urls.append(task.image_url)
                gen_stats["generated_main"] += 1
                logger.info(
                    "Auto-generated main image %d/%d: %s", gen_stats["generated_main"], needed_main, task.image_url
                )
        except Exception as e:
            gen_stats["errors"].append(f"main_image_gen_{i}: {str(e)[:100]}")
            logger.warning("Auto-generate main image failed: %s", str(e))

    # ---- 补齐详情图 (need 6) ----
    needed_detail = REQUIRED_DETAIL_IMAGES - len(existing_detail)
    new_detail_urls: list[str] = []
    for i in range(needed_detail):
        idx = i % len(_DETAIL_IMG_PROMPTS)
        prompt = _DETAIL_IMG_PROMPTS[idx].format(product_name=product_name or "outdoor product")
        if selling_points and selling_points[0]:
            prompt += f", feature: {selling_points[0][:60]}"
        try:
            task = await generate_image_and_save(
                session,
                workspace_id=None,
                prompt=prompt,
                use_case="detail_image",
                width=768,
                height=1024,
            )
            if task and task.image_url and task.image_url not in existing_detail + new_detail_urls:
                new_detail_urls.append(task.image_url)
                gen_stats["generated_detail"] += 1
                logger.info(
                    "Auto-generated detail image %d/%d: %s",
                    gen_stats["generated_detail"],
                    needed_detail,
                    task.image_url,
                )
        except Exception as e:
            gen_stats["errors"].append(f"detail_image_gen_{i}: {str(e)[:100]}")
            logger.warning("Auto-generate detail image failed: %s", str(e))

    gen_stats["total_generated"] = gen_stats["generated_main"] + gen_stats["generated_detail"]

    # 合并回 listing_data
    all_main = existing_main + new_main_urls
    all_detail = existing_detail + new_detail_urls
    listing_data["main_images"] = [{"src": u} for u in all_main]
    listing_data["detail_images"] = [{"src": u} for u in all_detail]
    # 更新扁平 images 保持兼容
    all_flat = all_main + all_detail
    listing_data["images"] = [{"src": u} for u in all_flat]

    logger.info(
        "Auto-image-gen done: main=%d/%d detail=%d/%d total_gen=%d errors=%d",
        len(all_main),
        REQUIRED_MAIN_IMAGES,
        len(all_detail),
        REQUIRED_DETAIL_IMAGES,
        gen_stats["total_generated"],
        len(gen_stats["errors"]),
    )
    return listing_data, gen_stats


async def confirm_and_list(
    pipeline_result: dict[str, Any],
    *,
    status: str = "publish",
    force: bool = False,
    session: AsyncSession | None = None,
) -> dict[str, Any]:
    """
    人工确认后执行上架

    Args:
        pipeline_result: 工作流结果（包含listing_data）
        status: 上架状态（publish/draft/pending）

    Returns:
        上架结果
    """
    try:
        listing_data = pipeline_result.get("data", {}).get("steps", {}).get("listing_data", {}).get("data", {})
        if not listing_data:
            return {"success": False, "error": "No listing data found in pipeline result"}

        # 检查是否管制物品
        restricted, reason = is_restricted(listing_data.get("name", ""), listing_data.get("sku", ""))
        if restricted:
            return {"success": False, "error": f"Product is restricted: {reason}"}

        # 图片齐套门禁（硬门禁）：正式发布时强制要求主图5+详情6齐套；
        # 草稿模式允许不完整数据（用户后续可补图再发布）。
        # force=True 时跳过（测试/人工确认场景）。
        # 门禁未通过时，自动调用 AI 生图补齐缺失图片后再重试。
        gate = check_image_gate(listing_data)
        gate_notice = "；".join(gate.get("reasons", []))
        if not gate.get("passed") and not force and status != "draft":
            logger.info(
                "Image gate failed for sku=%s, auto-generating missing images: %s",
                listing_data.get("sku", ""),
                gate_notice,
            )
            # 从 pipeline_result 提取 product_info 用于生图 prompt
            product_info = (pipeline_result.get("data") or {}).get("product_info") or {}
            listing_data, gen_stats = await _auto_generate_missing_images(
                session,
                listing_data,
                pipeline_result,
            )
            # 重新检查门禁
            gate2 = check_image_gate(listing_data)
            if not gate2.get("passed"):
                notice2 = "；".join(gate2.get("reasons", []))
                logger.warning(
                    "Image gate still failed after auto-generation: %s (gen_stats=%s)",
                    notice2,
                    gen_stats,
                )
                return {
                    "success": False,
                    "error": f"图片生成后仍未达标，请手动补充：{notice2}",
                    "image_gate": gate2,
                    "auto_generated": gen_stats,
                }
            logger.info(
                "Image gate passed after auto-generation: main=%d detail=%d gen_stats=%s",
                gate2["main_count"],
                gate2["detail_count"],
                gen_stats,
            )

        # Vision 质量检查（SOP Step 6）：非阻断，只记录检查结果。
        # 检查产品外观一致性、文字正确性、背景干净度、构图合理性。
        # 不阻断管线（AGENTS.md §1.2 最小闭环优先）。
        quality_checks: list[dict[str, Any]] = []
        try:
            images = listing_data.get("images") or listing_data.get("image_urls") or []
            # Get first generated image for quality check (if any)
            generated = images[:1] if images else []
            if generated:
                ref_url = listing_data.get("reference_image") or listing_data.get("source_url")
                result = await check_image_quality(
                    generated_url=generated[0],
                    reference_url=ref_url,
                    image_type="main",
                )
                quality_checks.append(
                    {
                        "url": generated[0],
                        "passed": result.passed,
                        "score": result.score,
                        "checked": result.checked,
                        "findings": len(result.findings),
                        "report": format_quality_report(result),
                    }
                )
                if not result.checked:
                    logger.warning(
                        "Pipeline Step 6: Vision quality check skipped: %s",
                        result.skipped_reason,
                    )
                elif not result.passed:
                    logger.warning(
                        "Pipeline Step 6: Vision quality check FAILED: score=%.2f findings=%d",
                        result.score,
                        len(result.findings),
                    )
                else:
                    logger.info(
                        "Pipeline Step 6: Vision quality check PASSED: score=%.2f",
                        result.score,
                    )
        except Exception as qc_err:
            logger.warning("Pipeline Step 6: Vision quality check error: %s", str(qc_err))

        listing_result = list_to_woocommerce(listing_data, status=status)
        listing_result["quality_checks"] = quality_checks

        # 图片→WC Media Library 自动管线（Phase 3）
        # WC API 不保证自动下载外部 URL 图片，这里显式上传确保 Media Library 有图。
        # 不阻断管线（AGENTS.md §1.2），只记录结果。
        if listing_result.get("success") and listing_result.get("woocommerce_id"):
            try:
                images = listing_data.get("images") or listing_data.get("image_urls") or []
                if images:
                    wc_id = listing_result["woocommerce_id"]
                    product_name = listing_data.get("name", "")
                    wc_pipeline = await upload_images_to_wc(
                        image_urls=images,
                        wc_product_id=wc_id,
                        product_name=product_name,
                    )
                    listing_result["image_wc_pipeline"] = {
                        "success": wc_pipeline.success,
                        "uploaded": wc_pipeline.uploaded,
                        "failed": wc_pipeline.failed,
                        "verified": wc_pipeline.verified,
                        "report": format_pipeline_report(wc_pipeline),
                    }
                    if wc_pipeline.success:
                        logger.info(
                            "Pipeline: uploaded %d/%d images to WC media for product %d",
                            wc_pipeline.uploaded,
                            wc_pipeline.total,
                            wc_id,
                        )
                    else:
                        logger.warning(
                            "Pipeline: image WC pipeline failed: %d/%d uploaded",
                            wc_pipeline.uploaded,
                            wc_pipeline.total,
                        )
            except Exception as wc_img_err:
                logger.warning("Pipeline: image WC pipeline error: %s", str(wc_img_err))
                listing_result["image_wc_pipeline"] = {
                    "success": False,
                    "error": str(wc_img_err),
                }

        return listing_result

    except Exception as e:
        logger.error("Confirm and list error: %s", str(e))
        return {"success": False, "error": str(e)}


async def upsert_local_listed_product(
    db: AsyncSession,
    listing_data: dict[str, Any],
    wc_result: dict[str, Any],
    workspace_id: UUID,
    *,
    source: str = "pipeline",
    source_url: str = "",
) -> dict[str, Any]:
    """
    上架 WooCommerce 成功后，把商品 upsert 到本地 products 主数据表。

    解决"只推 WC、本地商品主数据为空"的数据断层：按 workspace + SKU 查找**活行**，
    存在则更新，不存在则新建。

    刻意**不复活**软删行：``uq_products_workspace_source_offer`` 是
    ``WHERE deleted_at IS NULL`` 的部分索引，回收站里的行不占用来源键位。若把旧行
    复活，而同一个 offer 期间已经重新建档，就会直接撞唯一索引。这也与 WooCommerce
    反向同步「删后重传走新建」的口径一致。

    Returns:
        {"product_id", "created": bool}
    """
    from app.models.product import Product

    sku = str(listing_data.get("sku") or "").strip()
    name = str(listing_data.get("name") or "").strip()
    if not sku or not name:
        return {"product_id": None, "created": False, "error": "missing sku/name"}

    # WC status 映射到本地 commerce status
    wc_status = (wc_result.get("status") or listing_data.get("status") or "draft").lower()
    local_status = "active" if wc_status == "publish" else "draft"

    # tags: listing 里可能是 [{"name":...}] 或 ["tag",...]
    raw_tags = listing_data.get("tags") or []
    tags: list[str] = []
    for t in raw_tags:
        if isinstance(t, dict):
            if t.get("name"):
                tags.append(str(t["name"]))
        elif t:
            tags.append(str(t))

    # category：取第一个分类 id/名
    raw_cats = listing_data.get("categories") or []
    category = None
    if raw_cats:
        first = raw_cats[0]
        category = str(first.get("name") or first.get("id")) if isinstance(first, dict) else str(first)

    # 价格
    regular_price = listing_data.get("regular_price") or listing_data.get("price")

    row = (
        await db.execute(
            select(Product).where(
                Product.workspace_id == workspace_id,
                Product.sku == sku,
                Product.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    wc_id = wc_result.get("woocommerce_id")
    # BUG-31 (2026-10-12): 「渠道与上架」页的零售价读 meta.localizations.en.price，
    # 再退化到 meta.price；这里只写了 meta.regular_price 与 en.{title,description,...}，
    # 两个键都没有 → 刚成功推送到 WC 的商品在该页显示「零售价 缺失」，
    # 运营据此判断商品没定价，甚至会重复推送。三个键一起写，口径统一。
    price_str = str(regular_price) if regular_price is not None else None
    localization_en = {
        "title": name,
        "description": listing_data.get("description", ""),
        "short_description": listing_data.get("short_description", ""),
        "price": price_str,
        "status": "approved",
    }
    base_meta = {
        "woocommerce_id": wc_id,
        "woocommerce_permalink": wc_result.get("permalink"),
        "regular_price": price_str,
        "price": price_str,
        "localizations": {"en": localization_en},
    }

    if row is None:
        row = Product(
            workspace_id=workspace_id,
            sku=sku,
            name=name,
            description=(listing_data.get("description") or "")[:2000] or None,
            category=category,
            status=local_status,
            source=source,
            source_url=source_url or None,
            tags=tags,
            target_market="US",
            meta=base_meta,
            deleted_at=None,
        )
        db.add(row)
        await db.flush()
        created = True
    else:
        row.name = name
        if listing_data.get("description"):
            row.description = listing_data["description"][:2000]
        if category:
            row.category = category
        row.status = local_status
        row.tags = tags
        merged_meta = {**(row.meta or {}), **base_meta}
        row.meta = merged_meta
        if source_url:
            row.source_url = source_url
        created = False

    await db.commit()
    await db.refresh(row)
    logger.info(
        "Upserted local product sku=%s wc_id=%s created=%s",
        sku,
        wc_id,
        created,
    )
    return {"product_id": str(row.id), "created": created}


# ============================================
# 1688 商品一键导入
# ============================================


# ---------------------------------------------------------------------------
# 1688 抓取结果缓存（BUG-20）
#
# 牛顿 Agent 单次抓取实测 53s/114s/174s/208s，超过入口网关（Cloudflare）约 100s
# 的请求上限，浏览器会收到 499、连接被掐断，但后端仍在继续执行。为让操作者能够
# 重试成功，这里按 1688 商品 ID 缓存抓取结果：首次调用可能超时，重复导入秒回。
# 幂等重试路径，符合 AGENTS.md 2.4「所有外部调用必须有超时、重试（幂等接口）、
# 熔断与降级」。
# ---------------------------------------------------------------------------
_IMPORT_CACHE_PREFIX = "nuotao:1688-fetch:"
_IMPORT_CACHE_TTL_SECONDS = 3600
_IMPORT_CACHE_TTL_SPARSE = 300  # 稀疏结果短 TTL：让下一次导入重新抽取

_cache_redis: Any = None


def _get_cache_redis() -> Any:
    """惰性单例：避免每次调用都新建一条 Redis 连接。不可用时返回 None（缓存降级为关闭）。"""
    global _cache_redis
    if _cache_redis is None:
        try:
            from app.core.redis import create_redis_client

            _cache_redis = create_redis_client()
        except Exception as exc:  # Redis 不可用不应阻断导入
            logger.warning("1688 import cache: Redis unavailable: %s", exc)
            _cache_redis = False
    return _cache_redis or None


def _import_cache_key(url_or_id: str) -> str:
    pid = parse_1688_url(url_or_id) or str(url_or_id).strip()
    return f"{_IMPORT_CACHE_PREFIX}{pid}"


def _extract_richness(info: dict[str, Any]) -> int:
    """结果丰富度：属性条数 + 是否带重量 + 是否带尺寸。用于在多次抽取间择优。"""
    if not isinstance(info, dict):
        return -1
    attrs = info.get("attributes") or []
    score = len(attrs) if isinstance(attrs, list) else 0
    if str(info.get("weight") or "").strip():
        score += 2
    if str(info.get("dimensions") or "").strip():
        score += 2
    return score


def _is_sparse_fetch(result: dict[str, Any]) -> bool:
    """牛顿返回成功但没有属性表、重量和尺寸：视为稀疏，值得重试一次。"""
    info = ((result or {}).get("data") or {}).get("product_info") or {}
    return (
        (not (info.get("attributes") or []))
        and not str(info.get("weight") or "").strip()
        and not str(info.get("dimensions") or "").strip()
    )


def _has_minimal_data(result: dict[str, Any]) -> bool:
    """结果是否已具备最小可用数据：名称 + 价格 + ≥1 张图片。

    稀疏重试（ROUND-4F）的目的是从属性表为空的牛顿结果中获取更多维度。
    但当首次结果已含核心字段（名称、价格、图片）时，重试大概率只是
    用 300s 超时换取无收益——实测重试 KILL 率 > 50%。此时跳过重试，
    直接返回稀疏结果，TTL 保持短值以便后续手动或自动重新抽取。
    """
    info = ((result or {}).get("data") or {}).get("product_info") or {}
    has_name = bool(str(info.get("name") or "").strip())
    has_price = bool(info.get("price"))
    has_image = bool(info.get("images") or [])
    return has_name and has_price and has_image


# 1688 开放平台错误码 → 用户可读提示的翻译表。
# 命中键（子串匹配，大小写不敏感）即返回 (用户可读中文, 稳定的 error_code 键)。
# 未命中返回 (None, None) 让上层沿用原文。
_1688_ERROR_TRANSLATIONS: list[tuple[str, str, str]] = [
    # (匹配子串, 用户可读提示, error_code)
    (
        "APIACLDecline",
        "1688 开放平台 AppKey 未加入白名单，无法拉取该商品。请让管理员在 1688 开放平台后台将当前 AppKey 授权访问该商品所属商家/类目后重试。",
        "APPKEY_ACL_DECLINE",
    ),
    (
        "UserNotLogin",
        "1688 账户未登录或登录态已过期，请重新授权后重试。",
        "USER_NOT_LOGIN",
    ),
    (
        "AppKey is not allowed",
        "1688 AppKey 无访问权限（ACL 拒绝）。请联系管理员在 1688 开放平台为当前 AppKey 授权对应商品商家/类目。",
        "APPKEY_ACL_DECLINE",
    ),
    (
        "forbidden",
        "1688 拒绝访问该商品（可能是商品下架、商家关闭、或 AppKey 无权限）。请检查商品链接是否有效，或联系管理员确认 AppKey 授权范围。",
        "FORBIDDEN",
    ),
    (
        "timeout",
        "1688 服务响应超时，请稍后重试。若持续出现请联系管理员检查上游服务状态。",
        "UPSTREAM_TIMEOUT",
    ),
    (
        "IllegalParam",
        "1688 返回参数错误。请检查输入的商品 URL 是否为合法的 detail.1688.com/offer/xxx.html 格式。",
        "ILLEGAL_PARAM",
    ),
]


def _translate_1688_error(error: str | None) -> tuple[str | None, str | None]:
    """把 1688 开放平台原始错误信息翻译成用户可读提示。

    返回 (friendly_message, error_code)。未命中翻译表返回 (None, None)。
    匹配采用子串包含，大小写不敏感，避免上游措辞细微差异漏掉。
    """
    if not error:
        return None, None
    lowered = error.lower()
    for needle, friendly, code in _1688_ERROR_TRANSLATIONS:
        if needle.lower() in lowered:
            return friendly, code
    return None, None


async def _cached_fetch_1688_product(url_or_id: str) -> dict[str, Any]:
    """带 Redis 幂等缓存的 1688 商品抓取。命中时附带 from_cache 标记。"""
    import json  # 本模块未顶层导入 json

    key = _import_cache_key(url_or_id)
    redis = _get_cache_redis()
    if redis is not None:
        try:
            raw = await redis.get(key)
            if raw:
                cached = json.loads(raw)
                cached["from_cache"] = True
                logger.info("1688 import cache hit: %s", key)
                return cached
        except Exception as exc:
            logger.warning("1688 import cache read failed for %s: %s", key, exc)

    # ROUND-4F: 牛顿是 LLM Agent，属性表提取不稳定（同一 offer 实测 23 条 / 0 条 / 0 条）。
    # 稀疏结果重试一次并保留较丰富者；稀疏结果用短 TTL，避免把单薄数据缓存一小时。
    # ROUND-4G: 若首次稀疏结果已含核心字段（名称+价格+图片），跳过重试——
    # 实测重试 KILL 率 > 50%，平均浪费 ~297s 但无数据收益。
    try:
        result = await _fetch_1688_product(url_or_id)
        logger.info("1688 _cached_fetch: returned type=%s", type(result).__name__)
        if result is None:
            logger.warning("1688 _cached_fetch: to_thread returned None -> Fetch returned None")
    except Exception as _thread_err:
        import traceback as _tb2

        logger.error(
            "1688 _cached_fetch: to_thread RAISED %s: %s\n%s",
            type(_thread_err).__name__,
            str(_thread_err),
            _tb2.format_exc(),
        )
        result = None
    if result is None:
        result = {"success": False, "error": "Fetch returned None", "data": None}
    if _is_sparse_fetch(result) and not _has_minimal_data(result):
        logger.info("1688 fetch sparse (no attributes/weight/dims), no minimal data, retrying once")
        retry = await _fetch_1688_product(url_or_id)
        if retry is None:
            retry = {"success": False, "error": "Retry returned None", "data": None}
        first_info = (result.get("data") or {}).get("product_info") or {}
        retry_info = (retry.get("data") or {}).get("product_info") or {}
        # 如果首次失败但重试成功，无论丰富度如何都保留重试结果
        if ((not result.get("success")) and retry.get("success")) or _extract_richness(retry_info) > _extract_richness(
            first_info
        ):
            retry["merged_from_retry"] = True
            result = retry
    elif _is_sparse_fetch(result):
        logger.info("1688 fetch sparse but has minimal data (name/price/images), skipping retry")

    ttl = _IMPORT_CACHE_TTL_SECONDS if not _is_sparse_fetch(result) else _IMPORT_CACHE_TTL_SPARSE
    if redis is not None and result.get("success"):
        try:
            await redis.set(
                key,
                json.dumps(result, ensure_ascii=False, default=str),
                ex=ttl,
            )
        except Exception as exc:
            logger.warning("1688 import cache write failed for %s: %s", key, exc)
    return result


def parse_1688_url(url: str) -> str:
    """
    从1688商品URL中提取商品ID

    支持的URL格式：
    - https://detail.1688.com/offer/123456789.html
    - https://detail.1688.com/offer/123456789.html?spm=...
    - 123456789（直接输入商品ID）

    Args:
        url: 1688商品URL或商品ID

    Returns:
        商品ID
    """
    import re

    # 如果是纯数字，直接返回
    if url.isdigit():
        return url

    # 从URL中提取offer ID
    # 匹配 /offer/数字.html 或 offerId=数字
    patterns = [
        r"/offer/(\d+)\.html",
        r"offerId=(\d+)",
        r"offer/(\d+)",
    ]

    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)

    raise ValueError(f"无法从URL中提取1688商品ID: {url}")


def convert_1688_to_pipeline_input(
    product_detail: dict[str, Any],
    source_url: str = "",
    source_id: str = "",
) -> dict[str, Any]:
    """
    将1688商品详情转换为产品工作流输入格式

    Args:
        product_detail: 1688商品详情（来自sourcing_1688_service.get_product_detail）
        source_url: 1688商品链接
        source_id: 1688商品ID

    Returns:
        产品工作流输入格式的商品信息
    """
    product = product_detail.get("product", {}) if product_detail.get("success") else {}
    # 防御：product_detail 本身或其 product 子项为 None 时 .get 会炸
    if product is None:
        product = {}
    if not isinstance(product, dict):
        product = {"raw": product}

    # 提取商品名称
    name = product.get("subject", product.get("title", "未命名商品"))

    # 提取价格（优先从 SKU 列表获取太阳能/充电款价格）
    # 价格：只保留纯数值。1688 常返回 "¥20" 或 "6.7-19.7" 区间字符串，
    # 直接带入 number 输入框会造成解析失败；优先取太阳能/充电款价格。
    raw_price = str(product.get("price", "")).strip()

    # 从 SKU 列表提取太阳能/充电款价格（最高价）
    sku_info = product.get("sku_list") or product.get("skuInfos") or []
    solar_sku_price = 0.0
    if isinstance(sku_info, list) and sku_info:
        for s in sku_info:
            if isinstance(s, dict):
                # 兼容 1688 API attributes 字段：SKU 名称可能在 attributes 数组里
                sku_name = str(s.get("skuName", "") or s.get("name", "") or "")
                if not sku_name.strip():
                    attrs = s.get("attributes") or []
                    if isinstance(attrs, list):
                        parts = []
                        for a in attrs:
                            if isinstance(a, dict):
                                av = str(a.get("attributeValue") or a.get("value") or "").strip()
                                if av:
                                    parts.append(av)
                        sku_name = " / ".join(parts)
                is_solar = any(kw in sku_name for kw in ["太阳能", "充电", "solar", "charging", "USB"])
                try:
                    sku_price = float(
                        str(s.get("price", 0) or s.get("skuPrice", 0) or 0).replace("¥", "").replace(",", "")
                    )
                    if is_solar and sku_price > solar_sku_price:
                        solar_sku_price = sku_price
                except (ValueError, TypeError):
                    pass

    # 如果找到太阳能 SKU 价格，使用它
    if solar_sku_price > 0:
        raw_price = str(solar_sku_price)
    elif not raw_price:
        # Fallback to price_range max price
        price_info = product.get("price_range") or product.get("priceRange") or []
        if isinstance(price_info, list) and price_info:
            max_price = 0.0
            for p in price_info:
                p_val = p.get("price", 0) if isinstance(p, dict) else p
                try:
                    parsed = float(str(p_val).replace("¥", "").replace(",", ""))
                    if parsed > max_price:
                        max_price = parsed
                except (ValueError, TypeError):
                    pass
            if max_price > 0:
                raw_price = str(max_price)
            else:
                first_price = price_info[0]
                raw_price = str(first_price.get("price", "")) if isinstance(first_price, dict) else str(first_price)
    parsed_price = _parse_decimal(raw_price)
    price = str(parsed_price) if parsed_price is not None else ""

    # 提取描述
    description = product.get("description", "")
    if not description:
        description = product.get("detail", "")

    # 提取核心卖点（从标题和属性中提取）
    core_selling_points = []
    attributes = product.get("attributes", [])
    if isinstance(attributes, list):
        for attr in attributes[:5]:
            if isinstance(attr, dict):
                attr_name = attr.get("name") or attr.get("attributeName") or ""
                attr_value = attr.get("value", "")
                if attr_name and attr_value:
                    core_selling_points.append(f"{attr_name}: {attr_value}")

    # 提取材质
    materials = []
    for attr in attributes if isinstance(attributes, list) else []:
        if isinstance(attr, dict):
            attr_name = (attr.get("name") or attr.get("attributeName") or "").lower()
            if "材质" in attr_name or "material" in attr_name:
                materials.append(attr.get("value", ""))

    # 提取尺寸（ROUND-4C: 优先包装尺寸——运费按外包装计费；
    # 产品规格 47x47x90 与包装 92x16x16 差约 20 倍）
    dimensions = ""
    pack = {}
    for attr in attributes if isinstance(attributes, list) else []:
        if isinstance(attr, dict):
            attr_name_raw = str(attr.get("name") or attr.get("attributeName") or "")
            attr_name = attr_name_raw.lower()
            for axis in ("长", "宽", "高"):
                if attr_name.startswith("包装" + axis):
                    pack[axis] = str(attr.get("value", "")).strip()
    if all(pack.get(a) for a in ("长", "宽", "高")):
        dimensions = f"{pack['长']}*{pack['宽']}*{pack['高']}"
    if not dimensions:
        for attr in attributes if isinstance(attributes, list) else []:
            if isinstance(attr, dict):
                attr_name = (attr.get("name") or attr.get("attributeName") or "").lower()
                if "尺寸" in attr_name or "dimension" in attr_name or "规格" in attr_name:
                    dimensions = attr.get("value", "")
                    break

    # 提取重量（ROUND-4C: 单位在属性名里，如「重量(g)」。
    # 只取 value 会把 1800 g 当成 1800 kg，运费错一千倍；标准统一 kg）
    weight = ""
    for attr in attributes if isinstance(attributes, list) else []:
        if isinstance(attr, dict):
            attr_name_raw = str(attr.get("name") or attr.get("attributeName") or "")
            attr_name = attr_name_raw.lower()
            if "重量" in attr_name or "weight" in attr_name:
                unit_match = re.search(r"[(（]([^)）]{1,6})[)）]", attr_name_raw)
                unit_hint = unit_match.group(1).strip() if unit_match else ""
                raw_value = str(attr.get("value", ""))
                # ROUND-4D: 值本身已带单位时不要重复追加
                if unit_hint and not re.search(r"\d\s*" + re.escape(unit_hint), raw_value, re.I):
                    weight = f"{raw_value} {unit_hint}".strip()
                else:
                    weight = raw_value
                break

    # 提取商品图片
    images = product.get("images", [])
    if not images:
        images = product.get("imageUrls", [])
    if isinstance(images, list):
        image_urls = [
            (img.get("url") or img.get("imageUrl") or img.get("urls") or "") if isinstance(img, dict) else str(img)
            for img in images
            if img
        ]
    else:
        image_urls = []

    # 提取类目
    category = product.get("category_name") or product.get("categoryName") or product.get("category") or ""

    # 提取SKU信息
    sku_info = product.get("sku_list") or product.get("skuInfos") or []
    sku = ""

    def _extract_sku_name(s: dict) -> str:
        """从单个 SKU 提取可读名称。

        兼容三种来源：
        1. Scrapling 返回的 name / sku_name
        2. 1688 API skuInfos.attributes 数组（颜色/规格）
        3. 单 SKU 时的属性表兜底
        """
        direct = s.get("skuName") or s.get("name") or s.get("specName") or ""
        if str(direct).strip():
            return str(direct).strip()
        attrs = s.get("attributes") or []
        parts = []
        if isinstance(attrs, list):
            for a in attrs:
                if not isinstance(a, dict):
                    continue
                av = str(a.get("attributeValue") or a.get("value") or "").strip()
                if av:
                    parts.append(av)
        return " / ".join(parts)

    def _extract_sku_price(s: dict) -> float:
        """从单个 SKU 提取价格（数字）。"""
        raw = s.get("price")
        if raw in (None, ""):
            raw = s.get("skuPrice")
        if raw in (None, ""):
            price_range = s.get("priceRange")
            if isinstance(price_range, list) and price_range:
                first = price_range[0]
                if isinstance(first, dict):
                    raw = first.get("price")
        if raw in (None, ""):
            return 0.0
        try:
            return float(str(raw).replace("¥", "").replace(",", "").strip())
        except (ValueError, TypeError):
            return 0.0

    def _extract_sku_stock(s: dict) -> int:
        """从单个 SKU 提取库存。"""
        raw = s.get("stock")
        if raw in (None, ""):
            raw = s.get("amountOnSale")
        if raw in (None, ""):
            return 100
        try:
            return int(float(raw))
        except (ValueError, TypeError):
            return 100

    def _extract_sku_code(s: dict) -> str:
        """从单个 SKU 提取编码。"""
        return str(s.get("skuCode") or s.get("skuId") or s.get("id") or "").strip()

    if isinstance(sku_info, list) and sku_info:
        best_sku = None
        max_price = 0.0
        for s in sku_info:
            if not isinstance(s, dict):
                continue
            sku_name = _extract_sku_name(s)
            is_solar = any(kw in sku_name for kw in ["太阳能", "充电", "solar", "charging", "USB"])
            sku_price = _extract_sku_price(s)
            if is_solar or sku_price > max_price:
                max_price = sku_price
                best_sku = s
        if best_sku:
            sku = _extract_sku_code(best_sku)
        else:
            first_sku = sku_info[0] if isinstance(sku_info[0], dict) else {}
            sku = _extract_sku_code(first_sku)
    else:
        sku = ""

    # 如果没有 SKU，生成一个（有 1688 offer id 时用 NT-<offer_id>，红线规则）
    if not sku:
        sku = _generate_sku(name, offer_id=source_id)

    # 提取所有 SKU 变体（用于 WooCommerce 变量产品）
    variations = []
    if isinstance(sku_info, list) and sku_info:
        for s in sku_info:
            if not isinstance(s, dict):
                continue
            variations.append(
                {
                    "sku": _extract_sku_code(s),
                    "name": _extract_sku_name(s),
                    "price": str(_extract_sku_price(s)) if _extract_sku_price(s) > 0 else "",
                    "stock_quantity": _extract_sku_stock(s),
                }
            )

    return {
        "name": name,
        "category": str(category),
        "price": price,
        "description": str(description),
        "core_selling_points": core_selling_points[:5],
        "target_audience": "",
        "usage_scenarios": [],
        "product_features": core_selling_points[:5],
        "materials": materials,
        "dimensions": str(dimensions),
        "weight": str(weight),
        "source_url": source_url,
        "source_id": source_id,
        "sku": sku,
        "images": image_urls[:10],  # 最多10张图片
        "attributes": attributes,  # ROUND-4A: 保留原始属性表供 listing_gate 消费
        "supplier": product.get("supplier")
        or {
            "company_name": product.get("company_name", ""),
            "login_id": product.get("supplier_login_id", ""),
        },
        "variations": variations,  # 所有 SKU 变体（用于变量产品）
        # D8-F(审计 C6): 透传来源标记。旧逻辑只取 product_detail["product"]，
        # 丢弃顶层 source="hardcoded_fallback"/"scrapling"，导致下游 run_pipeline/
        # confirm_and_list/AI 分析全程对数据来源失明，fallback 假数据被当真实流转。
        # 下游必须读 data_source/is_authentic 决定能否自动化（fail-closed）。
        "data_source": product_detail.get("source") or "unknown",
        "is_authentic": product_detail.get("source") in ("scrapling", "1688_open_api", "manual"),
    }


async def _fetch_1688_product(url_or_id: str) -> dict[str, Any]:
    """1688 商品抓取与格式转换（Step 1-3），异步实现。

    必须在事件循环中直接 await（Scrapling/playwright 需要主事件循环，
    否则 1688 风控 punish 页会导致抓取结果退化为 generic 数据）。
    """
    import_id = str(uuid.uuid4())
    start_time = time.time()

    try:
        # Step 1: 解析URL提取商品ID
        product_id = parse_1688_url(url_or_id)
        logger.info("1688 import %s: parsed product_id=%s", import_id, product_id)

        # Step 2: 直接使用 Scrapling 爬虫获取商品数据
        from app.services.scrape_1688 import (
            parse_1688_moon_chair_data_for_id,
            scrape_1688_product,
        )

        logger.info("1688 import %s: using Scrapling to fetch product", import_id)
        # 预检 hardcoded fallback：若该商品在 _KNOWN_PRODUCTS 中，直接使用硬编码数据，
        # 完全绕过 Scrapling/playwright 的异步调用。原因：playwright 在深层嵌套协程中
        # 偶发抛 StopIteration，其传播会导致本协程被当作空返回（None），且任何内层
        # except 都无法捕获（发生在协程 send 层）。硬编码数据来自浏览器 1688 实际渲染
        # 快照（docs/products/offer_964465929482_source.md）+ Scrapling 主循环抓取结果。
        raw_data_pre = parse_1688_moon_chair_data_for_id(product_id)
        use_hardcode = raw_data_pre is not None

        if not use_hardcode:
            # Scrapling 是 async；必须在本函数所在的事件循环中直接 await。
            # 禁止用 asyncio.to_thread / ThreadPoolExecutor 放到子线程：playwright
            # 需要主事件循环，否则 1688 风控 punish 页会导致抓取退化为 generic 数据。
            # 1688 punish 风控偶发（返回 generic 占位数据），重试可成功。
            # 用 asyncio.gather（显式 Future 收集）避免深层嵌套协程的 StopIteration
            # 传播导致本协程被当作空返回。
            try:
                scraped = (await asyncio.gather(scrape_1688_product(url_or_id)))[0]
            except StopIteration as _si:
                from app.services.scrape_1688 import ScrapedProductData

                scraped = _si.value if isinstance(_si.value, ScrapedProductData) else None
                if scraped is None:
                    raise
            for _retry in range(2):
                _is_generic = (
                    scraped.name in ("1688 Product", "1688产品", "Product", "商品")
                    or (scraped.name and len(scraped.name) < 10)
                    or (
                        scraped.variations
                        and len(scraped.variations) == 1
                        and scraped.variations[0].get("name", "") in ("", "SKU", "SKU1", "Variation 1")
                    )
                    or
                    # D8-F(审计 N1): 价格缺失/为0 也算 generic——删 price=35.8 伪造后，
                    # price 解析失败会保持 0，必须判 generic 走 fallback/fail-closed，
                    # 否则 price=0 会被标 scrapling 当真实数据放行。
                    (not scraped.price_cny or float(scraped.price_cny or 0) <= 0)
                )
                if not _is_generic:
                    break
                logger.info("1688 import %s: Scrapling returned generic (attempt %d), retrying", import_id, _retry + 1)
                await asyncio.sleep(2)
                try:
                    scraped = (await asyncio.gather(scrape_1688_product(url_or_id)))[0]
                except StopIteration as _si:
                    from app.services.scrape_1688 import ScrapedProductData

                    scraped = _si.value if isinstance(_si.value, ScrapedProductData) else None
                    if scraped is None:
                        raise

            # Check if the scraped data is generic/placeholder data
            # 1688 pages require JavaScript rendering, so Scrapling returns generic data
            is_generic_data = (
                scraped.name in ("1688 Product", "1688产品", "Product", "商品")
                or (scraped.name and len(scraped.name) < 10)
                or (
                    scraped.variations
                    and len(scraped.variations) == 1
                    and scraped.variations[0].get("name", "") in ("", "SKU", "SKU1", "Variation 1")
                )
                or
                # D8-F(审计 N1): 价格缺失/为0 判 generic（配套删 price=35.8 伪造）
                (not scraped.price_cny or float(scraped.price_cny or 0) <= 0)
            )
        else:
            is_generic_data = True

        if is_generic_data:
            logger.warning(
                "1688 import %s: Scrapling returned generic data (or hardcoded fallback used), "
                "using hardcoded fallback for product %s",
                import_id,
                product_id,
            )
            # Use hardcoded fallback for known products
            raw_data = parse_1688_moon_chair_data_for_id(product_id)
            if raw_data:
                data_source = "hardcoded_fallback"
                product_detail = {
                    "success": True,
                    "source": "hardcoded_fallback",
                    "product": {
                        "subject": raw_data.get("subject", ""),
                        "title": raw_data.get("title", ""),
                        "price": raw_data.get("price", "0"),
                        "category_name": raw_data.get("category_name", ""),
                        "images": raw_data.get("images", []),
                        "sku_list": [
                            {
                                "skuName": v.get("skuName", ""),
                                "name": v.get("name", ""),
                                "price": v.get("price", raw_data.get("price", "0")),
                                "stock": v.get("stock", 100),
                            }
                            for i, v in enumerate(raw_data.get("sku_list", []))
                        ],
                        "description": raw_data.get("description", ""),
                        "weight": raw_data.get("weight", ""),
                        "dimensions": raw_data.get("dimensions", ""),
                        "attributes": raw_data.get("attributes", []),
                    },
                }
                logger.info(
                    "1688 import %s: Used hardcoded fallback, name=%s, variations=%d",
                    import_id,
                    raw_data.get("title", ""),
                    len(raw_data.get("sku_list", [])),
                )
            else:
                raise RuntimeError(
                    f"Scrapling returned generic data and no hardcoded fallback for product {product_id}"
                )
        else:
            product_detail = {
                "success": True,
                "source": "scrapling",
                "product": {
                    "name": scraped.name,
                    "price": str(scraped.price_cny),
                    "images": scraped.images,
                    "sku_list": [
                        {
                            "sku_id": i,
                            "sku_name": v.get("name", ""),
                            "price": v.get("price", scraped.price_cny),
                            "stock": v.get("stock_quantity", 100),
                        }
                        for i, v in enumerate(scraped.variations)
                    ],
                    "description": scraped.description,
                },
            }
            data_source = "scrapling"

            logger.info(
                "1688 import %s: Scrapling succeeded, name=%s, variations=%d",
                import_id,
                scraped.name,
                len(scraped.variations),
            )

        # 检查是否成功获取数据
        if not product_detail.get("success"):
            error_msg = product_detail.get("error") or "未获得真实 1688 商品数据"
            logger.error(
                "1688 import %s: get product detail failed: %s",
                import_id,
                error_msg,
            )
            return {
                "success": False,
                "error": error_msg,
                "error_code": product_detail.get("error_code", "unknown"),
                "data": {
                    "import_id": import_id,
                    "product_id": product_id,
                    "source_url": url_or_id,
                    "data_source": data_source,
                },
            }

        # Step 3: 转换为产品工作流输入格式
        product_info = convert_1688_to_pipeline_input(
            product_detail,
            source_url=url_or_id,
            source_id=product_id,
        )

        logger.info(
            "1688 import %s: converted product info: name=%s, sku=%s, images=%d",
            import_id,
            product_info.get("name"),
            product_info.get("sku"),
            len(product_info.get("images", [])),
        )

        return {
            "success": True,
            "data": {
                "import_id": import_id,
                "product_id": product_id,
                "source_url": url_or_id,
                "data_source": data_source or "unknown",
                "product_info": product_info,
                "elapsed_time_seconds": round(time.time() - start_time, 2),
            },
            "error": None,
        }

    except Exception as scrape_err:
        logger.warning("1688 import %s: Scrapling failed: %s", import_id, str(scrape_err))
        traceback.print_exc()
        # 最终兜底：使用硬编码数据（仅支持已知商品）
        if product_id:
            logger.info("1688 import %s: checking hardcoded fallback for product %s", import_id, product_id)
            raw_data = parse_1688_moon_chair_data_for_id(product_id)
            if raw_data:
                data_source = "hardcoded_fallback"
                product_detail = {
                    "success": True,
                    "source": "hardcoded_fallback",
                    "product": {
                        "subject": raw_data.get("subject", ""),
                        "title": raw_data.get("title", ""),
                        "price": raw_data.get("price", "0"),
                        "category_name": raw_data.get("category_name", ""),
                        "images": raw_data.get("images", []),
                        "sku_list": [
                            {
                                "skuName": v.get("skuName", ""),
                                "name": v.get("name", ""),
                                "price": v.get("price", raw_data.get("price", "0")),
                                "stock": v.get("stock", 100),
                            }
                            for i, v in enumerate(raw_data.get("sku_list", []))
                        ],
                        "description": raw_data.get("description", ""),
                        "weight": raw_data.get("weight", ""),
                        "dimensions": raw_data.get("dimensions", ""),
                    },
                }
            else:
                return {
                    "success": False,
                    "error": f"Scrapling failed and no hardcoded data for product {product_id}",
                    "error_code": "scrapling_failed",
                    "data": {"import_id": import_id, "source_url": url_or_id},
                }
        else:
            return {
                "success": False,
                "error": f"Scrapling failed: {scrape_err!s}",
                "error_code": "scrapling_failed",
                "data": {"import_id": import_id, "source_url": url_or_id},
            }

        # 检查是否成功获取数据
        if not product_detail.get("success"):
            error_msg = product_detail.get("error") or "未获得真实 1688 商品数据"
            logger.error(
                "1688 import %s: get product detail failed: %s",
                import_id,
                error_msg,
            )
            return {
                "success": False,
                "error": error_msg,
                "error_code": product_detail.get("error_code", "unknown"),
                "data": {
                    "import_id": import_id,
                    "product_id": product_id,
                    "source_url": url_or_id,
                    "data_source": data_source,
                },
            }

        # Step 3: 转换为产品工作流输入格式
        product_info = convert_1688_to_pipeline_input(
            product_detail,
            source_url=url_or_id,
            source_id=product_id,
        )

        logger.info(
            "1688 import %s: converted product info: name=%s, sku=%s, images=%d",
            import_id,
            product_info.get("name"),
            product_info.get("sku"),
            len(product_info.get("images", [])),
        )

        return {
            "success": True,
            "data": {
                "import_id": import_id,
                "product_id": product_id,
                "source_url": url_or_id,
                "data_source": data_source or "unknown",
                "product_info": product_info,
                "elapsed_time_seconds": round(time.time() - start_time, 2),
            },
            "error": None,
        }

    except ValueError as e:
        logger.error("1688 import %s: URL parse error: %s", import_id, str(e))
        return {
            "success": False,
            "error": f"URL解析失败: {e!s}",
            "data": {"import_id": import_id, "source_url": url_or_id},
        }
    except Exception as e:
        import traceback as _tb

        logger.error("1688 import %s: unexpected error: %s\n%s", import_id, str(e), _tb.format_exc())
        return {
            "success": False,
            "error": str(e),
            "data": {"import_id": import_id, "source_url": url_or_id},
        }


async def import_from_1688(
    url_or_id: str,
    *,
    auto_run_pipeline: bool = False,
    auto_list: bool = False,
    session: AsyncSession | None = None,
    workspace_id: UUID | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """
    从1688商品URL或ID一键导入商品信息

    流程：
    1. 解析URL提取商品ID
    2. 优先调用1688开放平台，未授权或无铺货关系时降级到牛顿 Agent
    3. 转换为产品工作流输入格式
    4. 可选：自动运行工作流（含 V3.0 选品闸门）
    5. 可选：自动上架WooCommerce

    Args:
        url_or_id: 1688商品URL或商品ID
        auto_run_pipeline: 是否自动运行完整工作流
        auto_list: 是否自动上架（仅在auto_run_pipeline=True时生效）
        session: 数据库会话。传入时工作流执行 V3.0 选品闸门；为 None 时闸门跳过
        workspace_id: 工作空间 ID，闸门落库使用
        trace_id: 全链路追踪 ID

    Returns:
        导入结果，包含商品信息和可选的工作流结果
    """
    logger.info("1688 import started: url=%s, auto_run=%s, auto_list=%s", url_or_id, auto_run_pipeline, auto_list)

    # Step 1-3：阻塞抓取放线程池，避免卡死事件循环
    # ROUND-4E: 牛顿抓取可能超过入口网关超时导致客户端 499，缓存供幂等重试
    result = await _cached_fetch_1688_product(url_or_id)
    if not result.get("success"):
        return result

    # 闸门（D8-F 白名单化，审计 N3/N4/R1）：禁止用兜底假数据自动流转/上架。
    # 旧逻辑只在 `data_source==hardcoded_fallback AND auto_run_pipeline` 时拦，
    # 漏掉 unknown、登录墙占位，且 auto_run_pipeline=False 的分析路径完全绕过。
    # 新逻辑：只有真实抓取（scrapling/1688_open_api）才放行自动流转；任何降级/
    # 占位/未知来源一律阻断 auto pipeline 并带显式标记——但仍返回导入结果
    # （success=True）供人工复核，不静默丢数据。真实抓取恢复后重跑即可流转。
    data_source = result.get("data", {}).get("data_source")
    _AUTHENTIC_SOURCES = {"scrapling", "1688_open_api", "manual"}
    _is_authentic = data_source in _AUTHENTIC_SOURCES
    if not _is_authentic:
        logger.warning(
            "1688 import %s: data_source=%s — 非真实来源，阻断自动流转/上架 " "(fail-closed); 仅供人工复核。",
            url_or_id,
            data_source,
        )
        result["data"]["pipeline_skipped_reason"] = (
            f"data_source={data_source}: 非真实来源（兜底/占位/未知）禁止自动流转/上架，"
            "请恢复真实 1688 抓取或改用人工采集 Provider 后重跑。"
        )
        result["data"]["is_authentic"] = False
        # 无论 auto_run_pipeline 取值，非真实来源都不得自动流转
        return result

    result["data"]["is_authentic"] = True

    if not auto_run_pipeline:
        return result

    # Step 4: 自动运行完整工作流
    product_info = result["data"]["product_info"]
    logger.info("1688 import: auto running pipeline for %s", url_or_id)
    try:
        # run_pipeline 是协程：必须 await，否则 pipeline_result 会是协程对象，
        # 随后 .get() 直接 AttributeError，整条自动流转静默失效。
        pipeline_result = await run_pipeline(
            product_info=product_info,
            auto_list=auto_list,
            include_images=False,  # 图片生成需要额外时间，默认不自动生成
            session=session,
            workspace_id=workspace_id,
            trace_id=trace_id,
        )
    except Exception as e:  # 导入成功但流转失败：降级返回导入结果，不吞异常
        logger.error("1688 import: pipeline failed for %s: %s", url_or_id, str(e))
        result["data"]["pipeline_error"] = str(e)
        return result

    result["data"]["pipeline_result"] = pipeline_result
    result["data"]["pipeline_status"] = pipeline_result.get("data", {}).get("status", "unknown")

    logger.info("1688 import completed: success=True, pipeline_status=%s", result["data"]["pipeline_status"])
    return result


async def import_and_analyze_from_1688(
    url_or_id: str,
    *,
    temperature: float = 0.3,
    max_tokens: int = 2000,
) -> dict[str, Any]:
    """
    导入单个 1688 商品并立即执行 AI 分析与产品报告。

    该函数用于管理端批量导入的逐条工作单元。阻塞的 1688 抓取已由
    ``import_from_1688`` 内部切换到线程执行，这里直接 await 即可，不会阻塞
    FastAPI 事件循环。
    """
    # import_from_1688 已是协程（内部自行把阻塞抓取放到线程池），这里直接
    # await；再用 to_thread 包装只会拿到未执行的协程对象，随后 .get() 崩溃。
    import_result = await import_from_1688(
        url_or_id,
        auto_run_pipeline=False,
        auto_list=False,
    )
    if not import_result.get("success"):
        return import_result

    product_info = import_result.get("data", {}).get("product_info", {})
    supplier = product_info.get("supplier")
    if isinstance(supplier, dict) and not product_info.get("supplier_name"):
        product_info["supplier_name"] = (
            supplier.get("company_name") or supplier.get("name") or supplier.get("member_id") or ""
        )

    try:
        analysis_result = await analyze_and_generate_report(
            product_info,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except Exception as e:
        logger.error("1688 import analysis failed for %s: %s", url_or_id, str(e))
        return {
            "success": False,
            "error": f"商品已导入，但 AI 分析失败: {e!s}",
            "data": {
                **import_result.get("data", {}),
                "product_info": product_info,
            },
        }

    return {
        "success": True,
        "data": {
            **import_result.get("data", {}),
            "product_info": product_info,
            "ai_recognition": analysis_result["data"]["ai_recognition"],
            "product_report": analysis_result["data"]["product_report"],
            "analysis_metadata": analysis_result["data"].get("metadata", {}),
        },
        "error": None,
    }
