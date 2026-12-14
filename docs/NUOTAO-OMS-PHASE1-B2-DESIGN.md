# NUOTAO OMS Phase 1-B2 — 批量状态转换 API 设计方案

> 状态：**设计待审批，未开始编码**
> 基线：`0730822a78630ed9be3ca58b85d7873854700a9f`（B1 CLOSED）
> 分支：`os-p13-l3`
> 日期：2026-12-15

---

## 一、目标与边界

### 1.1 目标

在已验收的三层基础上提供批量状态转换能力：

| 层 | 已交付 | 复用方式 |
|---|---|---|
| Phase 1-A | `order_status_service.transition()` | **直接调用，不另建路径** |
| Phase 1-B0 | `Principal` + 权限码 | 由 API 依赖注入 |
| Phase 1-B1 | 单笔 API + 异常映射 | 保持原行为不变 |

### 1.2 明确不做

- 不新建绕过权限校验的状态转换路径
- 不修改已验收的 B1 单笔 API 行为
- 不引入生产数据库迁移（本阶段原则上无 schema 变更）
- 不做 WooCommerce 生产写入
- 不做生产部署 / SSH / 迁移

---

## 二、API 结构

### 2.1 请求

```http
POST /api/v1/oms/orders/batch/status
Content-Type: application/json
Idempotency-Key: <可选，批次级>

{
  "items": [
    {
      "order_id": "uuid",
      "idempotency_key": "per-item-key"
    },
    ...
  ],
  "dimension": "order",
  "target_status": "confirmed",
  "expected_current_status": "created",
  "reason": "Bulk confirm after payment review"
}
```

**设计要点**：

| 字段 | 说明 |
|---|---|
| `items` | 每项一个订单；**上限 100 笔** |
| `items[].idempotency_key` | **每笔独立幂等键**；缺省时按 `(批次 key, order_id)` 派生 |
| `dimension` / `target_status` / `expected_current_status` / `reason` | 批次级共享（同一批做同一件事） |

**为什么幂等键在每笔上**：单笔 `transition()` 的唯一索引是
`(workspace_id, order_id, dimension, idempotency_key)`，所以幂等天然是"每订单"粒度。
批次级 `Idempotency-Key` 只用于识别"同一次批量请求"，不替代每笔的键。

### 2.2 响应

```json
{
  "batch_id": "b_01HQ...",
  "total": 3,
  "succeeded": 2,
  "failed": 1,
  "skipped": 0,
  "results": [
    {
      "order_id": "uuid-1",
      "outcome": "success",
      "from_status": "created",
      "to_status": "confirmed",
      "history_id": "uuid",
      "replayed": false
    },
    {
      "order_id": "uuid-2",
      "outcome": "success",
      "from_status": "created",
      "to_status": "confirmed",
      "history_id": "uuid",
      "replayed": true
    },
    {
      "order_id": "uuid-3",
      "outcome": "failed",
      "error_code": "INVALID_TRANSITION",
      "http_status": 409,
      "detail": "order: created -> shipped is not allowed"
    }
  ],
  "trace_id": "..."
}
```

**HTTP 状态码**（批次级）：

| 情况 | 状态码 | 说明 |
|---|---|---|
| 全部成功 | **200** | |
| 部分失败 | **207** | Multi-Status；`results` 逐笔区分 |
| 全部失败 | **422** 或首个错误的映射码 | 见 4.3 |
| 请求校验失败（超上限、维度非法、空 items） | **422** | 不执行任何笔 |
| 未认证 | **401** | |
| 无批量权限 | **403** | |

---

## 三、批量事务边界

### 3.1 核心原则

> **每笔订单独立事务，逐笔提交。绝不把 100 笔包成一个大事务。**

### 3.2 实现方式

```python
async def transition_batch(session_factory, *, principal, items, ...):
    results = []
    for item in items:
        async with session_factory() as session:
            try:
                result = await order_status_service.transition(
                    session, principal=principal, order_id=item.order_id, ...
                )
                await session.commit()
                results.append(success(result))
            except OrderStatusError as exc:
                await session.rollback()
                results.append(failed(item, exc))
            except Exception as exc:
                await session.rollback()
                results.append(failed(item, exc, unexpected=True))
    return results
```

