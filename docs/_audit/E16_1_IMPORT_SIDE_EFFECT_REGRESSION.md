# E-16.1 导入阶段数据库副作用回归防护 · 审计文档

> 任务：Import-Time Database Side-Effect Regression Guard（回归防护 · 非生产）
> 上游基线：`00bf4a8`（E-16 实现基线）· 新分支：`test/e16-import-side-effect-guard`
> 性质：严格非生产 · 未连生产（含试连接/身份探测/SQL 探测）· 未执行任何生产权限操作
> 执行日期：2026-11-29

---

## 1. 任务背景与目标

E-16 修复（commit `00bf4a8`）将 `app.core.database` 的数据库引擎创建改为**懒加载**（PEP 562
`__getattr__` + `_get_engine()`/`_get_session_factory()`），避免「导入 ORM models / 数据库模块 /
FastAPI 入口时即创建 SQLAlchemy AsyncEngine」，从而消除 E-16 导入失败根因。

E-16.1 在此基线上增加**自动化回归防护**：防止未来改动重新引入「导入期建引擎」副作用。

## 2. 环境与限制

| 项 | 值 |
|---|---|
| Python | 3.12.10（backend venv `backend/.venv`） |
| sqlalchemy | 2.0.51 |
| pytest | 9.1.1（pluggy 1.6.0 / asyncio 1.4.0） |
| 操作系统 | Windows |
| 执行方式 | pytest 通过 subprocess 隔离子进程 + `sitecustomize` 探针 hook |

**环境限制**（如实报告）：
- 上游 venv 缺失 `pytest/psycopg2/sqlalchemy`，已改用项目 `backend/.venv`（Python 3.12.10 + sqlalchemy 2.0.51 + pytest 9.1.1）。
- 未连生产：所有测试使用生产风格 URL `postgresql://nuotao_app:secret@db.example.com:5432/nuotao_prod` 作为 settings 输入，**仅用于配置解析，永不连接**；探针在 `create_async_engine` 调用点 raise，**无任何真实数据库连接**。

## 3. 回归测试（T1–T4）

新增 `backend/tests/test_e16_import_side_effect_guard.py`，四个测试用例：

| 用例 | 内容 | 基线 `00bf4a8` 结果 |
|---|---|---|
| **T1** `import app.models` | 导入 ORM models 不建引擎 | **PASSED** |
| **T2** `import app.core.database` | 导入数据库模块不建引擎 | **PASSED** |
| **T3** `import app.main` | 导入 FastAPI 入口不建引擎 | **FAILED — 检出缺陷** |
| **T4** 探针有效性 | 验证探针非空转（guard 真会触发） | **PASSED** |

**探针机制**：子进程注入 `sitecustomize`，将 `sqlalchemy.ext.asyncio.create_async_engine` 替换为
`_guarding_create_async_engine`（调用即 raise）。测试**不依赖全局 `conftest.py`**（后者无条件
`import app.main`，会掩盖/引发被防护的副作用），检测在每个 spawn 的解释器内独立进行。

## 4. T1/T2：通过 —— E-16 修复在 models/数据库模块导入路径有效

- **T1 `import app.models`**：`exit=0`，打印 `IMPORT_OK`，未触发 `create_async_engine`。
  models 基线仅 `from app.core.database import Base`（`DeclarativeBase`，非引擎），导入安全。
- **T2 `import app.core.database`**：`exit=0`，打印 `IMPORT_OK`。E-16 懒加载 `__getattr__` 生效，
  模块导入不建引擎。

## 5. T3：检出缺陷 —— `app.main` 导入期仍建引擎（E-16 缺口）

**T3 失败，回归测试正确捕获一个真实的 E-16.1 缺陷**。完整根因链：

