# CMP Docker 资源与网络隔离证据（D8-E Round 6 · P1-A）

> **性质**：READ-ONLY EVIDENCE CLOSURE。本轮**未修改** Docker Compose / 防火墙 / 生产容器，**未重启**生产服务，**未创建/删除**任何容器。
> **本轮执行环境**：本地仓库 `E:\AI\nuotao-ai-os`（Windows 工作站）。**无生产服务器 / CMP Staging / Hetzner 的访问权限**，无法现场执行只读命令。
> **证据方法**：(a) 引用现有报告（注明文件名 + 章节）；(b) 本地仓库只读检索；(c) 无法获取的实测项如实标注 **NOT VERIFIED**。
> **生成日期**：2026-12-02

---

## 1. 结论速览

| # | 核查项 | 状态 | 证据来源 |
|---|---|---|---|
| 1 | CPU Limit / NanoCpus 是否配置 | **NOT VERIFIED** | 现有报告只记录内存上限与授权 CPU≤1vCPU，未见实测 `NanoCpus` 输出 |
| 2 | Memory Limit 是否配置 | **VERIFIED（引用）** | `CMP_STAGING_DEPLOYMENT_REPORT.md` §1 |
| 3 | MemoryReservation（软限制）是否配置 | **NOT VERIFIED** | 现有报告无 `--memory-reservation` 记录 |
| 4 | 容器端口是否暴露公网 | **VERIFIED（引用）= 未暴露** | `CMP_STAGING_DEPLOYMENT_REPORT.md` §1；`CMP_HOST_RESOURCE_CAPACITY_REPORT.md` §4 |
| 5 | CMP 与生产 Postgres/Redis/Worker 网络隔离 | **VERIFIED（引用）= 已隔离** | `CMP_STAGING_DEPLOYMENT_REPORT.md` §1；`CMP_STAGING_INFRASTRUCTURE_REPORT.md` §1 |
| 6 | CMP 是否只访问自己的 MySQL | **VERIFIED（引用）= 是** | `CMP_STAGING_DEPLOYMENT_REPORT.md` §1 |
| 7 | SSH Tunnel 是否唯一管理入口 | **PARTIAL** | 设计/授权要求如此；**实测端口/防火墙验证标记待执行**，本轮无法复核 |
| 8 | 是否存在经宿主机路由访问生产的路径 | **NOT VERIFIED** | 需生产 `iptables`/`docker network inspect` 只读核验，本轮无法执行 |

**总体：P1-A = PARTIAL（关键隔离项有报告级证据；资源限制参数与"唯一入口/无宿主路由"缺实测证据）**

---

## 2. 隔离环境标识

| 项 | 值 |
|---|---|
| 服务器 | Hetzner `ubuntu-4gb-hel1-2`（#172497784，95.217.218.178，Helsinki，CPX22） |
| 生产栈容器 | `scheduler` / `postgres:16-alpine`（容器 `daf138dd8924`）/ `redis:7-alpine` |
| 生产 Docker 网络 | `nuotao-ai-os_default` |
| CMP 容器 | `cmp-staging-db`（mysql:8.0）/ `cmp-staging-wp`（wordpress:latest） |
| CMP Docker 网络 | `cmp-staging_default`（独立新建） |
| CMP 数据库 | `cmp_staging`（独立，凭据 `cmp_user`，随机密码未打印） |

---

## 3. 逐项证据（引用现有报告原文）

### 3.1 Memory Limit — VERIFIED（引用）

`CMP_STAGING_DEPLOYMENT_REPORT.md` §1 部署结果表：

| 容器 | 镜像 | 状态 | 内存 | 上限 |
|---|---|---|---|---|
| cmp-staging-db | mysql:8.0 | ✅ Up | 380.5 MiB | **384 MiB** |
| cmp-staging-wp | wordpress:latest | ✅ Up | 71.9 MiB | **384 MiB** |
| 合计 | — | — | 452 MiB | **768 MiB** |

- Owner 授权上限（`D8_E_ROUND5_OWNER_DIRECTIVE.md` §二.1）：WP+MySQL 内存合计 **≤768 MiB**。
- **判定**：每容器 384 MiB 上限、合计 768 MiB，满足授权 → **PASS（报告级证据）**。

### 3.2 CPU Limit / NanoCpus — NOT VERIFIED

