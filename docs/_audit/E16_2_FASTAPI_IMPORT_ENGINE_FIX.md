# E-16.2 FastAPI 导入期数据库引擎初始化修复 · 审计文档

> 任务编号：E-16.2 · FastAPI Import-Time Database Engine Initialization Fix
> 上游：E-16.1 终审 `VERIFIED — PARTIAL / BLOCKED`（T3 阻塞）后授权启动，方案 A
> 分支：`fix/e16-2-feishu-lazy-session`（从 `3aea364`，含 E-16.1 测试）· 性质：严格非生产
> 执行日期：2026-11-29

---

## 1. 任务背景

E-16.1 回归防护（commit `3aea364`）检出 T3 缺陷：`import app.main` 在导入期真实创建数据库引擎。
ChatGPT 终审确认缺陷成立，授权 E-16.2 采用**方案 A**（从业务入口 feishu.py 消除模块级引擎依赖），
明确不采用方案 B（改 `database.py` 的 `__getattr__` 语义）。

## 2. 缺陷根因（修复前）

```
import app.main
  └─ app/main.py:28              from app.api.v1.router import api_router
       └─ app/api/v1/router.py:5 from app.api.v1.endpoints import (... feishu ...)
            └─ router.py:51/192  feishu / api_router.include_router(feishu.router)
                 └─ app/api/v1/endpoints/feishu.py:20
                       from app.core.database import async_session_factory, get_db
                          └─ core/database.py:80 __getattr__("async_session_factory")
                               └─ :65 _get_session_factory() → async_sessionmaker(_get_engine())
                                    └─ :54 create_async_engine(...)  ← 导入期建引擎
```

E-16 懒加载仅覆盖直接属性访问，未覆盖 `from module import name` 语法（from-import 同样触发
`__getattr__`），故 `import app.main` 仍在导入期建引擎。

## 3. 修复方案 A（已实施）

仅改 `backend/app/api/v1/endpoints/feishu.py`，2 处最小改动：
1. **模块顶部 import**（line 20）：`from app.core.database import async_session_factory, get_db`
   → `from app.core.database import get_db`（移除 `async_session_factory`）。
2. **`_execute_suggestion_async` 函数内**（原 line 100）：在使用点前加
   `from app.core.database import async_session_factory` 延迟获取。该函数由
   `asyncio.create_task` 在回调处理时启动（运行时），非导入期执行。

**未改动**：`database.py` 业务实现/懒加载语义、`0076` 迁移/定价规则、Redis 诊断 workflow、
`main.py`、`get_db` FastAPI Dependency 注入路径、原有 Session 生命周期/事务边界/异常处理/业务行为。
`get_db` 保持原样用于 `feishu_card_callback` / `trigger_product_test` 的 `Depends(get_db)` 注入。

## 4. 修复前后数据库依赖调用链

| | 修复前 | 修复后 |
|---|---|---|
| 模块顶部 | `import async_session_factory, get_db`（触发建引擎） | 仅 `import get_db`（不触发） |
| `_execute_suggestion_async` | 用模块级 factory | 函数内延迟 `import async_session_factory` |
| `get_db` 注入 | `Depends(get_db)`（回调/trigger 端点） | 不变 `Depends(get_db)` |
| 导入期引擎创建 | 是（T3 红） | **否（T3 绿）** |

## 5. 修改文件完整清单

| 文件 | 变更 | 原因 |
|---|---|---|
| `backend/app/api/v1/endpoints/feishu.py` | 修改（2 处，见 diff） | 方案 A：消除模块级 factory 导入 |
| `backend/tests/test_e16_2_feishu_lazy_session.py` | 新增（T5/T6/T3-integrity 补充回归） | 防回归 + 业务兼容/导入顺序验证 |

E-16.1 测试 `backend/tests/test_e16_import_side_effect_guard.py`（T1–T4）**保留未改**，作为缺陷发现与回归防护证据。

## 6. T1–T7 实际测试命令与结果