**每笔一个 session**：单笔失败的回滚不会影响其他笔已提交的数据。

### 3.3 为什么不用共享 session

共享 session 下，一次 `rollback()` 会丢弃同批次其他笔的待提交写入。
即使改用 SAVEPOINT（嵌套事务），PostgreSQL 的锁持有时间也会随批次线性增长，
与"防止无限制请求"的目标冲突。

---

## 四、失败语义

### 4.1 部分失败

- **单笔失败不回滚已成功项**
- 每个失败项携带 `error_code` + `http_status` + `detail`
- `succeeded + failed + skipped == total` 必须成立

### 4.2 重复订单

同一批次内出现相同 `order_id`：

| 策略 | 说明 |
|---|---|
| **去重 + 标记** | 只执行第一次，后续记为 `skipped`，`error_code="DUPLICATE_IN_BATCH"` |

理由：同一订单在同一批次做两次相同转换，第二次必然撞幂等键或状态机，没有业务价值。

### 4.3 全批失败

- 若全部失败且错误码一致 → 返回该错误的 HTTP 码（例如全部 403）
- 若错误码不一致 → 返回 **422**，`results` 逐笔说明

### 4.4 请求级校验（不执行任何笔）

以下情况**在打开任何 session 之前**拒绝：

| 校验 | 状态码 |
|---|---|
| `items` 为空 | 422 |
| `len(items) > 100` | 422 `BATCH_SIZE_EXCEEDED` |
| `dimension` / `target_status` 非法 | 422 |
| 同一批次内 workspace 不一致 | 无法出现（workspace 来自 Principal） |

---

## 五、幂等键设计

### 5.1 三层幂等

| 层 | 键 | 作用 |
|---|---|---|
| **批次级** | HTTP `Idempotency-Key` | 标识"同一次批量请求"；写入响应缓存（若后续需要） |
| **每笔级** | `items[].idempotency_key` | 由 `transition()` 的唯一索引保证 |
| **缺省派生** | `f"{batch_key}:{order_id}"` | 客户端未提供每笔键时使用 |

### 5.2 重放行为

- 每笔命中已存记录 → 该笔 `replayed=true`，`outcome=success`
- 每笔键复用但请求体不同 → 该笔 `outcome=failed`，`error_code=IDEMPOTENCY_KEY_REUSED`，HTTP 409
- 重放**仍需通过权限复检**（沿用 B1-R3 的 `_require_permissions_for_recorded_transition`）

### 5.3 批次重试

客户端重试整批时：
- 已成功的笔因幂等键命中 → `replayed=true`，无重复写入
- 失败的笔重新尝试

---

## 六、权限与 workspace 隔离

### 6.1 权限

| 检查点 | 权限 |
|---|---|
| 批量入口 | `PERM_OMS_BATCH_STATUS` |
| 每笔执行 | `PERM_OMS_STATUS_UPDATE`（由 `transition()` 内部检查） |
| failed→fulfilling 笔 | 额外 `PERM_OMS_RECOVER_FAILED` |
| unknown 笔 | 额外 `PERM_OMS_MANUAL_OVERRIDE` + human |

**关键**：批量入口鉴权**不能替代**每笔鉴权。`transition()` 内部固定权限链，
批量层只是多一道入口检查。

### 6.2 workspace 隔离

- `workspace_id` 来自 `Principal`（`get_principal` 依赖）
- 每笔 `transition()` 内 `WHERE workspace_id = ?` 行锁
- 跨 workspace 订单 → 该笔 `failed`，`error_code=ORDER_NOT_FOUND`（404），不泄露存在性

---

## 七、结果结构与可审计性

### 7.1 batch_id

- 每次请求生成 `batch_id`（UUID）
- 写入每笔 `order_status_history.audit_metadata["batch_id"]`
- 写入每笔 Outbox `payload.batch_id`

**复用现状**：`transition()` 已支持 `batch_id` 参数并写入两处，无需改生产代码。

### 7.2 逐笔审计

每笔成功转换独立产生：
- 1 条 `order_status_history`
- 1 条 `operation_logs`
- 1 条 `outbox_events`

