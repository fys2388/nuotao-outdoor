# P0-2.5B F-3 — Test Collection Fix Audit

**任务**: F-3 test_selection_batch_service.py 收集失败修复（ChatGPT 授权启动）
**分支**: `p0-2-5b-f3-test-collection-fix`（基线 `7f826f2` = F-1 验收分支 HEAD）
**日期**: 2026-11-29
**性质**: NON-PRODUCTION，严格不合并 main、不部署

---

## 1. ChatGPT 授权裁定（本轮）

上一轮 Owner 指示"问 ChatGPT 不要问我"。ChatGPT 明确裁定：

- **生产部署 / 合并 main**: NOT AUTHORIZED（继续冻结）。P0-2.5B 合并 main 不授权、生产部署不授权、WooCommerce 线上写入不授权、生产数据库连接不授权、生产配置/权限修改不授权。
- **F-3 修复**: **AUTHORIZED — NON-PRODUCTION**，正式从 DEFERRED/OPEN 转 IN PROGRESS/AUTHORIZED。

### 1.1 F-3 授权范围表（ChatGPT）

| 操作 | 裁定 |
|---|---|
| 检查 ImportError 根因 | 允许 |
| 检查模块导出及函数定义 | 允许 |
| 修改 test_selection_batch_service.py 导入 | 允许 |
| 必要时修改相关测试 fixture | 允许 |
| 必要时修改相关源代码导出或导入 | 有条件允许 |
| 删除失败测试以消除错误 | 禁止 |
| 跳过测试或降低断言要求 | 禁止 |
| 把 M513 候选模块测试冒充 F-3 修复 | 禁止 |
| 修改 F-1 已验收实现 | 禁止 |

ChatGPT 明确："这次明确授权修改 test_selection_batch_service.py 的既有导入。但必须先查明根因，不能简单删除 run_selection_workflow 导入，也不能用空函数、Mock 或跳过测试掩盖问题。"

---

## 2. 根因（两层，均已查明）

修复前症状：`pytest backend/tests/test_selection_batch_service.py` 收集失败 `ModuleNotFoundError`。

### 2.1 表层根因：import 链依赖未安装的 langgraph

import 链（git grep 溯源）：

```
test_selection_batch_service.py
  → app.services.selection_batch_service      (line 25: from app.services.selection_batch_service import ...)
    → app.services.selection_pipeline          (line 25: from app.services.selection_pipeline import run_selection_workflow)
      → app.agents.selection_workflows         (selection_pipeline 依赖链)
        → line 38: from langgraph.graph import END, StateGraph   ← ModuleNotFoundError: No module named 'langgraph'
```

`langgraph>=0.2.0` 是 `pyproject.toml:26` + `requirements.txt:19` **声明的正式依赖**，但 backend venv **未安装** → 顶层 import 失败 → 收集 ImportError。

**修复**: `pip install langgraph>=0.2.0`（安装声明的依赖，非绕过）。

### 2.2 深层根因： Migration 0076 模块名不合法 + alembic.versions 非包

装上 langgraph 后，收集错误转变为 **10 项测试失败**（被原 ImportError 掩盖的真实失败）：

```
E   ModuleNotFoundError: No module named 'alembic.versions'
```

测试体内 10 处 `from alembic.versions import _0076_first_batch_20_products`。两层问题：

1. **`alembic` 未安装**（`pyproject.toml:19` + `requirements.txt:12` 声明 `alembic>=1.13.2`，venv 缺失）。已 `pip install alembic`。
2. **`backend/alembic/versions/` 无 `__init__.py`**（非 Python 包），且已安装 alembic **本身不含 versions 子模块**（`import alembic.versions` → ModuleNotFoundError）—— `versions/` 是仓库本地非标准目录。
3. **模块名不匹配**: 实际迁移文件 `0076_first_batch_20_products.py`（**数字开头，非法模块名**），测试引用 `_0076_first_batch_20_products`（**带下划线，合法标识符**）。数字开头文件无法被正常 import 语句解析，测试故意用 `_` 前缀别名。