- 授权要求：CPU **≤1 vCPU**（`D8_E_ROUND5_OWNER_DIRECTIVE.md` §二.1）。
- 现有报告（Deployment / Infrastructure / Host Resource Capacity）**均只记录内存数值，未记录** `docker inspect` 的 `HostConfig.NanoCpus` / `CpuQuota` / `CpuPeriod` 实测输出。
- **判定**：**NOT VERIFIED**。需在 CMP 宿主机执行只读命令：
  `docker inspect cmp-staging-db cmp-staging-wp --format '{{.Name}} NanoCpus={{.HostConfig.NanoCpus}} CpuQuota={{.HostConfig.CpuQuota}} Memory={{.HostConfig.Memory}} MemoryReservation={{.HostConfig.MemoryReservation}}'`
  本轮本地环境无法执行。

### 3.3 MemoryReservation — NOT VERIFIED

- 现有报告**无** `--memory-reservation`（软限制）任何记录。
- **判定**：**NOT VERIFIED**（同上需 `docker inspect` 实测）。影响：无软限制时宿主内存压力下 OOM 行为不可预测；但硬限制 384MiB×2 已配置，风险受控于硬限制。

### 3.4 端口是否暴露公网 — VERIFIED（引用）= 未暴露

- `CMP_STAGING_DEPLOYMENT_REPORT.md` §1：「**不发布公网端口**（仅内部网络，SSH Tunnel 访问）✅」。
- `CMP_HOST_RESOURCE_CAPACITY_REPORT.md` §4：「不发布公网端口（仅 SSH Tunnel）✅」。
- Owner 授权（`D8_E_ROUND5_OWNER_DIRECTIVE.md` §二.1）：「禁止直接公开访问，初期仅 SSH Tunnel」。
- ⚠️ 证据形态说明：以上为**部署报告结论**，**未附** `docker ps` 端口列（`0.0.0.0:xxxx->`）或 `ss -tlnp` 输出截图/原文。判定为**报告级 VERIFIED（未暴露）**，但**端口面实测原文缺失**记为证据缺口（见 §5）。

### 3.5 与生产 Postgres/Redis/Worker 网络隔离 — VERIFIED（引用）= 已隔离

- `CMP_STAGING_DEPLOYMENT_REPORT.md` §1：「独立网络 `cmp-staging_default`（不与生产 `nuotao-ai-os_default` 共用）✅」「不连接生产 DB（生产 postgres `daf138dd8924` 未接触）✅」。
- `CMP_STAGING_INFRASTRUCTURE_REPORT.md` §1：生产网络为 `bridge / host / none / nuotao-ai-os_default`；CMP 设计为**新建独立** `cmp-staging_default`。
- 生产容器未受影响：`scheduler/postgres/redis Up 13 days healthy`（Deployment §1）。
- **判定**：**PASS（报告级证据）**——Docker 网络层面隔离成立。
- ⚠️ 隔离等级**如实降级**：`CMP_STAGING_INFRASTRUCTURE_REPORT.md` §2 明确「**基础设施级隔离：未实现**（无独立 VM/宿主机）」「**容器级隔离：可实现**」，须记录**共享宿主机 + 共享内核 + 资源竞争风险**。**不得**将网络隔离描述成基础设施隔离。

### 3.6 CMP 是否只访问自己的 MySQL — VERIFIED（引用）= 是

- `CMP_STAGING_DEPLOYMENT_REPORT.md` §1：「独立数据库 `cmp_staging` + 独立凭据（`cmp_user`，随机密码，未打印）✅」「不用生产 GA4 / 生产 Secret ✅」。
- `D8_E_CONTINUATION.md` §五：「生产 DB：postgres 容器 `daf138dd8924`（**CMP 绝不连接**）」。
- **判定**：**PASS（报告级证据）**。
- ⚠️ 缺口：未见 WP `wp-config` DB_HOST 解析值或容器内连通性实测原文（如 `docker exec cmp-staging-wp` 探测生产 Postgres 不可达），故"**技术上不可能**连生产 DB"未实证，仅"设计上不连"有记录。

### 3.7 SSH Tunnel 是否唯一管理入口 — PARTIAL

- 授权与设计一致要求：仅 SSH Tunnel（`D8_E_ROUND5_OWNER_DIRECTIVE.md`；`D8_E_CONTINUATION.md` §五）。
- 但 `CMP_STAGING_DEPLOYMENT_REPORT.md` §4「待执行（PARTIAL）」明确列出「**SSH Tunnel 访问验证 | 待执行**」。
- **判定**：**PARTIAL**——"唯一入口"的设计意图有据，**实测验证在现有报告中标记为待执行**，本轮无法补测。需生产只读核验：`ss -tlnp`（确认 CMP 端口未对外监听）+ 防火墙规则（`iptables -L -n` / `ufw status`，只读）。

