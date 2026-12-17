# NUOTAO-OMS-PHASE1-B3-C — FINAL SUPPLEMENT

本文件回应 B3-C 验收裁定（`ab10152`，CONDITIONALLY ACCEPTED）要求的两项补证。
不重复原始交付报告，只提供证据。

---

## 一、C-10：所有文本列均经过统一公式注入防护

### 1.1 唯一输出路径

九个字段在导出时**没有任何一列绕过安全函数**。路径只有一条：

```
BatchOperationItem
    ↓  app/api/v1/endpoints/oms.py :: _export_item_cells()
       返回九个「未处理的原始值」，不做字符串拼接
    ↓  app/core/csv_safety.py :: write_row()
       对每一个 cell 调用 sanitize_cell()，再交给 csv.writer
    ↓  csv.writer（QUOTE_MINIMAL、CRLF）
```

关键实现位置：

| 位置 | 作用 |
|---|---|
| `backend/app/api/v1/endpoints/oms.py` `_export_item_cells()` | 只做取值与 `"true"/"false"` 渲染，**不生成任何未经防护的字符串** |
| `backend/app/core/csv_safety.py` `write_row()` | `writer.writerow([sanitize_cell(cell) for cell in cells])` —— **逐列**应用 |
| `backend/app/core/csv_safety.py` `sanitize_cell()` | 防护逻辑本体 |

`write_row()` 的实现即证据：

```python
writer.writerow([sanitize_cell(cell) for cell in cells])
```

列表推导覆盖 `cells` 的**每一个元素**，因此不存在"只处理某一列"的代码路径。
端点侧也没有其他 `writerow` 调用（`_stream_export_items` 的每一行都走
`csv_safety.write_row`）。

### 1.2 九个字段逐列说明

| 序号 | 字段 | 类型 | 是否经 `sanitize_cell` | 说明 |
|---|---|---|---|---|
| 1 | `order_id` | UUID → 字符串 | **是** | 统一走 `write_row` |
| 2 | `outcome` | 枚举字符串 | **是** | 同上 |
| 3 | `from_status` | 字符串 / 空 | **是** | 同上 |
| 4 | `to_status` | 字符串 / 空 | **是** | 同上 |
| 5 | `error_code` | 字符串 / 空 | **是** | 同上 |
| 6 | `http_status` | 整数 | 经函数，**类型保留** | `sanitize_cell(409)` → `"409"`，数字语义不变 |
| 7 | `replayed` | 布尔 → `"true"/"false"` | **是** | 渲染为 `true`/`false` 后仍经函数 |
| 8 | `retryable` | 布尔 → `"true"/"false"` | **是** | 同上 |
| 9 | `created_at` | 字符串（ISO 8601） | **是** | **以字符串形式生成**，因此纳入防护 |

数值与布尔按其类型正常序列化，不做前缀改写；字符串类字段全部经过统一函数。

### 1.3 Unicode 前导空白（本次修正）

**发现的问题**：原实现只把 ASCII 空格与控制字符（` \t\r\n\v\f\x00`）当作可忽略前缀。
`\u00a0`（NBSP）、`\u3000`（全角空格）、`\u2028`（行分隔符）、`\ufeff`（BOM）、
`\u200b`（零宽空格）等**未被覆盖**，而这些正是电子表格会 trim 的字符。

**修正**：改用「可忽略字符」判定：

```python
def _is_ignorable(ch: str) -> bool:
    if ch.isspace():                                   # NBSP / EN QUAD / 行分隔符 / 全角空格…
        return True
    return unicodedata.category(ch) in {"Cc", "Cf"}    # 控制字符 / 格式化字符（ZWSP、BOM）
```

并改为**精准规则**：跳过前导可忽略字符后，若第一个**可见**字符是 `= + - @`
才加单引号。这样：

- `"\t=1+1"` → `"'\t=1+1"`（防护）
- `"\tSUM(A1)"` → `"\tSUM(A1)"`（**不防护**，因为它不是公式，加前缀会破坏正常数据）
- `"\u00a0=1+1"` → `"'\u00a0=1+1"`（防护）
- `"\u00a0hello"` → `"\u00a0hello"`（不防护）

### 1.4 测试证据

#### Unicode 前导空白矩阵（`FORMULA_CASES`，21 个用例）