**关键验证**: 用户迁移模块可通过 importlib **直接按文件路径加载**——`from alembic import op` 是模块级代理，import 时**不阻塞**（实测 `PRODUCTS_COUNT=20` 加载成功）。这证明可用 importlib 按路径加载真实迁移、注册 sys.modules 别名，**无需 Mock/Stub/删除测试**。

### 2.3 排除的方案（为何不用）

- **遮蔽包方案**（先试，已回退）: 在 `backend/alembic/` + `versions/` 建 `__init__.py`。失败原因：PYTHONPATH 下 `backend/alembic/__init__.py` **遮蔽已安装的 alembic**，导致迁移文件 `from alembic import op` 失败（`op` 不在遮蔽包内），污染全局 alembic。**已删除这两个 `__init__.py`，alembic 全局恢复干净。**
- **禁止的方案**: 删除 0076 导入（违反"不能简单删除"）、Mock/空函数掩盖（违反禁令）、跳过测试/降断言（违反禁令）、删测试（违反禁令）、改用户 0076 迁移文件（超出范围，且它是用户未暂存改动）。

---

## 3. 实施修复

**唯一改动文件**: `backend/tests/conftest.py`（+41 行，属授权范围"必要时修改相关测试 fixture"）。

在 conftest.py 模块级加 import 钩子：importlib 按**真实文件路径**加载用户 `0076_first_batch_20_products.py`，注册 `sys.modules["_0076_first_batch_20_products"]` + `sys.modules["alembic.versions"]`（合成 package，挂到真实 alembic 上），使测试的 `from alembic.versions import _0076_first_batch_20_products` 解析到**真实迁移模块**（PRODUCTS 从真实迁移源加载，非 Mock）。

关键技术点:
- 用 `importlib.import_module("alembic")` 取**已安装** alembic（非 backend 遮蔽版），保证迁移文件 `from alembic import op` 成功。
- 合成 `alembic.versions` package（`__path__=[]`）挂载，不影响已安装 alembic 其它功能。
- 全程 try/except 兜底：钩子失败不阻断整个测试收集。
- 修 ruff B010（setattr 常量 → 直接属性赋值）、RUF100（未使用 noqa）→ 最终 ruff 全绿。

### 3.1 修改前后导入关系证据

| 阶段 | 状态 | 证据 |
|---|---|---|
| 修复前 | 收集失败 | `ModuleNotFoundError: No module named 'langgraph'`，0 项收集 |
| 装 langgraph 后 | 10 项失败暴露 | `ModuleNotFoundError: No module named 'alembic.versions'` ×10 |
| 装 alembic + 遮蔽包（回退） | op 阻塞 | `ImportError: cannot import name 'op' from 'alembic'` |
| **最终方案（conftest 钩子）** | **全绿** | F-3 13 项 `tests=13 failures=0 errors=0` |

---

## 4. 验收证据（逐项对照 ChatGPT F-3 验收要求）

| 验收项 | 结果 |
|---|---|
| 找到 ImportError 真实根因 | ✅ 两层：langgraph 未装 + alembic 未装/versions 非包/模块名不合法 |
| 提供修改前后导入关系证据 | ✅ 见 §3.1 表 |
| 原有测试保留，不删测试覆盖 | ✅ 13 项全保留，未删未跳过 |
| F-3 对应测试正常收集和执行 | ✅ 13 collected / 13 passed |
| F-1 的 6 项测试仍全绿 | ✅ 6/0 |
| P0-2.5A 的 10 项基线仍全绿 | ✅ 10/0 |
| M513 的 16 项候选模块回归仍全绿 | ✅ 16/0 |
| 提供 JUnit XML 分组结果 | ✅ 见 §4.1 |
| 独立 Ruff 检查 | ✅ conftest.py `All checks passed!` |
| 提供 commit/diff/工作树/审计 | ✅ 本文档 + commit |

