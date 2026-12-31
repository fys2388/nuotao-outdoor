# R5-B 历史清理建议（history_cleanup_recommendation）

- 日期：2026-12-31
- 授权：READ-ONLY（R5-B）。**本轮未执行任何清理动作。**

## 1. 结论

**不建议对 `e730caa6` 做历史清理（Git 重写 / GC）。**

理由：该 commit 中的快照文件仅含 4 个 Stripe publishable key（`pk_live_*`）与 1 个 Brevo 浏览器端 `client_key`。按 R5-B 指令："若仅包含 Stripe publishable key 和 Brevo 浏览器端 client_key，不得将其列为必须历史清理的安全秘密。"

- Stripe publishable key 设计上随页面下发到浏览器，本身不构成秘密。
- Brevo client_key 为 JavaScript Tracker 的客户端初始化 key，同样随页面公开。
- 两者都不是服务端秘密（服务端秘密为 `sk_live_*`、SMTP 密码等），无轮换必要。

## 2. 该 commit 的当前状态

| 项 | 状态 |
|---|---|
| 是否在 main 历史 | 否（`merge-base --is-ancestor` exit=1） |
| 是否有远程 ref 指向 | 否（`git ls-remote` 0 命中） |
| 本地对象库是否仍存在 | 是（`git cat-file -t` = commit） |
| GitHub 对象库是否仍可访问 | 是（API 200，files=18；匿名 raw 200） |
| Fork 数量 | 0 |

## 3. 可选动作（需 Owner 另行授权，本轮不做）

1. 如希望彻底消除该快照的公开副本：联系 GitHub Support 申请对象 GC，或执行历史重写后强推。**注意：这会改变所有 commit hash，影响 CI/部署/协作，成本高、风险大。**
2. 若 Owner 认为无需处理：保持现状即可，该快照不含服务端秘密。

## 4. 与"213 条历史发现"的关系

`e730caa6` 的 5 条发现属于 213 条中的一部分（PUBLIC_CLIENT_IDENTIFIER 类）。213 条中的 **ACTIVE_SECRET 与 UNKNOWN 类**（见 `security_triage_report.md`）才是需要优先处理的，它们分布在 `execute5_*.py`、`hetzner_api_rescue.py`、`fix_ssh_in_rescue_final.py`、`infra/import_dashboard.sh` 等历史文件中。

**这些 ACTIVE_SECRET 的处理（轮换/撤销）不依赖历史清理，且优先级远高于清理 `e730caa6`。**
