# Agent LLM 激活设计（营销 / 供应链 / 客户经理）

> 版本：v1.0
> 日期：2026-12-26
> 状态：已实现，待生产验证
> 关联：AGENTS.md §1.2 决策铁律、§3.1 AI Agent 架构原则

---

## 1. 问题陈述

生产环境实测（PR #110–#116）暴露一个结构性缺口：

```
ai_agent_runs = 0                      # 长期为 0，无任何 AI 调用记录
scheduler journal:
  产品分析师每日分析完成: 耗时0.0s, 创建建议0条
  营销经理每日分析完成: 耗时0.0s, 创建建议0条
  供应链经理每日分析完成: 耗时0.0s, 创建建议0条
```

排查结论：`app/tasks/daily_agents.py` 里的三个每日任务是**纯规则引擎**：

```python
if low_stock:          创建补货建议
if low_conversion:     创建优化建议
```

它们既不调用 LLM，也不写 `ai_agent_runs`。

而 `app/agents/` 下**已经存在对应的 LLM 版本**，只是从未被调度器调用：

| Agent | LLM 入口 | 提示词 |
|---|---|---|
| 营销经理 | `marketing_manager.analyze_marketing` | `AGENT_MARKETING_MANAGER` |
| 供应链经理 | `supply_chain_manager.analyze_supply_chain` | `AGENT_SUPPLY_CHAIN_MANAGER` |
| 客户经理 | `customer_manager.analyze_customer` | `AGENT_CUSTOMER_MANAGER` |

三者签名完全一致：

```python
async def analyze_*(session, *, workspace_id, context, trace_id=None, persist=True)
```

内部统一走 `run_generic_agent`：Prompt（注册表）→ LLM Gateway → 结构化输出 → `ai_agent_runs` 落库。

## 2. 设计目标

1. **让调度器真正触发 LLM**，而不是继续只跑规则。
2. **保留规则分支作为兜底**：LLM 不可用时业务不中断（AGENTS.md §3.3 降级链）。
3. **全链路可审计**：每次 LLM 运行写 `ai_agent_runs`（AGENTS.md §3.1.2）。
4. **不改变人审边界**：LLM 只产出建议，高风险动作仍进审批队列（AGENTS.md §3.1.1）。
5. **上下文最小化**：只传已有的统计摘要，不传整表数据或 PII（AGENTS.md §3.1.5）。

## 3. 方案

### 3.1 新增桥接模块 `app/tasks/agent_llm_bridge.py`

```python
AGENT_LLM_DISPATCH = {
    "supply_chain_manager": "app.agents.supply_chain_manager:analyze_supply_chain",
    "marketing_manager":    "app.agents.marketing_manager:analyze_marketing",
    "customer_manager":     "app.agents.customer_manager:analyze_customer",
}

async def run_agent_llm_analysis(
    session, *, agent_id, workspace_id, context, trace_id=None
) -> dict[str, Any]:
```

要点：

- **延迟导入**（`importlib`）避免 `app.tasks` 与 `app.agents` 之间的循环依赖。
- **失败不抛异常**：返回 `{"ok": False, "error": "..."}`，因为规则分支已经产出建议，LLM 只是增强。
- 未知 `agent_id` 直接返回错误，不静默吞掉。

### 3.2 接入三个每日任务

在 `daily_agents.py` 每个任务的「规则分支完成 + commit」之后、「耗时统计」之前插入：

```python
    await session.commit()

    # LLM 增强：规则分支给出兜底建议后，再让 Agent 用模型产出结构化分析
    # 并写 ai_agent_runs 审计。失败不阻断主流程（规则分支已产出建议）。
    llm_result = await run_agent_llm_analysis(
        session,
        agent_id="marketing_manager",
        workspace_id=DEFAULT_WORKSPACE_ID,
        context=marketing_stats,
    )
    await session.commit()

    duration = (datetime.now(UTC) - started_at).total_seconds()
```

返回值新增 `"llm": llm_result` 字段，便于调度日志与前端观测。

| 任务 | agent_id | context 来源 |
|---|---|---|
| `run_marketing_manager_daily` | `marketing_manager` | `marketing_stats` |
| `run_supply_chain_daily` | `supply_chain_manager` | `supply_stats` |
| `run_customer_manager_daily` | `customer_manager` | `customer_stats` |

### 3.3 执行顺序（为什么放在规则之后）

```
读取统计 → 规则判定 → 创建兜底建议 → commit
    ↓
LLM 分析（Prompt → Gateway → 结构化输出 → ai_agent_runs）→ commit
    ↓
返回 {agent, duration_seconds, suggestions_created, llm, ...}
```

- 规则先跑：即使 LLM 全线不可用，业务仍产出建议（降级链最后一环）。
- LLM 后跑：耗时统计自然包含 LLM 时间，便于观察真实开销。

## 4. 边界与风险