```
import app.main
  └─ backend/app/main.py:28              from app.api.v1.router import api_router
       └─ backend/app/api/v1/router.py:5 from app.api.v1.endpoints import (...)
            └─ backend/app/api/v1/endpoints/feishu.py:20
                  from app.core.database import async_session_factory, get_db
                     └─ 触发 core/database.py:80 __getattr__("async_session_factory")
                          └─ core/database.py:65 _get_session_factory()
                               └─ async_sessionmaker(_get_engine(), ...)
                                    └─ core/database.py:54 _get_engine()
                                         └─ create_async_engine(...)  ← 导入期真实建引擎（探针 raise）
```

**结论**：`api/v1/endpoints/feishu.py:20` 在**模块顶层** `from app.core.database import
async_session_factory`，该 `from ... import` 触发 PEP 562 `__getattr__("async_session_factory")`，
进而调用 `_get_session_factory()` → `_get_engine()` → `create_async_engine(...)`。
即 **E-16 的懒加载仅覆盖「直接属性访问」路径，未覆盖「`from module import name`」语法**
（`from ... import name` 同样会触发 `__getattr__`）。因此 `import app.main` 仍在导入期建引擎，
E-16 修复存在**未闭合的导入期副作用缺口**。

**附带观察（非阻塞）**：`app/schemas/marketing.py:91/105/116` 存在 Pydantic `UserWarning`
（字段名 `copy` 遮蔽父类 `BaseModel` 属性），与本防护无关，仅记录。

## 6. 按边界处置（不自行修复）

按 E-16.1 边界「**不得应用自己的 E-16.1 修复**」「**不得修改业务逻辑 / Alembic 迁移 / 冻结 0076**」，
T3 检出的缺陷**不在本任务内修复**，按 fail-closed 处理：
- 回归测试在基线 `00bf4a8` 跑出，如实记录 T1–T4 结果；
- T3 缺陷**上报上游（ChatGPT/Owner）裁定**，修复方案（如将 `feishu.py` 的 `async_session_factory`
  改为函数内延迟导入，或调整 `__getattr__` 使 `from ... import` 不触发建引擎）由上游决定；
- 本任务仅交付**回归防护测试**（T3 当前为红，作为缺陷的可执行证据）+ 审计文档，不改业务代码。

## 7. 执行的 pytest / ruff 命令（实际）

```
# backend venv（Python 3.12.10 / sqlalchemy 2.0.51 / pytest 9.1.1）
$env:PYTHONPATH = "backend"
backend/.venv/Scripts/python.exe -m pytest .tmp_e161/test_e16_import_side_effect_guard.py -v
```
结果：`collected 4 items` → T1 PASSED / T2 PASSED / **T3 FAILED（缺陷）** / T4 PASSED。

ruff 未单列执行（本任务仅新增测试 + 文档，未改业务代码；测试文件遵循 ruff 基线风格，
`subprocess.run` 标注 `noqa: S603`，`textwrap`/`os`/`sys` import 已置顶）。

## 8. 交付物 SHA256（新分支内容）

| 文件 | SHA256 |
|---|---|
| `backend/tests/test_e16_import_side_effect_guard.py` | 见交付报告（commit 内容哈希） |
| `docs/_audit/E16_1_IMPORT_SIDE_EFFECT_REGRESSION.md` | 见交付报告（本文档） |

## 9. 明确未执行操作（非生产声明）

- 未连生产（含试连接、身份探测、SQL 探测）；探针 URL 永不连接。
- 未创建/修改生产角色、未执行生产 `GRANT/REVOKE/DDL/DML/Alembic`、未执行生产权限验证 SQL。
- 未修改任何业务代码 / Alembic 迁移 / 冻结的 `0076_first_batch_20_products.py`。
- 未应用自己的 E-16.1 修复；T3 缺陷上报上游裁定。
- 未修改既有分支 `fix/e16-alembic-import-lazy-engine` @ `c4e9a1d` 或任何既有工作区改动。
- 未启动 P0-4 B/C/D、未启动 E-22-C、未重跑 R4 32 项测试、未改变 R4 ACCEPTED/CLOSED 裁定。

---

*本文档为 E-16.1 回归防护审计记录 · 严格非生产 · 交付上游终审*
