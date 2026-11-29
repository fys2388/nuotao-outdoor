"""V3.0 listing publish gate: pre-publish validation + WooCommerce payload builder.

This module is intentionally self-contained. It does NOT modify
``woocommerce_sync_service`` or ``products.py`` — the production checkout may
carry uncommitted routes that a full-file rsync would destroy.

Responsibilities
----------------
1. Repair the price field-name fracture (pipeline writes ``meta.sale_price``
   while consumers read ``meta.price`` / ``meta.regular_price``).
2. Enforce a real pre-publish gate (409 needs-review / 422 hard-block) instead
   of the current unconditional HTTP 200.
3. Respect the candidate lifecycle: only ``approved`` candidates may publish;
   rows with ``candidate_status IS NULL`` are downstream commerce products.
4. Intercept Chinese copy: a CJK title/description with no approved English
   localization is a hard block, never a forceable warning.
5. Build a WooCommerce payload from the *approved English copy* plus the full
   physical/inventory/attribute shape, so the storefront page is complete.
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# Reasons that can never be force-overridden (hard block -> 422).
# missing_price and unapproved_candidate were previously REVIEW_REQUIRED, which
# made "zero retail price" and "never reviewed" one-click overrideable - a hard
# business precondition that should not sit behind a force flag.
HARD_BLOCK: set[str] = {
    "missing_sku",
    "missing_price",
    "unapproved_candidate",
    "cjk_without_localization",
    # PRICE-002 (hard): a price below landed cost loses money on every unit.
    # Never forceable - this is exactly the defect that let product 2230 ship at
    # $5.83 against a $6.30 purchase cost.
    "negative_margin",
    # D8-F(审计 C5): 数据来源非真实（兜底/占位/未知）禁止上架。fallback 假数据
    # 一旦进入 WooCommerce，反向同步与利润分析都会把它当真实商品。不可 force——
    # 宁可少上架一个商品，也不能让虚假商品信息进入采购/销售决策（D8-F 核心原则）。
    "unauthentic_source",
}
# Reasons that require human review but are overridable (-> 409).
REVIEW_REQUIRED: set[str] = {
    "unapproved_copy",
    "thin_copy",
    # PRICE-002: covers cost but misses the configured net-margin floor
    # (``pricing_min_net_margin``, default 25%). Overridable because a
    # deliberate loss-leader or clearance decision is a legitimate business
    # call - but it must be made by a human, not silently by a pipeline.
    "below_margin_target",
}

_COPY_STATUSES_PASSING = {"approved"}
# Candidate lifecycle is candidate -> approved -> testing -> winner (see
# product_intelligence._CANDIDATE_TRANSITIONS). Only ``approved`` used to pass,
# so testing/winner - strictly further along the review - were refused with
# "请先完成候选评审至 approved", and winner (the terminal best outcome) could
# never be published at all.
_CANDIDATE_STATUSES_PASSING = {"approved", "testing", "winner"}

# WooCommerce rejects sale_price >= regular_price.
_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]")
# Front-page completeness floor for a purchasable product description.
_MIN_DESCRIPTION_CHARS = 600

# Chinese category labels commonly produced by 1688 sourcing would otherwise be
# created by WooCommerce as "Uncategorized" (or a Chinese-named term).
_CATEGORY_MAP: dict[str, str] = {
    "户外": "Outdoor",
    "户外用品": "Outdoor",
    "露营": "Camping",
    "露营装备": "Camping",
    "座椅": "Furniture",
    "椅子": "Furniture",
    "照明": "Lighting",
    "背包": "Bags",
    "炊具": "Cookware",
    "工具": "Tools",
    "服装": "Apparel",
    "鞋靴": "Footwear",
    "运动": "Sports",
    "家具": "Furniture",
    "收纳": "Storage",
    "睡眠": "Sleep",
    "厨房": "Kitchen",
}


def _num(value: Any) -> float | None:
    """Coerce a messy price value to a positive float, else None."""
    if value is None or value == "":
        return None
    try:
        cleaned = str(value).replace(",", "").replace("$", "").replace("¥", "").strip()
        parsed = float(cleaned)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def get_english_copy(meta: dict | None) -> dict:
    """Return ``meta.localizations.en`` as a dict (never raises)."""
    meta = meta or {}
    localizations = meta.get("localizations")
    if not isinstance(localizations, dict):
        return {}
    english = localizations.get("en")
    return english if isinstance(english, dict) else {}


def copy_is_approved(en_copy: dict) -> bool:
    return str(en_copy.get("status") or "").strip().lower() in _COPY_STATUSES_PASSING


def has_cjk(text: Any) -> bool:
    return bool(_CJK_RE.search(str(text or "")))


def resolve_prices(meta: dict | None) -> dict:
    """Resolve regular/sale price for WooCommerce.

    Repairs the fracture where the sourcing pipeline persists only
    ``meta.sale_price`` (plus ``meta.source_price`` as the 1688 cost). Without
    this the WooCommerce payload carried a sale price but no regular price,
    which WooCommerce rejects.
    """
    meta = meta or {}
    en_copy = get_english_copy(meta)

    regular: float | None = None
    for source in (
        en_copy.get("price"),
        en_copy.get("regular_price"),
        meta.get("regular_price"),
        meta.get("price"),
        meta.get("retail_price"),
        meta.get("sale_price"),
    ):
        regular = _num(source)
        if regular:
            break

    sale = _num(en_copy.get("sale_price") or meta.get("wc_sale_price"))
    if regular and sale and sale >= regular:
        sale = None

    return {"regular_price": regular, "sale_price": sale}


_COST_UNSET = object()


def evaluate_gate(
    product: Any,
    prices: dict,
    en_copy: dict,
    *,
    purchase_cost: Any = _COST_UNSET,
    purchase_currency: str = "USD",
    cost_row: Any = None,
) -> dict:
    """Evaluate the pre-publish gate.

    Returns ``{"status": "passed" | "needs_review" | "blocked", "reasons": [...]}``.

    ``purchase_cost`` distinguishes three states, and they must not blur together:

      * omitted   caller has not wired cost data - no cost check. Keeps the
                  signature backward compatible for callers that predate cost
                  capture.
      * None      caller loaded the authoritative row and there is none. That is
                  the actionable case and IS reported.
      * a value   zero or blank -> missing_cost; a positive number passes.

    ``cost_row`` is the optional ``ProductCost`` row. When it carries a valid
    ``total_landed_cost`` (P2-9 effective-cost semantics) the margin check uses
    the *measured* landed cost; otherwise it falls back to configured logistics
    defaults and marks the basis ``estimated``.

    The gate is pure and has no database access; the caller loads the row.
    """
    reasons: list[dict] = []

    sku = str(getattr(product, "sku", "") or "").strip()
    if not sku:
        reasons.append(
            {
                "code": "missing_sku",
                "message": "缺少 SKU，无法建立 WooCommerce 渠道映射",
            }
        )

    # D8-F(审计 C5): Product 行来源真实性硬门禁。products.data_source（0088 迁移）
    # 记录采集方式；非真实来源（兜底/占位/未知/空）禁止上架，与 dict 路径一致。
    _product_data_source = str(getattr(product, "data_source", "") or "").strip()
    _AUTHENTIC_SOURCES_ROW = {"scrapling", "1688_open_api", "manual"}
    if _product_data_source not in _AUTHENTIC_SOURCES_ROW:
        reasons.append(
            {
                "code": "unauthentic_source",
                "message": (
                    f"商品数据来源非真实或不可追溯（data_source={_product_data_source or '缺失'}），"
                    "兜底/占位/无来源数据禁止上架 WooCommerce"
                ),
            }
        )

    if not prices.get("regular_price"):
        reasons.append(
            {
                "code": "missing_price",
                "message": "缺少有效零售价（meta 中 regular_price/price/sale_price 均无正值）",
            }
        )

    # Purchase cost is a decision input rather than a publishing prerequisite - a
    # product can legitimately go live before landed cost is confirmed - so this
    # is needs_review, not a hard block. It is surfaced at the gate because selling
    # with no recorded cost breaks margin accounting, which is exactly the
    # "数据是资产" gap this gate exists to catch.
    # An explicit None (caller looked, there is no row) is treated the same as a
    # zero row: both mean "we do not know the cost", which is the actionable state.
    if purchase_cost is not _COST_UNSET and (purchase_cost is None or _num(purchase_cost) is None):
        reasons.append(
            {
                "code": "missing_cost",
                "message": "缺少采购成本（purchase_cost 为空或为 0），上架后毛利无法核算",
            }
        )

    # PRICE-002 (hard): the price must cover landed cost and meet the configured
    # net-margin floor. Only evaluated when both a positive price and a positive
    # purchase cost are known - the missing_price / missing_cost branches above
    # already handle the "we do not know" case, and judging a margin from absent
    # data would produce false blocks.
    if purchase_cost is not _COST_UNSET and _num(purchase_cost) and prices.get("regular_price"):
        from app.services.pricing_policy import evaluate_price

        verdict = evaluate_price(
            prices["regular_price"],
            purchase_cost,
            purchase_currency=purchase_currency,
            cost_row=cost_row,
        )
        if verdict["verdict"] == "negative":
            reasons.append(
                {
                    "code": "negative_margin",
                    "message": verdict["message"],
                }
            )
        elif verdict["verdict"] == "below_target":
            suggested = verdict.get("suggested_price")
            hint = f"，建议售价 ${suggested}" if suggested else ""
            reasons.append(
                {
                    "code": "below_margin_target",
                    "message": verdict["message"] + hint + f"（落地成本口径：{verdict.get('landed_basis')}）",
                }
            )

    # Candidate lifecycle (M5.13): NULL means the row is already a downstream
    # commerce product, so it is not gated by the candidate state machine.
    candidate_status = getattr(product, "candidate_status", None)
    if candidate_status and str(candidate_status).strip() not in _CANDIDATE_STATUSES_PASSING:
        reasons.append(
            {
                "code": "unapproved_candidate",
                "message": f"候选状态为 {candidate_status}，需先完成候选评审至 approved",
            }
        )

    title = str(en_copy.get("title") or getattr(product, "name", "") or "")
    description = str(en_copy.get("description") or getattr(product, "description", "") or "")
    if has_cjk(title) or has_cjk(description):
        if not copy_is_approved(en_copy):
            reasons.append(
                {
                    "code": "cjk_without_localization",
                    "message": "商品仍为中文文案且无已批准的英文本地化，禁止推送中文商品",
                }
            )
        else:
            reasons.append(
                {
                    "code": "cjk_in_approved_copy",
                    "message": "已批准英文文案中仍含中文字符，请人工确认",
                }
            )

    copy_status = str(en_copy.get("status") or "缺失")
    if not copy_is_approved(en_copy):
        reasons.append(
            {
                "code": "unapproved_copy",
                "message": f"英文文案未批准，当前状态：{copy_status}",
            }
        )
    elif len(description.strip()) < _MIN_DESCRIPTION_CHARS:
        reasons.append(
            {
                "code": "thin_copy",
                "message": f"英文描述仅 {len(description.strip())} 字符（建议 ≥{_MIN_DESCRIPTION_CHARS}），"
                "WC 前台内容完整度不足",
            }
        )

    if any(reason["code"] in HARD_BLOCK for reason in reasons):
        return {"status": "blocked", "reasons": reasons}
    if reasons:
        return {"status": "needs_review", "reasons": reasons}
    return {"status": "passed", "reasons": []}


def evaluate_gate_from_dict(listing_data: dict[str, Any]) -> dict[str, Any]:
    """Gate the raw dict handed to ``list_to_woocommerce``.

    ``evaluate_gate`` needs a ``Product`` row (``candidate_status``, approved
    English copy in ``meta.localizations.en``), but the two pipeline call sites
    and the legacy listing endpoint hand ``list_to_woocommerce`` a plain dict
    built from ``_generate_listing_data`` - and none of them run a gate at all.
    That left an ungated exit: the same product could be blocked on the
    storefront route while sailing straight into WooCommerce from the pipeline.

    This checks only what a dict can tell us, and makes each of them a hard
    block so the ungated path cannot be weaker than the gated one:

      missing_sku                  no channel mapping key
      missing_price                zero/absent retail price
      cjk_without_localization     Chinese copy into an overseas store

    If the dict happens to carry a ``candidate_status`` (some callers forward
    the Product attributes) it is checked with the same passing set as
    ``evaluate_gate``. Approval status of English copy is intentionally NOT
    asserted here: the pipeline localizes the copy itself, and a dict has no
    approval signal to read, so requiring it would block legitimate output.

    CJK handling intentionally differs from ``evaluate_gate`` (K2 design
    review, CLOSED/ACCEPTED): the ORM path distinguishes
    ``cjk_in_approved_copy`` (REVIEW) when the English copy is already
    approved, because it has the copy-approval signal. This dict path has no
    approval signal to read, so any CJK in name/description is uniformly
    ``cjk_without_localization`` (HARD_BLOCK). This is a fail-closed design
    choice, not a defect: the ungated pipeline path treats unreviewed CJK as
    a hard block rather than silently downgrading it to a review. Missing
    ``candidate_status`` is likewise NOT treated as approved - it simply does
    not trigger the candidate check, never fabricating an approval signal.
    """
    data = listing_data or {}
    reasons: list[dict[str, str]] = []

    # D8-F(审计 C5): 来源真实性硬门禁。convert_1688_to_pipeline_input 现已透传
    # data_source；任何非真实来源（hardcoded_fallback/unknown/空）都不得上架。
    # is_authentic=False 或 data_source 缺失/非白名单一律 fail-closed。真实来源
    # 白名单：scrapling / 1688_open_api / manual（与 import_from_1688 闸门一致）。
    data_source = str(data.get("data_source") or "").strip()
    is_authentic = data.get("is_authentic")
    _AUTHENTIC_SOURCES = {"scrapling", "1688_open_api", "manual"}
    # 收紧(D8-F C5)：来源缺失也拦——1688 链路经 convert 必有 data_source，缺失说明
    # 绕过了带来源追溯的正常路径。先探破坏面，若误杀 non-1688 合法调用则回退为
    # "仅明确非真实才拦"。
    if is_authentic is False or data_source not in _AUTHENTIC_SOURCES:
        reasons.append(
            {
                "code": "unauthentic_source",
                "message": (
                    f"商品数据来源非真实或不可追溯（data_source={data_source or '缺失'}），"
                    "兜底/占位/无来源数据禁止上架 WooCommerce；请恢复真实抓取或改用人工采集后重试"
                ),
            }
        )

    sku = str(data.get("sku") or "").strip()
    if not sku:
        reasons.append(
            {
                "code": "missing_sku",
                "message": "缺少 SKU，无法建立 WooCommerce 渠道映射",
            }
        )

    price = _num(data.get("regular_price", data.get("price", data.get("sale_price", ""))))
    if price is None:
        reasons.append(
            {
                "code": "missing_price",
                "message": "缺少有效零售价（regular_price/price/sale_price 均无正值）",
            }
        )

    # Only checked when the payload carries a cost field at all. Callers that do
    # not forward one have no cost signal, and asserting absence from silence
    # would turn every pipeline push into a needs_review.
    cost_value = None
    if any(k in data for k in ("purchase_cost", "cost_price")):
        cost_value = data.get("purchase_cost", data.get("cost_price"))
        if _num(cost_value) is None:
            reasons.append(
                {
                    "code": "missing_cost",
                    "message": "缺少采购成本（purchase_cost 为空或为 0），上架后毛利无法核算",
                }
            )

    # PRICE-002 on the ungated path too: the pipeline builds this dict and pushes
    # straight to WooCommerce, so without the same margin check it would remain a
    # bypass around the storefront gate. Same rule as evaluate_gate - judge only
    # when both a positive price and a positive cost are present.
    if price is not None and _num(cost_value):
        from app.services.pricing_policy import evaluate_price

        verdict = evaluate_price(
            price,
            cost_value,
            purchase_currency=str(data.get("purchase_cost_currency") or "USD"),
        )
        if verdict["verdict"] == "negative":
            reasons.append(
                {
                    "code": "negative_margin",
                    "message": verdict["message"],
                }
            )
        elif verdict["verdict"] == "below_target":
            suggested = verdict.get("suggested_price")
            hint = f"，建议售价 ${suggested}" if suggested else ""
            reasons.append(
                {
                    "code": "below_margin_target",
                    "message": verdict["message"] + hint + f"（落地成本口径：{verdict.get('landed_basis')}）",
                }
            )

    title = str(data.get("name") or data.get("title") or "").strip()
    description = str(data.get("description") or data.get("long_description") or "").strip()
    if has_cjk(title) or has_cjk(description):
        reasons.append(
            {
                "code": "cjk_without_localization",
                "message": "商品文案仍含中文字符，海外店铺禁止推送中文商品",
            }
        )

    candidate_status = data.get("candidate_status")
    if candidate_status and str(candidate_status).strip() not in _CANDIDATE_STATUSES_PASSING:
        reasons.append(
            {
                "code": "unapproved_candidate",
                "message": f"候选状态为 {candidate_status}，需先完成候选评审",
            }
        )

    if any(reason["code"] in HARD_BLOCK for reason in reasons):
        return {"status": "blocked", "reasons": reasons}
    if reasons:
        return {"status": "needs_review", "reasons": reasons}
    return {"status": "passed", "reasons": []}


def _map_category(category: str | None) -> str | None:
    raw = str(category or "").strip()
    if not raw:
        return None
    if not _CJK_RE.search(raw):
        return raw
    for chinese, english in _CATEGORY_MAP.items():
        if chinese in raw or raw in chinese:
            return english
    return None


# When the sourcing pipeline did not persist a category, WooCommerce would file
# the product under "Uncategorized" - a 10-point completeness loss. These rules are
# matched against the already-approved English title, so the assignment is derived
# from reviewed copy rather than from the raw Chinese product name.
# Each entry is a list of regex fragments matched with word boundaries against the
# approved English title. "light" carries a negative lookahead: both the token
# "lightweight" and the prose "light weight" describe product weight, not lighting.
_TITLE_CATEGORY_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("lamp", r"light(?!weight|\s+weight)", "lantern", "torch", "headlamp"), "Lighting"),
    (("tent", r"sleeping\s+bag", "pillow", "mattress", "hammock", "cot"), "Sleep"),
    (("cook", "pot", "pan", "stove", "kettle", "bottle", "cup"), "Cookware"),
    (("backpack", "raincoat", "bag"), "Bags"),
    (("knife", "multitool", "axe", "tool"), "Tools"),
    (("jacket", "shirt", "pants", "sock", "hat"), "Apparel"),
    (("shoe", "boot", "sandal"), "Footwear"),
)
# Storefront default for this outdoor DTC store when no rule applies.
_DEFAULT_CATEGORY = "Camping"


def category_for_product(product: Any, title: str) -> str | None:
    """Resolve a WooCommerce category name for ``product``.

    Prefers the source category, then an approved-title match, then the store
    default. Never returns ``None`` for a product with a title, because a product
    without a category lands in "Uncategorized".
    """
    mapped = _map_category(getattr(product, "category", None))
    if mapped:
        return mapped
    haystack = str(title or "").lower()
    if not haystack:
        return None
    # Word boundaries are mandatory: "Lightweight" contains "light" but is not a
    # lighting product, and a naive substring test sends every moon chair to the
    # Lighting category.
    for keywords, category in _TITLE_CATEGORY_RULES:
        pattern = r"\b(" + "|".join(keywords) + r")\b"
        if re.search(pattern, haystack):
            return category
    return _DEFAULT_CATEGORY


# WooCommerce attribute limits kept small on purpose: attributes are a
# completeness signal, not a data dump.
_MAX_ATTRIBUTES = 8
_MAX_ATTRIBUTE_OPTIONS = 10
_MAX_IMAGES = 10

#: A fetchable listing image must be an absolute HTTP(S) URL: WooCommerce
#: downloads it at sync time, so a local path, a ``data:`` URI or a mock
#: placeholder can never be published.
_LISTING_IMAGE_SCHEMES = ("http://", "https://")

#: Substrings that identify a non-real asset. ``mock`` catches the P0-3
#: placeholder backend; ``placeholder``/``example.com`` catch test fixtures.
_LISTING_IMAGE_REJECT_MARKERS = (
    "mock",
    "placeholder",
    "example.com",
)


def is_real_listing_image(url: str) -> bool:
    """True only for an absolute HTTP(S) URL that is not a mock/placeholder."""
    text = str(url or "").strip()
    if not text.startswith(_LISTING_IMAGE_SCHEMES):
        return False
    lowered = text.lower()
    return not any(marker in lowered for marker in _LISTING_IMAGE_REJECT_MARKERS)


def collect_listing_images(meta: dict[str, Any] | None) -> list[dict[str, str]]:
    """Collect the publishable image set from every location the pipeline writes.

    P0-6: ``attach_approved_image`` writes approved creative assets to
    ``meta["media"]["images"]``, while the WC payload reader only looked at
    ``meta["main_images"]`` / ``meta["images"]`` — so an approved, genuinely
    generated image never reached WooCommerce. The approved media block is now
    the highest-priority source, and the legacy flat keys remain as fallback.
    Entries are deduplicated in order and filtered through
    :func:`is_real_listing_image`.
    """
    if not isinstance(meta, dict):
        return []
    media = meta.get("media")
    media = media if isinstance(media, dict) else {}

    sources: list[Any] = [
        media.get("images"),
        meta.get("main_images"),
        meta.get("images"),
    ]

    urls: list[str] = []
    seen: set[str] = set()
    for source in sources:
        normalised = normalise_listing_images(source)
        for entry in normalised:
            url = entry.get("src", "")
            if not is_real_listing_image(url) or url in seen:
                continue
            seen.add(url)
            urls.append(url)
    return [{"src": url} for url in urls]


def normalise_listing_images(raw: Any) -> list[dict[str, str]]:
    """Normalise pipeline image shapes into WooCommerce ``[{"src": url}]``.

    Accepts strings, ``{"src": ...}``, ``{"url": ...}`` and ``{"image_url": ...}``.
    Returns an empty list rather than guessing: an unparsable image entry is
    dropped instead of being replaced with a placeholder. Non-HTTP(S) entries
    (``data:`` URIs, local paths) are dropped here as well — the listing gate
    must never publish a payload it cannot deliver.
    """
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    images: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = str(item.get("src") or item.get("url") or item.get("image_url") or "").strip()
        else:
            continue
        if text and is_real_listing_image(text):
            images.append({"src": text})
    return images


def normalise_listing_tags(raw: Any) -> list[str]:
    """Normalise pipeline tags (``[{"name": ...}]`` or ``["..."]``) to strings."""
    if not isinstance(raw, list):
        return []
    tags: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            text = str(item.get("name") or item.get("slug") or "").strip()
        else:
            text = str(item or "").strip()
        if text and text not in tags:
            tags.append(text)
    return tags


def parse_dimensions(raw: Any) -> dict[str, float] | None:
    """Turn a 1688 dimension string such as ``60*40*115`` into WC mm values.

    Returns ``None`` when the input has fewer than three numeric parts. Numbers
    are never invented: a dimension that cannot be parsed is omitted rather than
    guessed, because a wrong dimension ships a wrong freight estimate.
    """
    if isinstance(raw, dict):
        parsed: dict[str, float] = {}
        for key in ("length", "width", "height"):
            value = _num(raw.get(key))
            if value:
                parsed[key] = value
        return parsed or None
    if raw is None:
        return None
    parts = re.split(r"[*/x×,，\s]+", str(raw).strip())
    numbers: list[float] = []
    for part in parts:
        cleaned = re.sub(r"[^0-9.]", "", part)
        if not cleaned:
            continue
        try:
            numbers.append(float(cleaned))
        except ValueError:
            continue
    if len(numbers) >= 3:
        return {"length": numbers[0], "width": numbers[1], "height": numbers[2]}
    return None


def collect_attributes(product_info: dict[str, Any]) -> dict[str, list[str]]:
    """Collect real attribute pairs from pipeline ``product_info``.

    Reads the raw 1688 ``attributes`` list and the fields the pipeline already
    derived from it (materials / dimensions / weight). Returns ``{}`` when the
    source had none - never synthesised.
    """
    collected: dict[str, list[str]] = {}

    def _add(label: Any, value: Any) -> None:
        text = str(label or "").strip()
        if not text:
            return
        bucket = collected.setdefault(text, [])
        if value not in bucket:
            bucket.append(value)

    raw_attributes = product_info.get("attributes")
    has_raw = isinstance(raw_attributes, list) and bool(raw_attributes)
    if has_raw:
        for attr in raw_attributes:
            if not isinstance(attr, dict):
                continue
            key = str(attr.get("name") or attr.get("attributeName") or "").strip()
            value = str(attr.get("value") or "").strip()
            if key and value:
                _add(key, value)

    # Fall back to the fields the pipeline derived from those same attributes.
    # Only used when the raw list is absent, so a real attribute is never
    # shadowed by its own derived restatement.
    if not has_raw:
        materials = product_info.get("materials")
        if isinstance(materials, list):
            for item in materials:
                _add("Material", str(item).strip())
        elif isinstance(materials, str) and materials.strip():
            _add("Material", materials.strip())

        dimensions = product_info.get("dimensions")
        if isinstance(dimensions, str) and dimensions.strip():
            _add("Dimensions", dimensions.strip())
        weight = product_info.get("weight")
        if isinstance(weight, str) and weight.strip():
            _add("Weight", weight.strip())

    return {k: v for k, v in collected.items() if v}


def build_wc_payload(product: Any, prices: dict, en_copy: dict) -> dict:
    """Build a WooCommerce product payload from the approved English copy.

    Covers the fields the WooCommerce storefront page needs to be complete:
    identity, price, description, short description, category, brand, images,
    shipping (weight + dimensions), inventory, tags and attributes.
    """
    meta = getattr(product, "meta", None)
    meta = meta if isinstance(meta, dict) else {}

    title = str(en_copy.get("title") or getattr(product, "name", "") or "").strip()
    description = str(en_copy.get("description") or getattr(product, "description", "") or "").strip()
    bullets = en_copy.get("bullet_points") or en_copy.get("bullets") or []
    keywords = en_copy.get("seo_keywords") or []
    if not isinstance(bullets, list):
        bullets = []
    if not isinstance(keywords, list):
        keywords = []

    regular = prices.get("regular_price")
    short = str(en_copy.get("short_description") or "").strip()
    if not short:
        short = "<br>".join(f"• {str(b).strip()}" for b in bullets if str(b).strip())[:200]
    if not short:
        short = description[:200]

    payload: dict[str, Any] = {
        "name": title,
        "sku": str(getattr(product, "sku", "") or ""),
        "type": "simple",
        "status": "publish" if getattr(product, "status", None) == "active" else "draft",
        "regular_price": str(round(regular, 2)) if regular else "0",
        "description": description,
        "short_description": short,
    }

    if prices.get("sale_price"):
        payload["sale_price"] = str(round(prices["sale_price"], 2))

    wc_category = category_for_product(product, title)
    if wc_category:
        payload["categories"] = [{"name": wc_category}]

    brand = str(getattr(product, "brand", "") or "").strip()
    if brand and not _CJK_RE.search(brand):
        payload["brand"] = brand

    # P0-6: the pipeline writes approved creative assets to
    # ``meta["media"]["images"]`` while the old reader only looked at
    # ``meta["main_images"]`` / ``meta["images"]``, so approved images never
    # reached WooCommerce. ``collect_listing_images`` reads every location,
    # keeps the first occurrence in order, and drops anything that is not a
    # real fetchable HTTP(S) URL (data URIs, mock SVGs, local paths).
    images = collect_listing_images(meta)
    if images:
        payload["images"] = images[:_MAX_IMAGES]

    weight_kg = getattr(product, "weight_kg", None)
    if weight_kg is not None:
        try:
            weight = float(str(weight_kg))
            if weight > 0:
                payload["weight"] = f"{weight:.3f}"
        except (TypeError, ValueError):
            pass

    dimensions = getattr(product, "dimensions", None)
    if isinstance(dimensions, dict):
        wc_dimensions: dict[str, str] = {}
        for key in ("length", "width", "height"):
            value = _num(dimensions.get(key))
            if value:
                wc_dimensions[key] = f"{value:g}"
        if wc_dimensions:
            payload["dimensions"] = wc_dimensions

    # Inventory: keep the storefront purchasable for freshly published products.
    manage_stock = meta.get("manage_stock", True)
    payload["manage_stock"] = bool(manage_stock)
    payload["stock_quantity"] = int(_num(meta.get("stock_quantity")) or 100)
    stock_status = str(meta.get("stock_status") or "instock").strip().lower()
    payload["stock_status"] = (
        stock_status
        if stock_status
        in {
            "instock",
            "outofstock",
            "onbackorder",
            "pending",
        }
        else "instock"
    )

    raw_attributes = getattr(product, "attributes", None)
    if isinstance(raw_attributes, dict):
        attributes: list[dict[str, Any]] = []
        for key, value in raw_attributes.items():
            name = str(key).strip()
            if not name:
                continue
            if isinstance(value, list):
                options = [str(v).strip() for v in value if str(v).strip()]
            else:
                options = [str(value).strip()] if str(value or "").strip() else []
            # Single-value attributes are valid WooCommerce global attributes.
            # The previous ``len(value) > 1`` test dropped every non-variant
            # attribute, costing the 5 attribute completeness points on all
            # products even when the source data existed.
            if 1 <= len(options) <= _MAX_ATTRIBUTE_OPTIONS:
                attributes.append(
                    {
                        "name": name,
                        "options": options,
                        "visible": True,
                        "variation": False,
                    }
                )
        if attributes:
            payload["attributes"] = attributes[:_MAX_ATTRIBUTES]

    tags = [str(k).strip() for k in keywords if str(k).strip()]
    if not tags:
        tags = normalise_listing_tags(getattr(product, "tags", None))
    if tags:
        payload["tags"] = [{"name": t} for t in tags[:12]]

    return payload
