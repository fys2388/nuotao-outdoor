# M2.5.5 B2B 询盘通知 Subject 头注入防护 — 验收报告

| 项 | 值 |
|---|---|
| 任务 | B2B 公开询盘表单 → 内部通知邮件的 **SMTP Subject 头注入防护** |
| 分支 | `feature/b2c-b2b-leadgen-01` |
| 状态 | **VERIFIED**（本地已提交 + 测试全绿）；**未 push / 未合 main / 未部署**（均待 Owner 单独授权） |
| 测试时间 | 2026-12-01 (GMT+8) |
| 遵循原则 | 仅本地开发与验证；未触生产、未连生产库、未部署、未推送远程 |

---

## 1. 执行内容

### 1.1 安全缺陷（根因）

`backend/app/services/b2b_lead_notification.py` 的 `notify_new_lead()` 将**访客可控字段** `lead.company_name` 直接内插到邮件 **Subject** 头：

```python
subject = f"[B2B Lead] New enquiry {lead.reference_number} - {lead.company_name}"
```

公开询盘表单的 `company_name` 由匿名访客提交。SMTP 头（Subject/To/Cc/Bcc）禁止包含 CR/LF/NUL/Tab 等控制字符；若 `company_name` 含 `\r\n`，攻击者可**注入额外 SMTP 头**（如注入 `Bcc:` 将询盘内容密送至外部地址，或伪造头）。这违反 AGENTS.md §4「数据安全 / 对外发送前检查是否含 PII」与 OWASP 对注入类风险的基线要求。

### 1.2 修复

新增 `_sanitize_subject_field(value, max_len=_SUBJECT_MAX_LEN)`，仅对**邮件头副本**做净化，**不改动入库的 `lead.company_name`**（DB 值保持原样）：

- 移除 ASCII 控制字符（C0：`\r` `\n` `\0` `\t` 及其它 `< 0x20` / `0x7f`）；
- 移除 Unicode C1 控制字符（U+0080–U+009F）；
- **保留合法非 ASCII / Unicode 公司名**（只删控制字符，不删字母/重音/非 ASCII 文本）；
- 施加最大长度上限（`_SUBJECT_MAX_LEN = 120`）使 Subject 有界；
- 不变更任何下游 `send_email` 调用契约。

### 1.3 附带 lint 修复（同文件，过 pre-commit 门禁所需）

提交时仓库自身 pre-commit 的 `ruff` 钩子（`backend/ruff.toml` 显式启用 `TCH` = flake8-type-checking）阻断：同文件存在两处既有 `TCH002/TC003` 违规（`UUID` / `AsyncSession` 应移入 `TYPE_CHECKING` 块）。两者均仅用于类型注解，且文件已有 `from __future__ import annotations`，移入 `TYPE_CHECKING` 运行时零影响。为通过仓库门禁（不使用 `--no-verify`）一并修复，**如实登记**。

### 1.4 附带基础设施修复（独立 commit）

`backend/app/core/rate_limit.py` 对 `starlette.config.Config._read_file` 的 monkeypatch 签名为 `(self, env_file)`，而 starlette 1.6（经 slowapi 调用）已改为 `_read_file(env_file, encoding)`，导致共享 `tests/conftest.py` 顶层 import 崩溃（`TypeError: takes 2 positional arguments but 3 were given`），**整个后端测试套件无法收集**。本分支早于 `main` 上的修复（`72a47f2`）分叉，故移植该**最小兼容修复**（`*args/**kwargs` 委托回原始 `_read_file`，缺 `encoding` 时补 `utf-8`，保持 dict 返回契约）。限流行为零变更。此修复仅为本任务的「验证」步骤扫清障碍，非本任务范围扩张。

---

## 2. 证据

### 2.1 回归测试（新增）

`backend/tests/test_b2b_lead_notification_subject_security.py` — 独立可运行（无需共享 conftest / 真实 DB），构造 fake lead + fake db + stub email/event service，仅观测 Subject 头：

- 断言含 `\r\n` / `\t` / `\0` 等 C0、以及 C1 控制字符的 `company_name`，其控制字符**不出现在 Subject**（头注入被阻断）；
- 断言合法非 ASCII / Unicode 公司名（重音、CJK 等）**保留**（只净化控制字符）；
- 断言入库的 `lead.company_name` **未被修改**（净化只作用于头副本）；
- 断言正常公司名的 Subject 结构保持不变。

**结果：1 passed**（`pytest tests/test_b2b_lead_notification_subject_security.py`，conftest 隔离与正常加载两种方式均通过）。

### 2.2 全套通知测试

```
pytest tests/test_b2b_lead_notification_subject_security.py tests/test_b2b_lead_notification.py
→ .........  [100%]   （9 passed）
```

`test_b2b_lead_notification.py` 的 8 项既有测试（成功发送不外泄 PII、无收件人优雅跳过、发送失败记 `b2b_lead.notification_failed` 可重试事件等）在修复后**全部保持通过**——证明净化未破坏既有通知语义。

### 2.3 pre-commit 门禁

两个 commit 均通过全部钩子（**未使用 `--no-verify`**）：
`gitleaks` ✅ / `detect-secrets` ✅ / `refuse .env files` ✅ / `ruff` ✅ / `ruff-format` ✅。

### 2.4 Git 提交

| Commit | 说明 |
|---|---|
| `159709ea58e65ae529569e84a56b12ca5d5e334e` | `fix(b2b-lead): sanitize Subject company_name against SMTP header injection`（含 §1.3 的 TYPE_CHECKING lint 修复） |
| `d53a649e919ef278a0909ba501468c7e10ff906b` | `fix(rate-limit): port starlette 1.6 _read_file signature compat to unblock test suite` |

分支 `feature/b2c-b2b-leadgen-01`；**两个 commit 仅在本地，未 push**。

---

## 3. 标记说明

- **VERIFIED**：修复代码已本地提交，回归测试 + 既有通知测试全绿，pre-commit 门禁全过。
- **未 DEPLOYED**：未部署到任何环境（生产/隔离），属需单独授权动作。
- **未 push**：两个 commit 仅在本地分支，未推送远程（push 需 Owner 单独书面批准）。
- **未合并 main**：未发起/合并 PR。

---

## 4. 红线遵守确认

| 红线 | 遵守 |
|---|---|
| 不连接/注入生产数据库 | ✅ 全程未连生产库；测试用 fake/stub，无真实数据 |
| 不部署 | ✅ 未执行任何部署 |
| 不修改 WooCommerce | ✅ 未触碰 WC |
| 不合并 main（除非批准） | ✅ 未合并、未发 PR |
| 不 push（除非批准） | ✅ 未推送远程 |
| 不用 `git add .` | ✅ 逐文件显式 `git add <path>` |
| 不使用 `--no-verify` 绕过门禁 | ✅ 通过修复 lint 使钩子正常通过 |
| 不把 skip/权限不足记为通过 | ✅ 测试为真实断言，非 skip |
| 不外泄 PII / 密钥 | ✅ 报告不含 PII、密钥、生产日志明文 |

---

## 5. 待 Owner 决策

1. 是否 **push** `feature/b2c-b2b-leadgen-01` 到 origin？
2. 是否发起 **PR**（合入 main 需 Owner 批准 + 评审）？
3. 下一个 B2C/B2B 开发/设计/营销工作包指令。

> 本报告仅声明「本地已验证」，不自行宣布生产就绪或关闭任何 Owner 验收项。
