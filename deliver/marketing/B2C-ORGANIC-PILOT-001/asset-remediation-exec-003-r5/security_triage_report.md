# R5-A Security Triage Report — Gitleaks 213 Findings

- 日期：2026-12-31
- 授权：READ-ONLY + SECURITY TRIAGE（R5-A）
- 扫描对象：本地克隆完整 Git 历史（1029 commits / 304.96 MB）
- 工具：gitleaks（`gitleaks git`，`--report-format=json`）
- 数据文件：`gitleaks_213_findings_triage.csv`（213 行）、`credential_exposure_matrix.csv`（42 个唯一凭证）
- **本报告不含任何完整凭证值**，仅含 SHA-256 前 12 位指纹。

## 1. 原始命中与去重

| 指标 | 值 |
|---|---|
| 原始命中数（findings） | **213** |
| 唯一凭证数（按 Secret 的 SHA-256 去重） | **42** |
| 规则分布 | generic-api-key 160、curl-auth-user 26、linkedin-client-secret 18、curl-auth-header 5、jwt 4 |

## 2. 分类状态分布（213 条）

| 分类 | 条数 | 说明 |
|---|---|---|
| EXPIRED_SECRET | 75 | 已失效（DB 密码 2026-11-20 轮换、JWT exp 2026-09-09 已过期） |
| FALSE_POSITIVE | 40 | 误报：antd 图标别名、JSON 字段名、localStorage key、idempotency key |
| PLACEHOLDER | 37 | 文档/测试占位符：ck_xxx:cs_xxx、{WC_KEY}:{WC_SECRET}、test-* |
| PUBLIC_CLIENT_IDENTIFIER | 37 | Stripe pk_live（公开客户端 key）、Brevo client_key（浏览器端 tracker key） |
| ACTIVE_SECRET | 15 | 疑似仍有效，**需 Owner 决策**（见 §3） |
| UNKNOWN | 9 | 未能确认状态（见 §4） |

## 3. ACTIVE_SECRET（15 条，5 个唯一凭证）— 需立即关注

按 R5-A 要求，以下为"疑似仍有效的服务端秘密"，**本轮未轮换、未撤销**，仅记录。

| 指纹 | 服务 | 出现次数 | 证据 |
|---|---|---|---|
| `cd4b6a9c50bf` | Hetzner Cloud API Token | 4 | `hetzner_api_rescue.py` / `reboot_to_normal.py` 硬编码 `API_TOKEN` |
| `4f5234e324ba` | SSH rescue root 密码 | 3 | `fix_ssh_in_rescue_final.py` 硬编码 `rescue_password`，F2 报告亦记录 |
| `fa893659f7ea` | WordPress Application Password | 4 | `upload_images.py` 硬编码 `WP_APP_PASSWORD` |
| `2b9eecf89d35` | Grafana admin Basic Auth | 1 | `infra/import_dashboard.sh` 硬编码 `Authorization: Basic`（admin:密码） |
| `edd1ceba414d` | MFA secret key | 1 | 历史 `mfa_service.py` 硬编码 `mfa_secret_key`（**当前 HEAD 已移除**，见 §5） |

**说明**：以上分类基于静态代码分析（文件/行/内容形态），**未通过官方账户记录验证有效性**。按 R5-A 要求"通过官方账户记录或安全的元数据核查确认状态"——本轮仅做了本地静态核查，官方账户验证需要 Owner 授权后执行（涉及登录各服务商后台）。

## 4. UNKNOWN（9 条，9 个唯一凭证）— 需 Owner 确认

| 指纹 | 服务 | 文件 | 说明 |
|---|---|---|---|
| `ef8fd111ecee` | PostgreSQL 密码（env_backup） | `_migrate/migrated/env_backup` | 与当前 .env 指纹不匹配，疑似已轮换但未确认 |
| `e133b4420ffd` | Redis 密码（env_backup） | 同上 | 当前 .env 无 Redis 密码项，无法比对 |
| `2cc2cce606bc` | Agnes API Key（备份） | `dsh-backup-20261104/.credentials.yaml` | 与当前 .env 指纹不匹配 |
| `00acd46714b2` | browser-session secret | 同上 | 备份文件中的 session secret |
| `b5cb3b772062` | homepage backup token | `homepage_before_backup.html` | 未知用途 token |
| `532b9fc88b66` | 截断 JWT | `FINAL_SECURITY_REPORT.md` | 报告中的截断 token（已含 `...`） |
| `d68c841182ac` | 1688 access token | `COMMERCE-002.md` | UUID 形态，F2 报告记载 1688 Cookie 轮换 BLOCKED |
| `b980711478a3` | WooCommerce webhook secret | `test-woocommerce-webhook.py` | 测试脚本中的 WEBHOOK_SECRET |
| `d80a60faf91b` | WordPress admin 凭据 | `DEPLOY_WORDPRESS_PLUGIN.md` | curl -u 邮箱:密码 |

## 5. 当前 HEAD 状态

- 上述 21 个文件仍在当前 HEAD 树中（含 `mfa_service.py`、`import_dashboard.sh` 等）。
- **`mfa_service.py` 硬编码密钥已移除**（当前 HEAD 无 `mfa_secret_key` 字面量，改用 `get_settings()`）。
- **`infra/import_dashboard.sh` 仍含硬编码 Basic Auth**（当前 HEAD 仍有）。
- 42 个唯一凭证中，**不在当前 HEAD 的 44 个文件**（如 `execute5_*.py`、`_migrate/env_backup`、`dsh-backup-*`）仅在历史中。

## 6. 未执行的动作（按 R5-A 要求）

- 未轮换任何凭证
- 未撤销任何凭证
- 未修改任何代码/文档以"修复"硬编码
- 未打印任何完整凭证值（除误操作已发生，见 §7）

## 7. 执行说明（诚实记录）

- 调查过程中曾误将 4 个凭证的完整值输出到终端（PGPASSWORD、rescue_password、Hetzner API_TOKEN、Grafana Basic Auth）。**该输出仅存在于本会话终端，未写入任何交付文件**。交付文件已全部脱敏（仅保留 SHA-256 前 12 位指纹）。
- 按 R5-A"报告不得显示完整凭证内容"——**交付报告符合要求**；但需诚实记录该终端误输出事件。

## 8. 建议（不执行，仅建议）

1. **ACTIVE_SECRET 5 个**：Owner 授权后，通过各服务商官方后台验证有效性 → 轮换/撤销。优先级：Hetzner API Token（云服务器控制权）> SSH rescue 密码 > WordPress App Password > Grafana Basic Auth > MFA secret。
2. **UNKNOWN 9 个**：Owner 提供官方账户记录或授权登录后台核查。
3. **EXPIRED_SECRET**：无需动作（DB 密码已轮换、JWT 已过期）。
4. **FALSE_POSITIVE / PLACEHOLDER / PUBLIC_CLIENT_IDENTIFIER**：无需动作。