与单笔 API 完全一致（同一 `transition()` 路径）。

---

## 八、实现范围

### 8.1 新增文件

| 文件 | 内容 |
|---|---|
| `backend/app/services/order_batch_service.py` | 批量编排：去重、逐笔 session、结果聚合 |
| `backend/app/schemas/oms.py`（追加） | `BatchStatusIn` / `BatchStatusItemIn` / `BatchStatusOut` / `BatchStatusItemOut` |
| `backend/app/api/v1/endpoints/oms.py`（追加） | `POST /orders/batch/status` |
| `backend/tests/test_oms_batch_api.py` | API 测试 |

### 8.2 生产代码改动评估

| 项 | 是否需要改 |
|---|---|
| `order_status_service.transition()` | **不改**（已支持 batch_id） |
| `Principal` / 权限码 | **不改**（`PERM_OMS_BATCH_STATUS` 已存在） |
| 异常映射（`http_status`） | **不改**（`OrderStatusError` 已带 `http_status`） |
| 数据库 schema | **不改**（无新增表/列） |
| 迁移 | **无** |

**结论**：B2 是**纯增量**——新增 service + schema + 端点 + 测试，不动已验收代码。

---

## 九、测试计划

### 9.1 API 测试（目标 15 项）

| # | 场景 | 期望 |
|---|---|---|
| 1 | 未认证 | 401 |
| 2 | 无 `batch.status` 权限（viewer） | 403 |
| 3 | 全部成功（3 笔） | 200，`succeeded=3` |
| 4 | 部分失败（2 成功 1 非法转换） | 207，逐笔结果 |
| 5 | 全部失败（3 笔非法转换） | 422，`failed=3` |
| 6 | 空 items | 422 |
| 7 | 超上限（101 笔） | 422 `BATCH_SIZE_EXCEEDED` |
| 8 | 重复订单去重 | 200/207，`skipped=1`，`DUPLICATE_IN_BATCH` |
| 9 | 跨 workspace 订单 | 该笔 404，其他成功 |
| 10 | 每笔幂等键重放 | 该笔 `replayed=true` |
| 11 | 每笔键复用但体不同 | 该笔 409 `IDEMPOTENCY_KEY_REUSED` |
| 12 | 无权限重放特殊操作 | 该笔 403 |
| 13 | failed→fulfilling 批（operator） | 该笔 403 |
| 14 | failed→fulfilling 批（admin） | 该笔成功 |
| 15 | 批次 `batch_id` 写入审计 | 每笔 history `audit_metadata.batch_id` 一致 |

### 9.2 PostgreSQL 专项

| 场景 | 期望 |
|---|---|
| 并发：同一订单在两个批次中 | 一笔成功，另一笔 `STALE_ORDER_STATE` |
| 每笔事务独立 | 中途失败不影响已提交笔 |

### 9.3 回归

- B1 单笔 API 全部 31 项保持通过
- Service 42/45 保持通过
- OMS / Outbox / Auth 合并回归 214 项保持通过

---

## 十、风险与对策

| 风险 | 对策 |
|---|---|
| 100 笔 × 独立事务 → 耗时 | 明确上限；响应不阻塞（同步返回逐笔结果） |
| 锁持有时间增长 | 逐笔提交释放锁，不累积 |
| 部分失败语义被误解 | 用 207 + 逐笔 `outcome`，文档写明 |
| 客户端重试造成重复 | 每笔幂等键 + 批次 key 派生 |
| 批量层绕过权限 | 入口 + 每笔双重检查，测试覆盖 |

---

## 十一、交付计划

| 步骤 | 内容 |
|---|---|
| 1 | 提交本设计方案，等待审批 |
| 2 | 实现 `order_batch_service` + schema + 端点 |
| 3 | 15 项 API 测试 + 2 项 PostgreSQL 专项 |
| 4 | 全量回归 + Ruff + diff check |
| 5 | 提交并报告 |

---

## 十二、边界声明

- 本方案**不涉及**生产部署、生产数据库迁移、SSH、WooCommerce 生产写入
- 不改 PR #79
- 不触碰 R7 冻结项
- 不修改已验收的 B1 业务逻辑
- 不新增数据库迁移
