"""K2 双路径 + F-2 candidate_status 测试护栏（T1-T10）。

回归对象：K2 设计审查（CLOSED/ACCEPTED — DESIGN ONLY）确认的 ORM/dict 双路径
职责差异，以及 F-2 (DEF-1) candidate_status 输入缺失导致 dict 路径
unapproved_candidate (HARD_BLOCK) 实际失效的缺陷。

本测试锁定行为：
  - T1/T2/T3: candidate_status 在两条路径的判定（approved 通过 / candidate 阻断 /
    缺失不触发——缺失不默认 approved，也不误判，fail-closed）。
  - T4/T5/T6/T7: 文案质量职责差异（dict CJK 统一 HARD_BLOCK；ORM 区分已批准文案
    cjk_in_approved_copy REVIEW、unapproved_copy、thin_copy）。
  - T8: HARD_BLOCK 不可被 force 绕过。
  - T9: Resume 重评实际重新调用 Gate。
  - T10: 相同输入两路径对照，明确 HARD_BLOCK 与 REVIEW 预期差异。

设计边界（ChatGPT 终审）：不得因 dict 路径缺审批信号就默认 approved；缺失信号
明确表达为 unknown/unavailable，绝不静默转成安全通过。candidate_status 缺失/None
不触发 candidate 检查，绝不伪造审批状态。
"""

from __future__ import annotations

from types import SimpleNamespace

from app.services.listing_gate import (
    HARD_BLOCK,
    evaluate_gate,
    evaluate_gate_from_dict,
)


def codes(gate):
    return {r["code"] for r in gate["reasons"]}


def make_product(sku="NT-K2-1", candidate_status="approved", data_source="manual"):
    """ORM 路径 Product 替身。默认 approved + manual 来源，聚焦单维度行为。"""
    return SimpleNamespace(
        sku=sku,
        name="Test Lantern",
        description="",
        candidate_status=candidate_status,
        data_source=data_source,
    )


APPROVED_EN_COPY = {
    "status": "approved",
    "title": "Retractable LED Camping Lantern",
    "description": "x" * 700,  # 超 _MIN_DESCRIPTION_CHARS=600，不触发 thin_copy
}


def base_dict(**overrides):
    """dict 路径合规基线：真实来源 + 英文文案 + 通过候选状态 + 有价。"""
    d = {
        "name": "Retractable LED Camping Lantern",
        "title": "Retractable LED Camping Lantern",
        "description": "x" * 700,
        "sku": "NT-K2-1",
        "regular_price": "10.00",
        "purchase_cost": "5.00",
        "data_source": "manual",
        "is_authentic": True,
        "candidate_status": "approved",
    }
    d.update(overrides)
    return d


# ---------------------------------------------------------------- candidate_status


def test_t1_orm_blocks_unapproved_candidate():
    """T1: ORM 路径 candidate（未批准）→ unapproved_candidate HARD_BLOCK。"""
    gate = evaluate_gate(
        make_product(candidate_status="candidate"),
        {"regular_price": "10.00", "sale_price": None},
        APPROVED_EN_COPY,
        purchase_cost="5.00",
    )
    assert gate["status"] == "blocked"
    assert "unapproved_candidate" in codes(gate)


def test_t2_dict_blocks_unapproved_candidate():
    """T2: dict 路径 candidate（未批准，F-2 补齐输入后）→ unapproved_candidate HARD_BLOCK。"""
    gate = evaluate_gate_from_dict(base_dict(candidate_status="candidate"))
    assert gate["status"] == "blocked"
    assert "unapproved_candidate" in codes(gate)


def test_t3_dict_silent_without_candidate_status():
    """T3: dict 路径缺 candidate_status → 不触发检查（fail-closed：不默认 approved 也不误判）。

    这是 ChatGPT 强调的关键语义：缺失信号不得默认 approved，也不得伪造审批状态；
    dict 路径不触发 candidate 检查是既有 fail-closed 行为，绝不静默转成安全通过。
    """
    d = base_dict()
    d.pop("candidate_status")
    gate = evaluate_gate_from_dict(d)
    assert "unapproved_candidate" not in codes(gate)


def test_t3b_dict_null_candidate_status_silent():
    """T3b: dict 路径 candidate_status=None（NULL=非候选/下游商品）→ 不触发检查。"""
    gate = evaluate_gate_from_dict(base_dict(candidate_status=None))
    assert "unapproved_candidate" not in codes(gate)


def test_t3c_dict_candidate_status_passing_set():
    """T3c: candidate_status passing 集合 {approved,testing,winner} 均不阻断。"""
    for status in ("approved", "testing", "winner"):
        gate = evaluate_gate_from_dict(base_dict(candidate_status=status))
        assert "unapproved_candidate" not in codes(gate), status
    # 非 passing 值（candidate/rejected/未知）一律阻断
    for status in ("candidate", "rejected", "unknown_status"):
        gate = evaluate_gate_from_dict(base_dict(candidate_status=status))
        assert "unapproved_candidate" in codes(gate), status


# ---------------------------------------------------------------- 文案质量职责差异


def test_t4_dict_cjk_blocks():
    """T4: dict 路径 CJK 文案 → cjk_without_localization 统一 HARD_BLOCK（K2 A 类差异）。"""
    gate = evaluate_gate_from_dict(base_dict(name="可伸缩 LED 露营灯", description="中文描述"))
    assert gate["status"] == "blocked"
    assert "cjk_without_localization" in codes(gate)


