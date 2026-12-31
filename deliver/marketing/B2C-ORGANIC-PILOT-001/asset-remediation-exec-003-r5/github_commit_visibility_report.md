# R5-B GitHub 历史对象可见性报告 — e730caa6

- 日期：2026-12-31
- 授权：READ-ONLY（R5-B）
- 对象 commit：`e730caa66045df439f54e31a1cf6135643e26469`（R3 提交，已从 main 历史移除，但对象仍可达）

## 1. 仓库属性

| 项 | 值 | 来源 |
|---|---|---|
| 仓库 | `fys2388/nuotao-outdoor` | — |
| private | **false** | `gh api repos/... --jq '.private'` |
| visibility | **public** | 同上 |
| fork | false | 同上 |
| forks_count | **0** | 同上 |
| stargazers_count | 0 | 同上 |

## 2. 该 commit 的访问情况

| 方式 | 结果 | 说明 |
|---|---|---|
| 已认证 API（gh api） | **200**，files=18 | 对象可访问，文件列表完整 |
| 匿名 API（未认证 curl） | **403** | **不是拒绝访问**，而是 `X-RateLimit-Remaining: 0`（IP 限流，60/h 已耗尽） |
| 匿名 raw 文件 | **200**，size=308720 | `raw.githubusercontent.com/.../e730caa6/.../pdp_2864_snapshot_r1.html` 可直接下载 |
| 匿名 commit 页面 | **200** | `github.com/.../commit/e730caa6` 可打开，标题为 "docs(marketing): MH1 EXEC-003-R3 交付物..." |

**结论：该 commit 及其中的快照文件对匿名访问者公开可读。**

## 3. 远程 refs

| 检查 | 结果 |
|---|---|
| 远程 refs 中含 `e730caa6` | **0 个** |
| `git ls-remote origin` 总引用数 | 含 160 个 `refs/pull/*` |
| `refs/pull/153/head` | 指向 `e254577d`（R3 修复提交，已无快照） |
| 本地 `git cat-file -t e730caa6` | commit（对象仍在本地对象库） |
| 本地 `git merge-base --is-ancestor e730caa6 HEAD` | exit=1（**不可达**，不在 main 历史中） |

## 4. Fork 与缓存

- forks_count = **0**，无 fork 副本。
- 该 commit 不在任何远程 ref 的祖先链上，但 GitHub 对象库仍保留（API 可达）。
- 无法验证第三方缓存（CDN/搜索引擎）是否已抓取该页面。

## 5. 旧 HTML 中除 5 个客户端标识符外是否有其他敏感信息

对 `e730caa6:.../pdp_2864_snapshot_r1.html`（308720 字节）正则扫描：

| 模式 | 命中数 |
|---|---|
| `pk_live_*` | **4**（Stripe publishable key） |
| `sk_live_*` | 0 |
| `pk_test_*` | 0 |
| `client_key` | **1**（Brevo 浏览器端 tracker key） |
| `Bearer <token>` | 0 |
| `eyJ...`（JWT） | 0 |
| 邮箱 | 0 |
| 长 base64（40+ 字符） | 105 处，均为 HTML/CSS 的 `content` 类名等，非密钥 |

**结论：旧快照中除 4 个 Stripe publishable key 和 1 个 Brevo client_key 外，未发现其他敏感信息。** 两者均为客户端公开标识符（设计上随页面下发到浏览器），不是服务端秘密。

## 6. 对历史清理的建议（不执行）

按 R5-B 指令："若仅包含 Stripe publishable key 和 Brevo 浏览器端 client_key，不得将其列为必须历史清理的安全秘密。"

**因此：不将 e730caa6 列为必须清理的安全秘密，不申请 GC，不重写历史。**

可选：如 Owner 希望彻底消除该快照的公开副本，可另行授权后处理（本轮不执行）。
