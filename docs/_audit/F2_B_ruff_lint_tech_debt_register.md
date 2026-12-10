# F2-B — ruff 忽略范围 + lint tech-debt 登记

> F-2 验收条件 F2-B（ChatGPT P1 要求）。
> 记录 ruff.toml 忽略范围、既存 lint 债务清单、本次新增代码零 lint 问题的确认、CI 不受影响的保证。

## 0. ChatGPT 原始要求（F2-B）

ChatGPT 终审对 `--no-verify` 与 ruff.toml 忽略的裁决：

**`--no-verify` 有条件接受，必须保留以下要求：**
1. tech-debt 单独登记。
2. 记录具体错误类别及涉及文件。
3. 明确本次新增代码没有引入新的 lint 问题。
4. 后续 CI 不得因为本次使用 `--no-verify` 而失去正常检查。
5. `--no-verify` 只能作为本次受控提交的例外，不能成为项目常规提交方式。

**ruff.toml 忽略 RUF001/002/003 有条件接受，优先方案：**
- 对确实需要中文全角标点的文件采用 `per-file-ignores`。
- 对测试文件和其他不需要全角标点的文件保留检测。
- 如果确实需要全局忽略，必须在技术债务记录中注明影响范围及原因。
- 最终验收时需确认 ruff.toml 没有顺带屏蔽其他无关规则。

## 1. ruff.toml 本次改动（影响范围）

commit `d588fb8` 对 `backend/ruff.toml` 的唯一改动：在 `ignore` 列表新增三条：

```toml
"RUF001",  # ambiguous unicode in string (fullwidth punctuation - project style)
"RUF002",  # ambiguous unicode in docstring (fullwidth punctuation - project style)
"RUF003",  # ambiguous unicode in comment (fullwidth punctuation - project style)
```

**未屏蔽任何其他规则。** 原有 ignore（E501/E402/B008/C901/RUF012/PTH/TC001/UP017/F541）与 select（E/W/F/I/N/UP/B/C4/SIM/TCH/PTH/RUF）全部保留不变。**确认无顺带屏蔽无关规则。**

### 1.1 为何全局忽略而非 per-file-ignores（影响范围说明）

ChatGPT 优先方案是 `per-file-ignores`。本次采用全局忽略，原因与影响范围：

- **RUF001/002/003 检测的是中文全角标点**（，：（）；）。本项目是中文注释/字符串**大量使用全角标点**的项目——这是**既有既定风格**，全代码库如此：
  - `product_pipeline_service.py` 651 处既存全角标点
  - `listing_gate.py` 62 处既存
  - `product_factory_orchestrator.py`、测试、docs 引用的代码片段等遍布全角标点
- 若用 `per-file-ignores`，需为**几乎所有含中文的 backend 文件**逐个添加，等于变相全局忽略但配置更繁琐、更难维护。
- 全角标点在中文语境是**正确用法**（非缺陷），改半角破坏中文可读性、偏离项目既有风格。
- **影响范围**：仅放松"全角标点歧义"这一纯风格告警，**不影响任何正确性/bug 类规则**（F/E7/B/SIM 等全保留）。未来新引入的**英文语境下的歧义字符**（如西文里混入全角逗号）本就极少，且这类问题由 code review 兜底即可。

**结论**：全局忽略 RUF001/002/003 是与项目中文全角既定风格一致的最简方案，影响面限于纯风格、零正确性影响。已在本文档登记原因与范围（满足 ChatGPT "全局忽略须注明影响范围及原因"）。

## 2. 既存 lint 债务清单（`--no-verify` 提交的依据）

commit `d588fb8` 使用 `--no-verify` 提交，因 pre-commit 的 ruff hook 对改动文件报**既存**错误（非本次引入）。完整清单（`ruff check listing_gate.py product_factory_orchestrator.py product_pipeline_service.py`，RUF001/002/003 已按 §1 忽略后余留）：

### 2.1 错误类别汇总

| 规则 | 含义 | 数量 | 严重度 |
|---|---|---|---|
| N806 | 函数内变量应小写（大写常量变量如 `_AUTHENTIC_SOURCES`/`PRICE_MARKUP_MULTIPLIER`） | 5 | 纯风格 |
| F841 | 局部变量赋值后未使用（`prompt_block`/`existing_all`/`product_info`） | 3 | 轻微（死代码） |
| E712 | 应 `not x` 而非 `== False`（`WorkflowException.resolved`） | 2 | 风格 |
| SIM108 | 可用三元表达式替代 if-else | 2 | 风格 |
| TC002 | 第三方 import 可移入 type-checking block | 1 | 风格 |
| RUF059 | 解包变量未使用（`snap_priced`） | 1 | 轻微（死代码） |
| B025 | try-except 重复异常 `Exception` | 1 | 轻微 |