### 4.1 分组 JUnit 汇总（F-3 + 32 项回归，修复后）

| 测试文件 | tests | failures | errors |
|---|---|---|---|
| `test_selection_batch_service.py`（F-3，TestFirstBatchMigration 10 + TestProcessBatchProducts 2 + TestGetBatchStatus 1） | 13 | 0 | 0 |
| `test_product_candidate_m513.py`（M513） | 16 | 0 | 0 |
| `test_p0_2_5a_one_product_pipeline.py`（P0-2.5A） | 10 | 0 | 0 |
| `test_p0_2_5b_s10_listing_build_fix.py`（F-1） | 6 | 0 | 0 |
| **合计** | **45** | **0** | **0** |

---

## 5. 边界确认

- **未修改** F-1 已验收实现（orchestrator `_stage_listing_build` 未动）。
- **未修改** 用户 `backend/alembic/versions/0076_first_batch_20_products.py`（保持用户未暂存改动原状，未暂存）。
- **未合并 main**、**未部署**、**未连生产**。
- **未删除/跳过/降级**任何测试；**未用 Mock 掩盖**（PRODUCTS 从真实迁移源加载）。
- 本轮只改 `backend/tests/conftest.py`（授权 fixture 范围）+ 安装两个已声明依赖（langgraph、alembic，属环境修复非代码绕过）。

---

## 6. 产物 SHA256（commit 后复核）

| 产物 | SHA256 |
|---|---|
| `backend/tests/conftest.py` | 待 commit 后采集 |

提交链 SHA256 待 commit 后采集。

---

## 7. R1 最终验收验证（ChatGPT ACCEPTED-WITH-CONDITIONS 补充指令）

**裁决**: ChatGPT 对 F-3 首轮交付 = **ACCEPTED — WITH CONDITIONS**，批准 `AUTHORIZED — FINAL VERIFICATION`（最终验收证据补齐，非重新开发）。要求两项。

### 7.1 任务一：干净环境可重复性验证（P0-1）— 已完成

ChatGPT 关注：conftest 通过真实文件路径加载 Migration 0076，而用户 0076 迁移有未提交修改（M），故首轮测试结果"不可直接视为干净提交环境下的可复现证据"。

**执行**（严格不改原工作区、不带入用户 0076 未提交修改）：
- 从 `4f0a254` 创建独立 git worktree：`D:\AI\nuotao-clean-verify`（**仓库外 D 盘**，detached HEAD，`git status` = 0 项未提交改动 = 干净检出）。
- 原工作区（E 盘）**未被触碰**，用户 0076 迁移仍为 ` M` 未暂存。
- worktree 内创建**隔离 venv**（不碰 E 盘 venv），`pip install -e ".[dev]" pytest ruff`（装 pyproject 声明依赖 + 测试工具）。
- 干净环境缺 `JWT_SECRET_KEY`（app.core.security 启动必需，从 .env 读取）；worktree 未带入 .env，故设**合成测试令牌**环境变量 `JWT_SECRET_KEY`（非复制用户敏感 .env 值）供测试启动。
- **关键发现**: F-3 测试文件 `test_selection_batch_service.py` 是 **untracked 未提交文件**，worktree `4f0a254` 只检出已提交文件 → 干净树里无此测试。为完成 F-3 13 项复现，**仅复制该测试文件**进 worktree（**不带入用户 0076 迁移修改**）。

**结果（干净 worktree 45 项，原始 JUnit XML 存档 `docs/_audit/F3_R1_CLEAN_WORKTREE_JUNIT.xml`）**：

| 测试文件 | tests | failures |
|---|---|---|
| test_selection_batch_service.py（F-3） | 13 | 0 |
| test_product_candidate_m513.py（M513） | 16 | 0 |
| test_p0_2_5a_one_product_pipeline.py（P0-2.5A） | 10 | 0 |
| test_p0_2_5b_s10_listing_build_fix.py（F-1） | 6 | 0 |
| **合计** | **45** | **0** |

