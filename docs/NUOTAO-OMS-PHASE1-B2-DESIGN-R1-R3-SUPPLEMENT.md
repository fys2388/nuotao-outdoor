# NUOTAO OMS Phase 1-B2 — 设计修订补充（R1/R2/R3）

> 状态：**设计修订，待实施**
> 基线设计：`62c33bd72c8ba73a90722e190d06ed42102f27c5`
> 原设计文档：`docs/NUOTAO-OMS-PHASE1-B2-DESIGN.md`
> 裁定：**DESIGN APPROVED WITH CONDITIONS — 修订三项后直接实施**
> 日期：2026-12-15

---

## 零、修订范围

本文档只补充 R1 / R2 / R3 三项，不推翻原设计的已批准部分。

### 已批准、无需重设计

| 项 | 决定 |
|---|---|
| 每笔独立 `AsyncSession` | 独立事务、独立提交 |
| 执行方式 | **顺序执行**，最多 100 笔（不做无上限 `gather`） |
| 状态转换路径 | 直接复用 `order_status_service.transition()` |
| 权限 | 入口 `PERM_OMS_BATCH_STATUS` + 每笔原有检查 |
| workspace | 由 `Principal` 提供 |
| 每笔审计 | history / operation log / outbox 原子一致 |
| 部分失败 | 不回滚其他已提交订单 |
| HTTP | 200 / 207 / 422 |
| 迁移 | **无** |

---

## 一、R1：batch_id 与重试审计一致性

### 1.1 问题

原设计"每次请求生成新 `batch_id`"会导致：重试时已成功的订单（通过幂等键重放）保留**第一次**的审计标识，而新成功的订单拿到**新**标识。若响应只返回新标识，调用方会误以为重放项也属于新批次。

### 1.2 修订：区分两个标识

| 标识 | 来源 | 语义 | 稳定性 |
|---|---|---|---|
| **`batch_key`** | 客户端 HTTP `Idempotency-Key` | 稳定的**客户端批次标识** | 客户端重试时必须相同 |
| **`batch_id`** | 服务端 | **批次审计标识** | **存在稳定 `batch_key` 时，相同 `batch_key` 重试保持相同 `batch_id`** |
| **`item key`** | `items[].idempotency_key` 或派生 | 每笔订单幂等保护 | 每笔独立 |

### 1.3 `batch_id` 的确定性派生

不新增数据库字段，用确定性哈希：

```python
def derive_batch_id(workspace_id: UUID, batch_key: str) -> str:
    """Same (workspace, batch_key) always yields the same audit batch id."""
    blob = f"{workspace_id}:{batch_key}".encode()
    return f"b_{hashlib.sha256(blob).hexdigest()[:24]}"
```

- 有 `batch_key` → `batch_id = derive_batch_id(...)`（重试稳定）
- **无 `batch_key`** → `batch_id = f"b_{uuid4().hex[:24]}"`（一次性），并在响应标记 `retry_safe=false`

### 1.4 审计归属

| 场景 | `history.audit_metadata.batch_id` |
|---|---|
| 首次执行成功 | 当前 `batch_id` |
| 重试时幂等重放 | **保留原始记录的值**（`transition()` 重放分支不重写审计行） |
| 重试时新执行成功 | 当前 `batch_id`（与首次相同，因为 `batch_id` 由 `batch_key` 派生） |

**关键**：因为 `batch_id` 由 `batch_key` 确定性派生，重试时新旧记录天然共享同一 `batch_id`，不存在"重放项被错误归属到新批次"的问题。

### 1.5 两个独立问题的区分（R1 修订）

> **`batch_id` 是否稳定，与订单级重试是否安全，是两个不同的问题。**

| 问题 | 判定依据 |
|---|---|
| **`batch_id` 跨请求是否稳定** | 是否有 `batch_key` |
| **订单级重试是否安全** | 是否有任何幂等键（`batch_key` 或 `items[].idempotency_key`） |

因此：