| 输入 | 期望输出 | 结果 |
|---|---|---|
| `=1+1` | `'=1+1` | 通过 |
| `+1+1` / `-1+1` / `@SUM(A1)` | 加 `'` | 通过 |
| ` =1+1` | `' =1+1` | 通过 |
| `\t=1+1` / `\r=1+1` / `\n=1+1` / `\x00=1+1` | 加 `'` | 通过 |
| `\u00a0=1+1`（NBSP） | 加 `'` | 通过 |
| `\u2000=1+1` / `\u2003=1+1`（EN/EM QUAD） | 加 `'` | 通过 |
| `\u2028=1+1` / `\u2029=1+1`（行/段分隔符） | 加 `'` | 通过 |
| `\u202f=1+1` / `\u205f=1+1` | 加 `'` | 通过 |
| `\u3000=1+1`（全角空格） | 加 `'` | 通过 |
| `\ufeff=1+1`（BOM） | 加 `'` | 通过 |
| `\u200b=1+1`（零宽空格） | 加 `'` | 通过 |
| `\tSUM(A1)` | **不变** | 通过 |
| ` hello` / `\u00a0hello` | **不变** | 通过 |
| `plain text` / `""` | 不变 | 通过 |

#### 全字段防护测试（新增 3 项）

| 测试 | 证明什么 |
|---|---|
| `test_write_row_sanitises_every_cell_position` | 一行 9 个位置全部为 `=x` 时，**前 5 个字符串列与第 9 列全部加前缀**，第 6 列 `409` 保持数字、第 7/8 列保持 `true`/`false` |
| `test_every_text_column_of_an_item_is_sanitised` | 用 `_HostileItem`（九个字段均为 `=xxx`）走 **`_export_item_cells` → `write_row`** 真实路径，断言第 0–4 列全部被防护、第 5 列 `500`、第 6/7 列布尔、第 8 列空 |
| `test_created_at_column_is_text_and_therefore_sanitised` | 证明 `created_at` 以字符串生成（`2026-12-15T15:30:00Z`），且恶意值 `=2026-12-15` 被防护为 `'=2026-12-15` |

`_HostileItem` 的意义：真实表对 `outcome` / `from_status` / `to_status` 有枚举
CHECK 约束，无法在数据库中放 `=1+1`。用该对象可以直接证明**这几列的输出路径
同样经过统一函数**——即使未来某个写入方存入了非预期字符串，导出仍然是惰性的。

#### 端到端（真实数据库）

`test_export_neutralises_a_formula_in_a_stored_field`：向 `error_code` 存入
`=HYPERLINK("http://evil","click")`，导出的单元格为
`'=HYPERLINK("http://evil","click")`。

#### PostgreSQL 实际执行

```
[verify] formula cell = '\'=HYPERLINK("http://evil.example","open")'
[verify] sanitised row = ["'=1", "'=2", "'=3", "'=4", "'=5", '200', 'true', 'false', "'=9"]
[verify] unicode leading space = "'\xa0=1+1"
[verify] unicode padding matrix = ok
```

### 1.5 结论

不存在绕过安全函数的字符串输出路径：`write_row()` 是唯一的单元格写出点，
它对列表中的**每个**元素调用 `sanitize_cell()`；端点不拼接字符串，也不自行
调用 `csv.writer`。Unicode 前导空白已纳入可忽略字符判定。

---

## 二、C-权限：operator 授权的依据与最小权限

### 2.1 结论先说

审查后发现，本次实现对 `operations` 的授权**超出了既有范围**，已**收紧**为
仅 `admin` 与 `operator` —— 与既有订单导出端点的角色范围**完全一致**。

### 2.2 operator 原本是否具有业务数据导出职责

**是。** 既有端点 `GET /api/v1/oms/orders/export`（B2-A，本次未修改）使用：

```python
OperatorUser = Annotated[UserResponse, Depends(require_role("operator"))]
```

而 `require_role` 的实现是：

```python
if current_user.role == "admin":
    return current_user
if current_user.role not in roles:
    raise HTTPException(403, ...)
```

即：**`admin` 与 `operator` 可以通过，`operations` 会被 403**。

因此：

- `operator` 在本次变更**之前**就已经能够把订单数据导出为 CSV；
- 本阶段只是让 `operator` 在**批次结果**上具备同一能力，属于职责延伸而非新增职责；
- `operations` 原本**不能**导出任何东西，本次也不应让它具备该能力。