### 3.8 是否存在经宿主机路由访问生产的路径 — NOT VERIFIED

- **无任何现有报告**对宿主机层路由（容器 → 宿主 network namespace → 生产网段/生产容器端口）做检测。
- **判定**：**NOT VERIFIED**。需生产只读命令（本轮不可执行）：
  - `docker network inspect cmp-staging_default`（确认无生产容器挂在同一网络、无额外网关路由）
  - `docker network inspect nuotao-ai-os_default`（确认 cmp 容器未接入）
  - `iptables -t nat -L -n`（检查宿主 DNAT/端口转发是否把外部流量导到生产）
- 风险备注（如实）：由于 CMP 与生产**共享宿主机内核**（Infrastructure §2），容器逃逸或宿主路由误配在理论上可触及生产；该风险等级取决于 §3.2/§3.3/§3.7/§3.8 的实测结果，目前**未闭环**。

---

## 4. 本轮只读命令与输出台账

| 命令/动作 | 执行环境 | 结果 |
|---|---|---|
| 读取 `docs/acceptance/CMP_STAGING_DEPLOYMENT_REPORT.md` | 本地仓库 | ✅ 引用（§1/§4） |
| 读取 `docs/acceptance/CMP_HOST_RESOURCE_CAPACITY_REPORT.md` | 本地仓库 | ✅ 引用（§4） |
| 读取 `docs/acceptance/CMP_STAGING_INFRASTRUCTURE_REPORT.md` | 本地仓库 | ✅ 引用（§1/§2） |
| 读取 `docs/acceptance/D8_E_ROUND5_OWNER_DIRECTIVE.md` | 本地仓库 | ✅ 引用（授权边界） |
| 读取 `docs/acceptance/D8_E_CONTINUATION.md` | 本地仓库 | ✅ 引用（§五 关键位置） |
| 本地检索 `infra/cmp-staging/`（CMP Compose 定义） | 本地仓库 | ✅ **无此目录**——CMP Compose 文件未入库，**无法本地静态核对 limits/ports/networks** |
| 本地检索 `infra/**/*.yml` | 本地仓库 | ✅ 仅监控类 compose，无 CMP staging 定义 |
| `docker inspect cmp-staging-*`（NanoCpus/MemoryReservation） | 生产 CMP 宿主机 | ⛔ **NOT VERIFIED**（本轮无生产访问权限） |
| `docker ps` 端口列 / `ss -tlnp` / `iptables` | 生产 CMP 宿主机 | ⛔ **NOT VERIFIED**（同上） |

---

## 5. 证据缺口汇总（需生产/CMP 环境只读命令获取，本轮本地环境无法验证）

| 缺口 | 需要的只读命令 | 影响 |
|---|---|---|
| CPU 限额实测 | `docker inspect ... NanoCpus/CpuQuota` | 授权 CPU≤1vCPU 未实证 |
| 内存软限制 | `docker inspect ... MemoryReservation` | OOM 行为不可预测（硬限制已配置可部分缓解） |
| 端口面原文 | `docker ps`（Ports 列）/ `ss -tlnp` | "不暴露公网"仅有结论无原文 |
| 唯一管理入口 | `ss -tlnp` + 防火墙规则只读 | "SSH Tunnel 唯一入口"待实测 |
| 宿主路由无生产路径 | `docker network inspect` ×2 + `iptables -t nat` | 容器级隔离下的逃逸/路由风险未闭环 |

---

## 6. 生产影响确认

- **本轮生产影响：无。** 仅读取本地仓库文档与源码；未连接生产、未执行任何生产命令、未修改任何配置。
- 被引用的现有报告本身记录：CMP 部署期间生产容器 `Up 13 days healthy`（未受影响）。

## 7. 本项状态判定

**PARTIAL** —— 网络/DB 隔离、端口不暴露、仅访问自有 MySQL 三项有**报告级 VERIFIED** 证据（且隔离等级如实降级为"共享宿主机容器级"）；CPU/内存软限制参数、"SSH Tunnel 唯一入口"、"无宿主路由访问生产"三项为 **NOT VERIFIED**，需 Owner 授权后在 CMP 宿主机执行只读命令补证。

---

*CMP Docker 资源与网络隔离证据：2026-12-02，Round 6 只读证据闭环，DSH 子代理执行。未改动任何环境。*