命令（backend venv，Python 3.12.10 / sqlalchemy 2.0.51 / pytest 9.1.1 / ruff 0.16.2）：
```
$env:PYTHONPATH = "backend"
backend/.venv/Scripts/python.exe -m pytest `
  .tmp_e161/test_e16_import_side_effect_guard.py `
  .tmp_e162/test_e16_2_feishu_lazy_session.py -v
```
结果：`collected 8 items` → **8 passed**（含 T1–T6 全覆盖，T3 双重验证）：

| 编号 | 验收项 | 结果 |
|---|---|---|
| T1 | models 导入引擎创建=0 | PASSED |
| T2 | database 导入引擎创建=0 | PASSED |
| T3 | FastAPI 入口导入引擎创建=0 | PASSED（+ T3-integrity 全链验证） |
| T4 | 检测器有效性 | PASSED |
| T5 | Feishu 业务兼容 | PASSED（+ 运行时 factory 延迟获取验证） |
| T6 | 导入顺序稳定性（独立子进程） | PASSED（A/B/C 三种导入顺序） |
| T7 | 代码质量 Ruff | 见第 7 节 |

**T3 非"仅删一行 import"**：`test_t3_integrity_whole_app_main_import_no_engine` 通过探针
monkeypatch `create_async_engine` 为调用即 raise，证明**整个 `import app.main` 过程无任何
`create_async_engine()` 调用**。

## 7. Ruff 检查结果

`backend/.venv/Scripts/python.exe -m ruff check app/api/v1/endpoints/feishu.py`（cwd=backend，
加载项目 `backend/ruff.toml`）。apples-to-apples 对比基线 `c4e9a1d` 与修复版：**concise 格式下
两者规则发现完全一致（均 0 项 finding）**，修复未引入任何新告警。（verbose 格式曾显示的
RUF002 全角标点告警属既有中文 docstring，非本次改动引入，且非项目配置下的实际 concise finding。）

## 8. 三项特别检查（ChatGPT E-16.2 验收要求）

1. **`app.main` 导入后其他间接建池路径**：全树梳理 `async_session_factory` 使用点，非 feishu 的
   其他 endpoint/service（`listing_publish.py:254` 等）均为**函数内延迟导入**，非模块级，非导入期
   建引擎来源。`app.main` 导入链中仅 feishu.py:20 为模块级导入，已修复。
2. **其他 API endpoint 模块级 factory 导入**：`backend/app/api/` 全树仅 feishu.py:20 为模块级
   （已修）；`listing_publish.py:254` 在函数内（合规）。
3. **OpenAPI 路由注册/启动/shutdown 生命周期**：`main.py` 使用 `lifespan`（asynccontextmanager），
   本次未改动 `main.py`；`router.py:192 api_router.include_router(feishu.router)` 路由注册正常
   （T5 验证 `feishu.router` 存在且 app.main 导入成功）。启动/shutdown 生命周期未受影响。

## 9. SHA256（交付文件）

| 文件 | SHA256 |
|---|---|
| `backend/app/api/v1/endpoints/feishu.py`（修复版） | 见交付报告（commit 内容哈希） |
| `backend/tests/test_e16_2_feishu_lazy_session.py` | 见交付报告（commit 内容哈希） |

## 10. 生产隔离声明

- 未连生产（含试连接/身份探测/SQL 探测）；测试探针 URL 仅 settings 输入，永不连接；运行时验证用
  in-memory sqlite，无真实连接。
- 未执行生产 SQL/DDL/DML/GRANT/REVOKE、未执行生产 Alembic migration、未建/改生产角色。
- 未改 `database.py` 底层懒加载语义、未改 `0076` 定价规则及冻结文件、未改 Redis 诊断 workflow。
- 未合并 main、未部署、未发布、未自行扩大业务重构范围。
- 未修改既有分支 `fix/e16-alembic-import-lazy-engine @ c4e9a1d` / `test/e16-import-side-effect-guard
  @ 3aea364`（新分支 `fix/e16-2-feishu-lazy-session` 从 3aea364 建，E-16.1 测试保留）或任何既有工作区改动。

## 11. 未解决问题

无未解决的阻塞问题。E-16.2 修复已通过 T1–T7 全量回归。等待 Owner 终审，**不自行宣布 E-16.1 或
E-16.2 整体验收通过**。

---

*本文档为 E-16.2 修复审计记录 · 严格非生产 · 交付上游终审*