| 客户端提供 | `batch_id` 稳定性 | `retry_safe`（**订单级语义**） |
|---|---|---|
| `batch_key` + per-item key | **稳定**（确定性派生） | `true` |
| 仅 `batch_key` | **稳定** | `true`（派生每笔键） |
| **仅 per-item key** | **不稳定**（一次性 UUID） | **`true`**（订单级幂等仍成立） |
| 两者都不提供 | 不稳定 | **`false`** |

**关键**：`retry_safe` **只表示订单级幂等重试保障**，不表示：
- 批次响应缓存可用
- 批次整体原子性
- `batch_id` 跨请求稳定

### 1.6 `batch_key` 校验

| 校验 | 规则 |
|---|---|
| 非空 | 空字符串或仅空白 → 422 `INVALID_BATCH_KEY` |
| 长度 | 1 ≤ len ≤ 128 |
| 字符集 | 仅 `[A-Za-z0-9_:.-]`，避免注入与不可见字符 |

### 1.7 响应

```json
{
  "batch_key": "client-key-or-null",
  "batch_id": "b_3f9a...",
  "batch_id_stable": true,
  "retry_safe": true,
  "total": 3, "succeeded": 2, "failed": 1, "skipped": 0,
  "results": [...]
}
```

`batch_id_stable` 与 `retry_safe` 分开表达，避免混淆。

---

## 二、R2：明确批次幂等能力边界

### 2.1 澄清：本阶段**不实现**批次响应缓存

| 能力 | 本阶段 | 说明 |
|---|---|---|
| **每笔订单幂等** | ✅ 实现 | 由 `transition()` 的 `uq_osh_idempotency` 唯一索引保证 |
| 同订单同 key 不同 payload 拒绝 | ✅ 实现 | 由现有 `payload_hash` 比较触发 `IDEMPOTENCY_KEY_REUSED` |
| **批次响应缓存**（同 `batch_key` 直接返回首次响应） | ❌ **不实现** | 不新增表、不加迁移 |
| 相同 `batch_key` + **不同订单集合** 的批次级去重 | ❌ **不实现** | 每笔各自执行 |

### 2.2 `batch_key` 的准确定义

> `batch_key` 是**稳定的幂等键派生种子**，不是完整批次响应缓存键。

具体作用：

1. 派生 `batch_id`（R1）
2. 作为 `items[].idempotency_key` 缺省值的前缀种子
3. 在响应中回显，便于调用方关联

**不声称**它能防止"同 `batch_key` 携带不同订单集合"被重复执行。

### 2.3 幂等键派生规则

| 客户端提供 | 派生方式 | `retry_safe`（订单级） | `batch_id` 稳定 |
|---|---|---|---|
| `batch_key` + `items[].idempotency_key` | 直接使用每笔键 | `true` | `true` |
| 仅 `batch_key` | `item_key = f"{batch_key}:{order_id}"` | `true` | `true` |
| 仅 `items[].idempotency_key` | 直接使用每笔键 | `true` | **`false`** |
| **两者都不提供** | `item_key = None`（不参与幂等） | **`false`** + `NO_IDEMPOTENCY_KEY` | `false` |

> `retry_safe` 恒表示**订单级幂等重试保障**，与 `batch_id` 稳定性无关。

### 2.4 响应中的能力声明

```json
{
  "idempotency": {
    "per_item": true,
    "batch_response_cache": false,
    "retry_safe": true,
    "batch_id_stable": true,
    "note": "Per-order idempotency only; batch-level response caching is not implemented in this phase. retry_safe means order-level retry safety, not batch-wide atomicity."
  }
}
```

---

## 三、R3：异常分类与事务结果不确定性

### 3.1 异常分类

| 类别 | 异常 | 处理 | 逐笔 `outcome` |
|---|---|---|---|
| **A. 业务失败** | `OrderStatusError` 及其子类 | 该笔 `rollback()`，记为业务失败 | `failed` + `error_code` + `http_status` |
| **B. 已知基础设施异常** | `OperationalError`（连接断开/超时）、`DBAPIError`（非完整性） | 该笔 `rollback()`；**记录 ERROR 日志**；该笔标记为可重试失败 | `failed` + `error_code="INFRASTRUCTURE_ERROR"` + `retryable=true` |
| **C. 提交阶段不确定** | `commit()` 抛出异常 | **不能假定已回滚**；**废弃该 session**；该笔标记为**结果不确定** | `uncertain` + `error_code="COMMIT_OUTCOME_UNKNOWN"` + `retryable=true` |
| **D. 未预期异常** | 其他 `Exception` | 完整异常日志 + `trace_id`；**不得静默吞掉**；**整批中止** | `uncertain` + `error_code="UNEXPECTED_ERROR"` |

