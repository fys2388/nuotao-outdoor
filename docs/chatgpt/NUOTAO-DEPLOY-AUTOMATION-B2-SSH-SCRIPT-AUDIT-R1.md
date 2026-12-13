# NUOTAO-DEPLOY-AUTOMATION-B2-SSH-SCRIPT-AUDIT-R1

> 112 个 SSH 相关 Workflow 的脚本逐行审计（只读）
> 日期：2026-12-13

---

## 一、SSH Workflow 清单

`grep -l 'appleboy/ssh-action' .github/workflows/*.yml` → **112 个文件**

| 类别 | 数量 | 典型 |
|---|---|---|
| 诊断类 | ~40 | `debug-*`、`check-*`、`diagnose-*` |
| 修复类 | ~30 | `fix-*`、`redis-*` |
| 部署类 | ~15 | `deploy-*`、`production-*`、`sync-*` |
| 运维类 | ~15 | `server-*`、`ssh-harden-*`、`system-*` |
| 验证类 | ~12 | `verify-*`、`test-*` |

> **注**：`verify-*` 若含 SSH 远程修复脚本，按实际副作用升为 High（非 Medium）。

---

## 二、`deploy.yml` 的 SSH 脚本审计（538 行）

### 2.1 关键操作清单

| 行 | 操作 | 副作用 | 风险 |
|---|---|---|---|
| L95-101 | `rsync -a --delete \` | **staging 删除式同步** | **High**（可能误删） |
| L103 | tar pipe fallback | staging 同步 | Medium |
| L158-164 | `cp` nginx 配置 + `nginx -t` | 复制配置 | Medium |
| L185-188 | `ls -la backups/pre_deploy_*/backend.env` | **读取历史备份** | **Critical**（凭据泄露面） |
| L218 | `systemctl cat nuotao-backend \| grep EnvironmentFile` | 读取配置路径 | Low |
| L224-236 | `for BAK in ls -tr backups/pre_deploy_*/backend.env; do ...` | **从历史备份提取 DATABASE_URL** | **Critical** |
| L274 | `find / -name psql` | **全盘搜索** | Medium（性能） |
| L277+ | `docker ps \| grep postgres` + `docker exec psql` | 数据库操作 | High |
| L288-291 | `ALTER USER nuotao WITH PASSWORD` | **修改生产数据库密码** | **Critical** |
| L549 | `systemctl restart nuotao-backend` | **重启生产服务** | **Critical** |

### 2.2 Critical 发现详解

#### 发现 1：从历史备份提取 DATABASE_URL（L224-236）

```bash
for BAK in $(ls -tr /opt/nuotao-ai-os/backups/pre_deploy_*/backend.env 2>/dev/null); do
  # 提取 DATABASE_URL，尝试连接验证
done
```

**问题**：
- 历史备份中可能包含**旧密码**（未轮换）
- 遍历所有备份 → **扩大凭据泄露面**
- 若备份未加密 → 明文密码可被读取

**修复**：删除该逻辑（密码轮换走 Runbook，不从备份恢复）

#### 发现 2：`rsync -a --delete`（L95-101）

```bash
rsync -a --delete \ ...
```

**问题**：
- `--delete` 会**删除目标端多余文件**
- 若路径配置错误 → 可能删除生产文件
- 当前目标是 `/opt/nuotao-ai-os/staging`（隔离），但**无路径校验**

**修复**：增加路径白名单校验 + `--dry-run` 预检

#### 发现 3：`find / -name psql`（L274）

```bash
find / -name psql -type f 2>/dev/null | head -3
```

**问题**：
- 全盘搜索，**性能影响**
- 可能暴露系统结构

**修复**：限定路径（如 `/usr/bin/psql`）

#### 发现 4：`ALTER USER`（L288-291）

```bash
docker exec -u postgres "$PGC" psql -c "ALTER USER nuotao WITH PASSWORD '$NEWPW';"
```

**问题**：
- 无审批门禁（`hotfix-env` 无 `needs`/`environment`）
- 无备份确认
- 无回滚方案

**修复**：见 C-R4 的 Runbook 设计

#### 发现 5：`systemctl restart`（L549）

```bash
systemctl restart nuotao-backend
```

**问题**：
- 在 `deploy-production`（有 `environment: production`）
- 但 Environment **无 required reviewers**（`protection_rules: []`）

**修复**：见 C3 的 Environment 配置

### 2.3 异常处理与回滚

| 项 | 现状 | 风险 |
|---|---|---|
| 自动重试 | 未发现 | — |
| 异常处理 | 部分 `|| true`（吞错） | Medium |
| 回滚逻辑 | 无 | **High** |

---

## 三、其他 SSH Workflow 的通用模式

### 3.1 典型脚本结构

```yaml
- uses: appleboy/ssh-action@v1.0.3
  with:
    host: ${{ secrets.SERVER_HOST }}
    username: ${{ secrets.SERVER_USER }}
    key: ${{ secrets.SSH_PRIVATE_KEY }}
    script: |
      # 诊断或修复命令
```

### 3.2 常见副作用

| 模式 | 数量（约） | 风险 |
|---|---|---|
| `systemctl status/restart` | ~40 | Medium/Critical |
| `docker ps/exec` | ~35 | Medium/High |
| `psql` / `alembic` | ~15 | High |
| `rsync` / `cp` / `sed -i` | ~10 | High |
| `nginx -t` / `nginx -s reload` | ~8 | Medium |
| `git pull` | ~3 | High |

### 3.3 `verify-*` 重新分级

| 文件 | 实际副作用 | 原等级 | 修正 |
|---|---|---|---|
| `verify-wc-runtime-auth.yml` | SSH + systemctl + woo | Medium | **High** |
| `verify-staging-final.yml` | SSH + systemctl + nginx | Medium | **High** |
| `verify-prod-readyz.yml` | SSH 只读 | Medium | Medium |
| `verify-1688-cookie.yml` | SSH 只读 | Medium | Medium |

---

## 四、逐行审计完成度

| 项 | 状态 |
|---|---|
| SSH workflow 枚举 | ✅ 112 个 |
| `deploy.yml` 逐行审计 | ✅ 538 行 |
| 其他 111 个 workflow 关键操作 | ⏳ 按模式分类（未逐行） |
| 副作用与风险等级 | ✅ 已标记 |
| 回滚与异常处理 | ✅ 已评估 |

## 五、未完成

- 111 个 workflow 的**逐行**脚本审计（当前按模式分类）
- 每个脚本的**实际执行路径**（部分含条件分支）
- **动态拼接命令**的审计（如变量展开）

## 六、声明

- 只读审计，未修改任何文件
- 未 SSH 登录生产或 staging
- 未执行任何生产操作