**P0-1⑥ 实际加载的 Migration 0076 路径及 SHA256（证明用已提交版，非用户未提交修改）**：

| 版本 | 路径 | SHA256 |
|---|---|---|
| 干净 worktree（已提交版，测试实际加载） | `D:\AI\nuotao-clean-verify\backend\alembic\versions\0076_first_batch_20_products.py` | `53CF5CACA250397B4448B9B15567120122863814D5CAB8C93846A596A3C3C07B` |
| E 盘用户未提交修改版（**未被 worktree 使用**） | `E:\AI\nuotao-ai-os\backend\alembic\versions\0076_first_batch_20_products.py` | `5984411C0ADDD291972322EBE9D8194C8B078137FAC9F470A24FC26D957EC8C6` |

两者 SHA256 **不同** → 干净 worktree 加载的是**已提交版** 0076，用户未提交修改**未影响**可复现验证结果。**结论：F-3 修复在干净提交环境下完全可复现，45 项全绿。**

### 7.2 任务二：conftest 钩子健壮性代码审查（P0-2）— 已完成

ChatGPT 要求确认三点。逐项：

**① __spec__ / __package__ / 父子模块关系**：通过 `importlib.util.spec_from_file_location(_MIGRATION_ALIAS, _MIGRATION_PATH)` 加载，`module_from_spec` 正确设置 `__spec__`（含 origin 指向真实文件路径）与 `__name__=_0076_first_batch_20_products`。迁移文件是**独立数据模块**（PRODUCTS 常量，无相对导入/无子模块），故 `__package__` 为 None 属正常（Python 顶层模块无包），不影响 PRODUCTS 数据访问。父子关系：合成 `alembic.versions` package（`__path__=[]`）挂到真实 alembic（`_REAL_ALEMBIC.versions = _versions_pkg`），别名模块作为其属性 `_versions_pkg._0076_first_batch_20_products` 暴露，`from alembic.versions import _0076...` 经 `sys.modules` 解析。

**② 是否覆盖第三方已注册的 alembic.versions**：`_versions_pkg = sys.modules.get("alembic.versions")` 先探测；**仅当 `None`（不存在）时才创建合成包**。若已安装 alembic 或其它库已注册 `alembic.versions`，则**复用现有对象**，不覆盖。已安装 alembic 实测**不含** `versions` 子模块（`import alembic.versions` → ModuleNotFoundError），故实际走创建分支，不冲突。别名键 `_0076_first_batch_20_products` 为本项目专用，不与第三方键冲突。

**③ try/except 是否吞掉真实导入错误**：**检查点③成立，已修复**。原代码 `except Exception: pass` 会静默吞掉迁移文件真实导入错误（环境不完整时测试表现不明确）。已改为 `logger.warning(...)` 记录钩子 setup 失败及异常详情（commit `777e653`）——既保持收集不硬失败，又让环境问题**显式可见**而非伪装成正常初始化。这符合"测试基础设施可提供兼容性处理，但不能把环境初始化失败伪装成正常初始化"。改后 ruff `All checks passed!` + E 盘 45 项仍全绿（`45 passed`）。

### 7.3 R1 提交链

| commit | 内容 |
|---|---|
| `4f0a254` | F-3 首轮修复（conftest import 钩子 +41 行 + 审计文档） |
| `777e653` | R1 健壮性修复③（`pass` → `logger.warning`，+10/-2 行） |

分支 `p0-2-5b-f3-test-collection-fix`，基线 `7f826f2`，HEAD `777e653`。严格 NON-PRODUCTION，未合并 main、未部署、未连生产、未碰 F-1/F-2、未碰用户 0076 迁移（保持 ` M` 未暂存）。