### 2.3 修改前后的角色权限差异

| 角色 | 变更前 `EXPORT` | 变更后 `EXPORT` | 说明 |
|---|---|---|---|
| `admin` | 无（无此权限码） | **有** | 既有导出端点本就放行 admin |
| `operator` | 无（无此权限码） | **有** | 与既有导出端点的角色范围一致 |
| `operations` | 无 | **无** | 既有导出端点 403，本次维持不授予 |
| `viewer` | 无 | 无 | 只读 |
| `system` | 无 | 无 | 机器身份，不获得文件导出 |
| `integration` | 无 | 无 | 同上 |

**相对首次交付的收紧**：`ab10152` 曾把 `EXPORT` 授予 `operations`。补证阶段发现
`operations` 在既有导出端点会被 `require_role("operator")` 拒绝，因此**撤销**了
该项授予。收紧后的角色集合为 `{admin, operator}`。

### 2.4 是否存在继承或默认权限导致的意外授权

**没有。** 证据：

```python
_OPERATOR_WITH_EXPORT = _OPERATOR_PERMISSIONS | {PERM_OMS_EXPORT}
_ADMIN_PERMISSIONS    = _OPERATOR_WITH_EXPORT | {RECOVER_FAILED, MANUAL_OVERRIDE}

ROLE_PERMISSIONS = {
    "admin":       _ADMIN_PERMISSIONS,
    "operations":  _OPERATOR_PERMISSIONS,       # 不含 EXPORT
    "operator":    _OPERATOR_WITH_EXPORT,
    "system":      _OPERATOR_PERMISSIONS,       # 不含 EXPORT
    "integration": _OPERATOR_PERMISSIONS,       # 不含 EXPORT
    "viewer":      {PERM_OMS_STATUS_READ},
}
```

- `EXPORT` **不在** `_OPERATOR_PERMISSIONS` 中，因此 `operations` / `system` /
  `integration` 不会通过基础集合间接获得；
- 角色表是显式字典，没有 fallback / 通配 / 前缀匹配；
- `Principal` 的权限只由 `ROLE_PERMISSIONS[role]` 构造，构造函数不追加权限。

### 2.5 测试证据

| 测试 | 断言 |
|---|---|
| `test_export_needs_both_permissions` | `viewer` / `system` / `integration` / **`operations`** → **403**；`operator` / `admin` → **200** |
| `test_permission_sets_are_what_the_export_assumes` | 静态断言 `admin` / `operator` 同时持有两个权限；`operations` / `viewer` / `system` / `integration` **均不持有** `EXPORT` |
| `test_no_role_inherits_export_implicitly` | 全表扫描：持有 `EXPORT` 的角色集合**恰好等于** `{admin, operator}`；且每个持有者同时持有 `BATCH_STATUS`（使 AND 有意义） |

PostgreSQL 侧：

```
[verify] export permissions = ok (holders=['admin', 'operator'])
```

---

## 三、变更范围

| 文件 | 变更 |
|---|---|
| `backend/app/core/csv_safety.py` | Unicode 可忽略字符判定；精准规则（仅可见首字符为公式前导才加前缀） |
| `backend/app/core/principal.py` | **收紧**：`EXPORT` 仅授予 `admin` 与 `operator` |
| `backend/tests/test_oms_b3c_export.py` | 33 → **50** 项（Unicode 矩阵、全字段防护、权限收紧断言） |
| `backend/scripts/verify_b3c_postgres.py` | 新增全列防护与 Unicode 矩阵验证；权限持有者断言 |

**未修改**：migration `0099`、`batch_operations` / `batch_operation_items` 约束、
B3-A / B3-B 业务逻辑、B1 订单导出的 `_safe_text` 与端点行为。

## 四、验证结果

| 项 | 结果 |
|---|---|
| B3-C 测试 | **50 passed, 0 failed** |
| 九套件回归 | 见交付报告更新（B1 / B2 / B3-A / B3-B / B3-C） |
| PostgreSQL 16.2 | **RESULT: PASS** |
| Ruff | All checks passed |
| `git diff --check` | 干净 |
| 工作区 | 干净 |

## 五、未做的事

- 未启动 B3-D；
- 未修改 migration 或数据模型；
- 未扩大任何角色的既有能力（`operations` 的授权已撤回）。