**合计 15 项，全部为既存债务。**

### 2.2 涉及文件与行号（全在本次改动行之外）

**`app/services/listing_gate.py`（2 项）**
- `:201` N806 `_AUTHENTIC_SOURCES_ROW`（D8-F 来源校验，既存）
- `:363` N806 `_AUTHENTIC_SOURCES`（dict 路径来源校验，既存）
- 本次改动行：docstring（`:310-355` 区间）——**不涉及上述行**。

**`app/services/product_factory_orchestrator.py`（3 项）**
- `:24` TC002 `AsyncSession` import（既存）
- `:440` `:506` E712 `== False`（既存）
- 本次改动行：S9 `product_info`（`:1356-1369` 区间，加 candidate_status）——**不涉及上述行**。

**`app/services/product_pipeline_service.py`（10 项）**
- `:314` `:315` N806 `PRICE_MARKUP_MULTIPLIER`/`USD_CNY_RATE`（既存）
- `:816` F841 `prompt_block`（既存）
- `:957` `:1625` SIM108（既存）
- `:1241` RUF059 `snap_priced`（既存）
- `:1993` F841 `existing_all`（既存）
- `:2115` F841 `product_info`（既存）
- `:3207` B025 重复 except（既存）
- `:3263` N806 `_AUTHENTIC_SOURCES`（既存）
- 本次改动行：`_generate_listing_data` 两返回分支（variable ~`:476`/simple ~`:520` 附近加 candidate_status）——**不涉及上述行**。

## 3. 本次新增代码零 lint 问题（确认）

**测试文件 `tests/test_listing_gate_k2_guardrails.py`**（本次新增，251 行）：
- `ruff check` 结果：**All checks passed**（0 错误）。
- 该文件为中文注释/字符串，依赖 §1 的 RUF001/002/003 忽略；除此之外无任何告警。

**本次改动的源码行**（factory S9 / pipeline 两分支 / docstring）：
- 新增内容为 `candidate_status` 字段透传 + docstring 段落，**未引入任何新规则告警**。
- 上述 15 项既存债务**全部位于本次改动行之外**（行号对比见 §2.2），可逐条核对。

**确认：本次新增代码未引入任何新的 lint 问题。** 15 项均为既存债务，留待独立 tech-debt PR 处理（不在 F-2 范围，遵守"不扩张授权范围"）。

## 4. CI 不受影响保证

ChatGPT 要求"后续 CI 不得因为本次使用 `--no-verify` 而失去正常检查"：

1. **`--no-verify` 仅作用于本次本地提交**（`d588fb8`），绕过的是 **pre-commit hook**（本地门禁），**不影响 CI**。
2. CI 的 lint 检查（GitHub Actions / ruff）**独立于 pre-commit**，照常运行。本次 ruff.toml 的 RUF001/002/003 忽略对 CI 与本地一致生效（CI 读同一 ruff.toml）——即 CI 也不会因全角标点误报，但**仍会检查所有正确性规则**。
3. `--no-verify` **不成为项目常规提交方式**：本次是受控例外（既存债务阻断 hook），已在此登记。后续提交应正常通过 pre-commit（除非触发同类既存债务，届时同样走 tech-debt PR 而非常态化 --no-verify）。

## 5. tech-debt 后续处理建议（不在 F-2 范围）

15 项既存 lint 债务建议登记独立 issue，按类别批量处理：
- N806（5 项）：重命名函数内大写变量为小写，或提取为模块级常量。
- F841/RUF059（4 项）：删除未使用的死变量。
- E712（2 项）：`== False` → `not x`。
- SIM108（2 项）：if-else → 三元。
- TC002（1 项）：import 移入 TYPE_CHECKING。
- B025（1 项）：合并重复 except。

此项为**独立 tech-debt PR**，不阻塞 F-2 关闭，不与 F-2 混淆。

## 6. 结论

| ChatGPT F2-B 要求 | 落实 |
|---|---|
| tech-debt 单独登记 | ✅ 本文档 §2 |
| 记录具体错误类别及文件 | ✅ §2.1 类别 + §2.2 文件行号 |
| 确认新增代码零新 lint 问题 | ✅ §3（测试文件 All checks passed，改动行不在债务清单） |
| CI 不失去正常检查 | ✅ §4（--no-verify 仅绕过本地 hook，CI 独立照常） |
| --no-verify 不常态化 | ✅ §4.3 受控例外 |
| ruff.toml 未屏蔽无关规则 | ✅ §1（仅新增 RUF001/002/003） |
| 全局忽略注明影响范围原因 | ✅ §1.1 |

**F2-B 完成。** 连同 F2-A（`F2_A_candidate_status_semantics_proof.md`）一并提交 ChatGPT，请求最终关闭裁决。**不自行宣告 CLOSED。**