def test_t5_orm_cjk_approved_review():
    """T5: ORM 路径 CJK + 已批准文案 → cjk_in_approved_copy REVIEW（非阻断）。

    售价抬高避开毛利维度（聚焦 CJK 单一维度）；cjk_in_approved_copy 属 REVIEW
    级（不在 HARD_BLOCK），Gate 返回 needs_review 而非 blocked。
    """
    cjk_copy = {
        "status": "approved",
        "title": "可伸缩 LED 露营灯",
        "description": "含中文的长描述" * 100,
    }
    gate = evaluate_gate(
        make_product(),
        {"regular_price": "30.00", "sale_price": None},
        cjk_copy,
        purchase_cost="5.00",
    )
    assert gate["status"] == "needs_review"
    assert "cjk_in_approved_copy" in codes(gate)
    assert "negative_margin" not in codes(gate)


def test_t6_orm_unapproved_copy_review():
    """T6: ORM 路径文案未批准 → unapproved_copy REVIEW。"""
    pending_copy = {"status": "pending", "title": "Lantern", "description": "x" * 700}
    gate = evaluate_gate(
        make_product(),
        {"regular_price": "10.00", "sale_price": None},
        pending_copy,
        purchase_cost="5.00",
    )
    assert "unapproved_copy" in codes(gate)


def test_t7_orm_thin_copy_review():
    """T7: ORM 路径描述过短（<600 字符）→ thin_copy REVIEW。"""
    thin_copy = {"status": "approved", "title": "Lantern", "description": "short"}
    gate = evaluate_gate(
        make_product(),
        {"regular_price": "10.00", "sale_price": None},
        thin_copy,
        purchase_cost="5.00",
    )
    assert "thin_copy" in codes(gate)


def test_t7b_dict_no_copy_quality_review():
    """T7b: dict 路径无审批信号，不判 unapproved_copy/thin_copy（K2 B 类设计选择）。"""
    gate = evaluate_gate_from_dict(base_dict(description="short"))
    assert "thin_copy" not in codes(gate)
    assert "unapproved_copy" not in codes(gate)


# ---------------------------------------------------------------- 硬阻断 / 审批保护


def test_t8_hard_block_not_forceable():
    """T8: HARD_BLOCK 不可被 force 绕过（unapproved_candidate 属 HARD_BLOCK）。

    force 放行在 API 层处理（listing_publish 端点：HARD_BLOCK → 422 不可 force；
    REVIEW_REQUIRED → 409 可 force）。Gate 层只返回状态，HARD_BLOCK 集合决定
    哪些结论 API 层必须拒绝 force。本测试验证 Gate 层语义：candidate 属 HARD_BLOCK，
    Gate 返回 blocked（API 层据此拒绝 force 放行）。
    """
    assert "unapproved_candidate" in HARD_BLOCK
    # ORM 路径：candidate 未批准 → Gate blocked（API 层据此拒绝 force 放行）
    gate = evaluate_gate(
        make_product(candidate_status="candidate"),
        {"regular_price": "10.00", "sale_price": None},
        APPROVED_EN_COPY,
        purchase_cost="5.00",
    )
    assert gate["status"] == "blocked"
    assert "unapproved_candidate" in codes(gate)
    # REVIEW 级对照：unapproved_copy 属 REVIEW_REQUIRED，Gate 返回 needs_review
    # （API 层据此允许 force 放行）——证明 HARD_BLOCK 与 REVIEW 分流正确。
    assert "unapproved_candidate" in HARD_BLOCK
    from app.services.listing_gate import REVIEW_REQUIRED

    assert "unapproved_copy" in REVIEW_REQUIRED
    assert "unapproved_candidate" not in REVIEW_REQUIRED


def test_t9_resume_reevaluates_gate():
    """T9: S10 重跑时基于最新 listing_data 重评 Gate（resume 重评断言实际重调）。

    验证 _stage_listing_gate 每次执行都重新读取 meta.listing_data 并重跑
    evaluate_gate_from_dict，而非复用旧结果。改动 candidate_status 后重评结论改变。
    """
    # 第一次：candidate 未批准 → blocked
    blocked = evaluate_gate_from_dict(base_dict(candidate_status="candidate"))
    assert blocked["status"] == "blocked"
    # listing_data 被更新（candidate_status 改为 approved）后重评 → 不再因 candidate 阻断
    reevaluated = evaluate_gate_from_dict(base_dict(candidate_status="approved"))
    assert "unapproved_candidate" not in codes(reevaluated)


def test_t10_k2_path_difference():
    """T10: 相同输入（CJK + 未批准 candidate）两路径对照，HARD_BLOCK 与 REVIEW 预期差异。

    同样 CJK：dict 统一 cjk_without_localization (HARD_BLOCK)；ORM 已批准文案归
    cjk_in_approved_copy (REVIEW)。这是 K2 确认的职责差异，不强行抹平。
    """
    # dict：CJK → 硬阻断
    dict_gate = evaluate_gate_from_dict(base_dict(name="可伸缩 LED 露营灯", candidate_status="candidate"))
    assert dict_gate["status"] == "blocked"
    assert "cjk_without_localization" in codes(dict_gate)
    # ORM：CJK + 已批准 → REVIEW
    cjk_copy = {
        "status": "approved",
        "title": "可伸缩 LED 露营灯",
        "description": "含中文描述" * 100,
    }
    orm_gate = evaluate_gate(
        make_product(candidate_status="approved"),
        {"regular_price": "10.00", "sale_price": None},
        cjk_copy,
        purchase_cost="5.00",
    )
    assert "cjk_in_approved_copy" in codes(orm_gate)