| 风险 | 处理 |
|---|---|
| LLM 超时 / 配额耗尽 | 桥接捕获异常，返回 `ok=False`，主流程继续 |
| 提示词行未 seed | `run_generic_agent` 抛 `PromptNotFoundError`，被桥接捕获，需补 seed |
| 成本失控 | 三个任务各每日一次，调用量可控；后续按 AGENTS.md §3.3 加月度预算护栏 |
| 输出不合规 | 提示词内置 report-truthfulness 规则；结构化输出经 Pydantic 校验 |
| 高危动作 | LLM 只产出建议，执行仍需审批（`ai_suggestions` 状态机） |

## 5. 验证计划

1. **静态**：`ast.parse` 两个文件通过；三处调用与三处 `"llm": llm_result` 计数一致。
2. **提示词存在性**：诊断脚本查询 `prompt_registry`，确认三个 `AGENT_*` 行存在。
3. **实调用**：诊断脚本直接调用 `run_agent_llm_analysis` 一次，观察
   `ok=True` 且 `ai_agent_runs` 计数 +1。
4. **调度触发**：部署后观察 scheduler journal 中三个任务的耗时从 `0.0s` 变为数秒级。

## 6. 后续演进

- 为三个 Agent 补评测集（AGENTS.md §3.4 要求 ≥20 用例）。
- 接入成本护栏：按 Agent 设月度预算，超限降级到低配模型。
- 营销 Agent 的「活动数据」当前为空，需先打通广告平台数据源，否则 LLM 只能产出定性建议。
- B2B 侧（代理商 / 报价 / 账期）尚无数据底座，待业务闭环后接入。

---

## 7. 生产验证结果（2026-12-26）

### 7.1 提示词全部就绪

```
prompts_found = {
  'AGENT_MARKETING_MANAGER':    ('v1', 'active'),
  'AGENT_SUPPLY_CHAIN_MANAGER': ('v1', 'active'),
  'AGENT_CUSTOMER_MANAGER':     ('v1', 'active'),
}
```

（此前担心客户经理提示词名不匹配 —— `update_agent_prompts.py` 用的是旧名
`AGENT_CUSTOMER_SERVICE_MANAGER`，而 `customer_manager.py` 用 `AGENT_CUSTOMER_MANAGER`。
实测确认库中 `AGENT_CUSTOMER_MANAGER` 已存在，无需补 seed。）

### 7.2 LLM 真实产出

`ai_agent_runs` 新增记录（此前长期为 0）：

```
id=11 agent=supply_chain_manager status=completed
  out_keys = [summary, action_items, risk_assessment, confidence_score, cost_optimization]

id=12 agent=marketing_manager    status=completed
  out_keys = [summary, action_items, data_sources, reconciliation, confidence_score]
```

### 7.3 调度器自动触发

```
08:20:56  间隔任务触发: daily_marketing_manager (每30分钟)
08:21:21  === 营销经理每日分析完成: 耗时25.3s, 创建建议0条 ===
```

耗时从恒定的 `0.0s` 变为 `25.3s` —— LLM 调用确实发生。

---

## 8. 补齐客户经理调度注册

### 8.1 发现

`app/services/agent_scheduler.py` 只注册了 9 个任务，**没有 `daily_customer_manager`**：

```
daily_product_analyst      (30min)
daily_marketing_manager    (30min)
daily_supply_chain_manager (30min)
execute_pending_suggestions(15min)
feedback_learning          (60min)
business_alerts            (360min)
woocommerce_product_sync   (60min)
approval_queue_alert       (30min)
selection_ai_batch         (180min)
```

而 `run_customer_manager_daily` 早已存在于 `daily_agents.py`（且本次已接入 LLM）。
结果是五个 AI 角色里**客户经理从未被自动触发** —— 只能在 API 手动调用时运行。

### 8.2 修复

```python
@register_scheduled_task(
    "daily_customer_manager",
    interval_minutes=30,
    description="客户经理分析：满意度、流失风险、回复草稿、投诉趋势（每30分钟）",
)
async def daily_customer_manager(session: AsyncSession) -> dict[str, Any]:
    from app.tasks.daily_agents import run_customer_manager_daily
    return await run_customer_manager_daily(session)
```

并在 `COLLABORATION_RULES` 补一条：

```python
"daily_customer_manager": {
    "target": "feedback_learning",
    "condition": "客户经理产出满意度/流失风险/投诉趋势分析后，触发反馈学习汇总",
    "delay_seconds": 10,
},
```

### 8.3 B2B 侧现状

B2B 的数据模型完整（26 张表），AI 函数也已存在：

| 函数 | 用途 |
|---|---|
| `b2b_agents.analyze_sales_pipeline` | 销售漏斗分析 |
| `b2b_agents.recommend_quote` | 报价推荐 |
| `b2b_agents.analyze_collections` | 应收分析 |

但 B2B 表当前基本为空（无代理商、无 RFQ、无报价、无发票），
因此 AI 无从分析。**B2B 智能化的前置条件是业务数据进入系统**，
而非代码缺口。