### 3.1a `IntegrityError` 的单独分类（R3-A）

`IntegrityError` **不能整体归为普通业务失败**。

| 子类 | 判定 | 处理 |
|---|---|---|
| **已识别的业务约束** | 约束名在已知白名单内（如 `uq_osh_idempotency`）且业务语义明确 | 映射为对应业务错误（如 `IDEMPOTENCY_KEY_REUSED`），该笔 `failed`，**继续** |
| **未知完整性冲突** | 约束名不在白名单，或无法确定业务语义 | **不得伪装成普通 `failed`**；记录 ERROR 日志 + `trace_id`；标记 `uncertain` + `error_code="UNKNOWN_INTEGRITY_ERROR"`；**中止整批** |

> 不能因为数据库约束名称不同，就错误地把基础设施或程序缺陷解释成订单状态冲突。

**已知约束白名单**（本阶段）：

```python
KNOWN_BUSINESS_INTEGRITY_CONSTRAINTS: frozenset[str] = frozenset({
    "uq_osh_idempotency",   # 由 transition() 内部转换为 IDEMPOTENCY_KEY_REUSED
    "fk_osh_order_workspace",  # 由 transition() 内部转换为 OrderNotFoundError
})
```

实际上 `transition()` 内部已经处理了这两类；批量层只需**识别剩余未知 `IntegrityError`** 并中止。

### 3.1b `commit` 异常后的 session 隔离（R3-B）

`commit()` 抛异常后：

| 禁止 | 原因 |
|---|---|
| 假设事务已回滚 | 提交结果不确定 |
| 在同一 session 上继续处理下一笔 | 连接状态不可信 |
| 复用该 session | 可能携带半提交状态 |

**要求**：

1. 立即标记 `uncertain` + `COMMIT_OUTCOME_UNKNOWN`
2. **丢弃（不关闭复用）该 session** —— 由 `async with` 退出时销毁
3. **中止整批**
4. 后续重试使用**完全相同的订单级 `idempotency_key`**（**不依赖 `batch_id`**）
5. 已提交订单通过现有幂等记录识别为 `replayed`；未提交订单重新执行

### 3.1c 异常分类优先级（R3-C）

按以下优先级处理：

1. 已知业务异常（`OrderStatusError`）
2. 已明确识别的业务完整性约束异常（白名单内）
3. 提交结果不确定异常
4. 已知基础设施异常（`OperationalError`、非完整性 `DBAPIError`）
5. 未预期异常

**若无法确定异常归属 → 采用中止策略，不允许降级为普通业务失败。**

**日志要求**：保留足够诊断信息，但**不得**写入数据库连接凭据、认证令牌或敏感请求数据。

### 3.2 关键区分：业务失败 vs 系统故障

> **数据库连接中断 ≠ 订单状态冲突；程序 bug ≠ 单笔订单失败。**

因此：

- 类别 A（业务失败）→ 继续处理下一笔
- 类别 B（基础设施）→ 记录后**中止整批**（避免雪崩）
- 类别 C（提交不确定）→ **中止整批**，明确告知调用方结果不确定
- 类别 D（未预期）→ **中止整批**，ERROR 日志 + `trace_id`，HTTP 500

### 3.3 提交不确定性处理

```python
try:
    await session.commit()
except Exception as exc:
    # 提交阶段异常：事务可能已提交、可能已回滚，无法从客户端视角确定
    logger.error(
        "batch commit outcome unknown: batch_id=%s order_id=%s trace=%s",
        batch_id, item.order_id, trace_id, exc_info=True,
    )
    results.append(
        BatchItemOutcome(
            order_id=item.order_id,
            outcome="uncertain",
            error_code="COMMIT_OUTCOME_UNKNOWN",
            retryable=True,
            detail="commit raised; the transaction may or may not have been applied",
        )
    )
    aborted = True
    break
```

