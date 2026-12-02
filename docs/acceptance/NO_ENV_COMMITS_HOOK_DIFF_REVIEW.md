# no-env-commits hook — Commit 30fb717 Diff Review

- **审查对象**：commit `30fb7179e9ff9ade1209d1b3747ba97992bd19fa`
- **审查文件**：`scripts/security/check_no_env_in_commit.py`
- **审查角色**：独立审查者（未参与该修改）
- **审查日期**：2026-12-03
- **审查性质**：纯只读审查（未修改任何 hook / 配置 / git 历史）

---

## 1. Diff 概览

```
commit 30fb7179e9ff9ade1209d1b3747ba97992bd19fa
scripts/security/check_no_env_in_commit.py | 107 +++++++++++++++++++++++++++++
1 file changed, 107 insertions(+)
```

> **重要事实核查**：`git show 30fb717 --stat` 显示该文件在本次 commit 中是**全新新增（new file mode）**，而非对既有文件的局部修改。也就是说，当前脚本的全部 107 行（含豁免逻辑）都是随此 commit 进入仓库的。commit message 用「修复误拦」的口径描述，但 git 层面这是该 hook 脚本首次入库。这不影响安全性判断（逻辑本身经实测正确），但审查者如实记录此差异，供 owner 知悉历史形态。

## 2. 逐处改动审查

### 2.1 新增常量 `DOC_TEXT_EXEMPT_SUFFIX`（第 30–36 行）

```python
DOC_TEXT_EXEMPT_SUFFIX = (".md", ".mdx", ".rst", ".adoc")
```

- **意图**：声明「纯文本文档格式」白名单，使其跳过基于文件名的 `DENY_NAME_GLOBS` 启发式检查。
- **影响分析**：仅 4 个后缀，全部是**纯文本标记语言**（Markdown / MDX / reStructuredText / AsciiDoc）。刻意**未**纳入 `.txt` / `.json` / `.yaml` / `.yml` / `.ini` / `.env` / `.pem` / `.key` 等真实凭据可能栖身的类型。
- **判断**：范围精确、最小。✅

### 2.2 `_matches_name()` 开头插入提前返回（第 58–62 行）

```python
if name.lower().endswith(DOC_TEXT_EXEMPT_SUFFIX):
    return False
```

- **意图**：文档格式在进入 `DENY_NAME_GLOBS` 的 fnmatch 循环前直接返回「不匹配」，从而放行含 `credential`/`secret` 字样的 `.md` 等文档。
- **作用域分析（关键）**：此提前返回**仅影响 `_matches_name()`**，即仅影响 `DENY_NAME_GLOBS` 这一组「文件名启发式」规则。它**位于 `main()` 中 `.env` 专属检查之后**，因此：
  - `.env` 拦截依赖的是 `DENY_EXACT`（精确集合）+ `DENY_SUFFIX`（`endswith(".env")`），两者都在 `main()` 里独立判断，**完全不经过 `_matches_name()`** → 本次改动**未削弱 `.env` 拦截**。✅（实测见测试矩阵）
  - `ALLOW_EXACT`（`.env.example` 等模板）判断也在 `_matches_name()` 之前 → 模板放行行为不变。✅
- **大小写处理**：`name.lower().endswith(...)` 与 `DENY_NAME_GLOBS` 循环里同样 `lower()` 比较，风格一致，无大小写绕过。✅
- **判断**：改动精确作用于单一检查路径，最小必要。✅

### 2.3 注释（第 30–35、58–60 行）

解释「为什么文档格式要跳过文件名启发式，内容安全仍由 gitleaks + detect-secrets 把关」。符合 AGENTS.md「注释解释为什么」要求。✅

## 3. 最小必要性与替代方案

- **问题根因**：`DENY_NAME_GLOBS` 含 `*credential*`（纯文件名匹配），会误拦 `HISTORICAL_CREDENTIAL_CLOSURE_MATRIX.md` 这类内容安全的验收文档。
- **候选方案对比**：
  1. 从 `DENY_NAME_GLOBS` 删除 `*credential*` → ❌ 会漏掉 `credentials.txt`、`server_credentials.txt` 等真实凭据文件，削弱拦截。
  2. 改 `*credential*` 为 `*credential*.txt` 等更窄 glob → 可行但需逐条改，且会遗漏无扩展名的 `credentials` 文件。
  3. **采用文档格式豁免（本方案）** → ✅ 保留全部文件名启发式强度，仅对内容天然安全、且仍受内容扫描覆盖的纯文本文档网开一面。
- **判断**：本方案在「保留拦截能力」与「停止误伤」之间取得最佳平衡，是最小且合理的修复。✅

## 4. 结论

| 维度 | 判断 |
|---|---|
| 改动范围 | 仅 1 个 hook 脚本，未触碰 pre-commit 配置 / gitleaks / detect-secrets（`git show --name-only` 证实） |
| 豁免范围 | 精确、最小（4 个纯文本文档格式） |
| `.env` 拦截 | **不受影响**（`.env` 检查独立于 `_matches_name`，实测仍拦截） |
| 真实凭据文件拦截 | **未削弱**（实测 `*.key`/`*.pem`/`credentials.txt`/`id_rsa` 等仍全部拦截） |
| 内容扫描 | 未绕过（gitleaks/detect-secrets 仍启用，且扫描 staged diff 不区分文件类型） |

**总体结论：改动安全、精确、最小 —— PASS。**

（唯一需 owner 知悉的非安全性事实：git 层面该文件是 new file，见 §1。）