**恢复方式**：调用方用**相同幂等键**重试；若事务已提交，重放返回 `replayed=true`；若未提交，重新执行。

### 3.4 未预期异常不静默

```python
except Exception as exc:
    logger.error(
        "unexpected batch failure: batch_id=%s order_id=%s trace=%s",
        batch_id, item.order_id, trace_id, exc_info=True,
    )
    results.append(
        BatchItemOutcome(
            order_id=item.order_id,
            outcome="uncertain",
            error_code="UNEXPECTED_ERROR",
            retryable=True,
            detail=f"{type(exc).__name__}",
        )
    )
    aborted = True
    break
```

**绝不**把 `Exception` 转成普通 `failed` 后继续。

### 3.5 HTTP 状态码（修订）

| 情况 | 状态码 |
|---|---|
| 全部成功 | 200 |
| 部分成功 + 部分业务失败（类别 A） | 207 |
| 全部业务失败 | 422 |
| **中止**（类别 B / C / D） | **500** + `aborted=true` + 已完成项结果 |
| 请求校验失败 | 422 |
| 未认证 | 401 |
| 无权限 | 403 |

### 3.6 响应结构补充

```json
{
  "batch_id": "b_...",
  "aborted": true,
  "abort_reason": "INFRASTRUCTURE_ERROR",
  "processed": 3,
  "total": 10,
  "succeeded": 2, "failed": 0, "uncertain": 1, "skipped": 0,
  "results": [...]
}
```

`processed < total` 表示批次提前中止。

---

## 四、修订后的结果枚举

```python
class BatchItemOutcome(str, Enum):
    SUCCESS = "success"      # 已提交（含 replayed）
    FAILED = "failed"        # 业务失败，已回滚，可安全重试
    UNCERTAIN = "uncertain"  # 提交结果未知或未预期异常，须用幂等键重试
    SKIPPED = "skipped"      # 批次内重复订单
```

---

## 五、对已批准部分的影响

| 已批准项 | 是否受影响 |
|---|---|
| 每笔独立 session | 无 |
| 顺序执行 ≤100 | 无 |
| 复用 `transition()` | 无 |
| 入口 + 每笔权限 | 无 |
| workspace 由 Principal | 无 |
| 每笔 history/log/outbox 原子 | 无 |
| 部分失败不回滚其他 | 无（类别 A 仍继续） |
| 200/207/422 | 补充 500（中止） |
| 无迁移 | 无 |

---

## 六、测试计划补充

| # | 场景 | 期望 |
|---|---|---|
| R1-1 | 同 `batch_key` 重试 → `batch_id` 相同 | 响应与审计均一致 |
| R1-2 | 重试时重放项保留原始 `batch_id` | `audit_metadata.batch_id` 不变 |
| R1-3 | 无 `batch_key` → `retry_safe=false` | 响应标记 |
| R2-1 | 同 `batch_key` + 不同订单集合 → 各自执行 | 不声称批次去重 |
| R2-2 | 无任何幂等键 → `warnings` 含 `NO_IDEMPOTENCY_KEY` | 响应标记 |
| R2-3 | 同订单同 key 不同 payload → 409 | `IDEMPOTENCY_KEY_REUSED` |
| R3-1 | 注入 `OperationalError` → 批次中止 + 500 | `aborted=true` |
| R3-2 | 注入未预期异常 → ERROR 日志 + `uncertain` + 500 | 不静默 |
| R3-3 | commit 异常 → `COMMIT_OUTCOME_UNKNOWN` + 可重试 | `retryable=true` |
| R3-4 | 业务失败不影响其他笔 | 继续处理 |

---

## 七、边界

- 无新增数据库迁移
- 不修改 B1 已验收业务逻辑
- 不改 PR #79
- 不触碰 R7 冻结项
- 不做生产 SSH / 部署 / 迁移 / WooCommerce 写入
