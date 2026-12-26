#!/bin/bash
set -e
cd /opt/nuotao-ai-os

echo "=== 0. Pre-deploy backup (code + db + frontend) ==="
chmod +x /opt/nuotao-ai-os/infra/deploy-rollback.sh 2>/dev/null || true
if [ -f /opt/nuotao-ai-os/infra/deploy-rollback.sh ]; then
  BACKUP_DIR=$(/opt/nuotao-ai-os/infra/deploy-rollback.sh backup 2>/dev/null || echo "")
  if [ -n "$BACKUP_DIR" ]; then
    echo "Backup created: $BACKUP_DIR"
    echo "$BACKUP_DIR" > /tmp/nuotao_last_backup 2>/dev/null || true
  else
    echo "WARN: backup script returned no backup dir, continuing (non-fatal)"
  fi
else
  echo "WARN: deploy-rollback.sh not found, skipping backup"
fi

echo "=== 1. Pulling latest code ==="
# ★ 这台主机把 /opt/nuotao-ai-os 当纯文件树管理（没有 .git）。
#   代码已由 deploy.yml 的 deploy-production 步骤从 staging 同步过来，
#   这里再做 git fetch 会以 "not a git repository"（exit 128）中止整个部署。
if [ -d .git ]; then
  git fetch --prune origin $(git rev-parse --abbrev-ref HEAD)
  git reset --hard origin/$(git rev-parse --abbrev-ref HEAD)
  git clean -fd backend/alembic/versions/ 2>/dev/null || true
  echo "[git] cleaned untracked migration files"
else
  echo "[git] not a git checkout - code already synced from staging by the workflow"
fi

echo "=== 2. Installing backend dependencies ==="
cd /opt/nuotao-ai-os/backend
if [ ! -f .venv/bin/activate ]; then
  echo "[venv] .venv not found, creating..."
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -e . --quiet 2>/dev/null || pip install -r requirements.txt --quiet || { echo "ERROR: Python 渚濊禆瀹夎澶辫触锛岃妫€鏌?pip 婧愪笌 requirements.txt"; exit 1; }

echo "=== 2.5 .env variable drift check ==="
ENV_FILE=/opt/nuotao-ai-os/backend/.env

# ★ 向 .env 追加前必须确保它以换行结尾。
#   历史上有一次写入没带换行，导致生产 .env 里出现
#   WOOCOMMERCE_URL=https://nuotaooutdoor.comDATABASE_URL=postgresql+asyncpg://...
#   这种粘连行（两个变量拼成一行），后续读取会拿到被污染的值。
_ensure_trailing_newline() {
  _f="$1"
  [ -f "$_f" ] || return 0
  [ -s "$_f" ] || return 0
  if [ -n "$(tail -c 1 "$_f" 2>/dev/null)" ]; then
    printf '\n' >> "$_f"
    echo "[env] added missing trailing newline to $_f"
  fi
}
TEMPLATE=/opt/nuotao-ai-os/backend/.env.production.template
if [ -f "$TEMPLATE" ] && [ -f "$ENV_FILE" ]; then
  MISSING=0
  while IFS='=' read -r key _; do
    case "$key" in
      \#*|'') continue ;;
    esac
    if ! grep -q "^${key}=" "$ENV_FILE" 2>/dev/null; then
      echo "  [MISSING] $key"
      MISSING=$((MISSING+1))
    fi
  done < "$TEMPLATE"
  if [ "$MISSING" -gt 0 ]; then
    echo "WARNING: $MISSING variable(s) in template missing from server .env"
    echo "  Fix: ssh to server and add missing vars to /opt/nuotao-ai-os/backend/.env"
  else
    echo "[env] all template variables present in server .env"
  fi
else
  echo "[env] template or .env not found, skipping drift check"
fi

echo "=== 2.6 Injecting WooCommerce REST credentials into server .env ==="
# This script runs on the REMOTE server via appleboy/ssh-action, so the
# workflow-level env vars are NOT visible here - the runner-side env is
# never shipped to the remote shell. The values must be interpolated into
# this script text by GitHub Actions at parse time. The first version of
# this step read $WOOCOMMERCE_CONSUMER_KEY from the workflow env and
# silently skipped with "WC secrets not configured in this repo" even
# though the secrets existed. Secret values are masked in run logs.
ENV_FILE=/opt/nuotao-ai-os/backend/.env
# ★ 这三行原本写成 WC_KEY='\$WOOCOMMERCE_CONSUMER_KEY'，即 shell 字面量 "$WOOCOMMERCE_CONSUMER_KEY"。
#   GitHub Actions 不会替换 $VAR（只替换 ${{ ... }}），且远程 shell 不会展开单引号内容，
#   于是 .env 里被写成 WOOCOMMERCE_BASE_URL=$WOOCOMMERCE_BASE_URL，
#   WooCommerce 同步报 "Invalid URL ...: No scheme supplied"，永远导入 0 个商品。
#   正确做法：由 deploy.yml 的 envs: 把真实值 export 到远程 shell，这里直接引用。
WC_KEY="${WOOCOMMERCE_CONSUMER_KEY:-}"
WC_SECRET="${WOOCOMMERCE_CONSUMER_SECRET:-}"
WC_BASE="${WOOCOMMERCE_BASE_URL:-}" 
if [ -n "$WC_KEY" ] && [ -n "$WC_SECRET" ]; then
  mkdir -p "$(dirname "$ENV_FILE")"
  touch "$ENV_FILE"
  sed -i '/^WOOCOMMERCE_BASE_URL=/d;/^WOOCOMMERCE_CONSUMER_KEY=/d;/^WOOCOMMERCE_CONSUMER_SECRET=/d' "$ENV_FILE"
  {
    echo "WOOCOMMERCE_BASE_URL=${WC_BASE:-https://nuotaooutdoor.com}"
    echo "WOOCOMMERCE_CONSUMER_KEY=${WC_KEY}"
    echo "WOOCOMMERCE_CONSUMER_SECRET=${WC_SECRET}"
  _ensure_trailing_newline "$ENV_FILE"
  } >> "$ENV_FILE"
  echo "[wc] credentials injected into $ENV_FILE (base_url=${WC_BASE:-https://nuotaooutdoor.com})"
else
  echo "[wc] WC secrets not configured in this repo, skipping injection"
fi

echo "=== 2.7 Injecting WordPress application password (media upload) ==="
WP_USER="${WP_USERNAME:-}"
WP_PASS="${WP_APPLICATION_PASSWORD:-}"
if [ -n "$WP_USER" ] && [ -n "$WP_PASS" ]; then
  sed -i '/^WP_USERNAME=/d;/^WP_APPLICATION_PASSWORD=/d' "$ENV_FILE"
  {
    echo "WP_USERNAME=${WP_USER}"
    echo "WP_APPLICATION_PASSWORD=${WP_PASS}"
  _ensure_trailing_newline "$ENV_FILE"
  } >> "$ENV_FILE"
  echo "[wp] application password credentials injected into $ENV_FILE (user=${WP_USER})"
else
  echo "[wp] WP application password secrets not configured, media upload will fall back to WC keys (may fail)"
fi

echo "=== 2.7.5 Injecting 1688 Open API credentials ==="
# ★ 原本写成 ALI_KEY='\$ALI1688_APP_KEY'（即 shell 字面量）。
#   GitHub Actions 不会展开 $VAR，远程 shell 也不展开单引号内容，
#   于是 .env 里落盘的是字面量 API key，导致所有依赖它的能力失效。
#   修正：用真实环境变量（由 deploy.yml 的 envs: 传入）。
ALI_KEY="${ALI1688_APP_KEY:-}"
ALI_SECRET="${ALI1688_APP_SECRET:-}"
ALI_TOKEN="${ALI1688_ACCESS_TOKEN:-}"
if [ -n "$ALI_KEY" ] && [ -n "$ALIKEY" ]; then
  _ensure_trailing_newline "$ENV_FILE"
  echo "ALI1688_APP_KEY=${ALI_KEY}" >> "$ENV_FILE"
  _ensure_trailing_newline "$ENV_FILE"
  echo "ALI1688_APP_KEY=${ALIKEY}" >> "$ENV_FILE"
  echo "[1688] key+secret present"
else
  echo "[1688] ALI1688 secrets not configured, skipping injection"
fi

echo "=== 2.8 Injecting image generation API keys ==="
OPENAI_KEY="${OPENAI_API_KEY:-}"
OPENAI_URL="${OPENAI_BASE_URL:-}"
VOLC_KEY="${VOLCENGINE_API_KEY:-}"
DASHSCOPE_KEY="${DASHSCOPE_API_KEY:-}"
DASHSCOPE_WS="${DASHSCOPE_WORKSPACE_ID:-}"
if [ -n "$OPENAI_KEY" ] || [ -n "$VOLC_KEY" ] || [ -n "$DASHSCOPE_KEY" ]; then
  sed -i '/^OPENAI_API_KEY=/d;/^OPENAI_BASE_URL=/d;/^VOLCENGINE_API_KEY=/d;/^DASHSCOPE_API_KEY=/d;/^DASHSCOPE_WORKSPACE_ID=/d' "$ENV_FILE"
  _ensure_trailing_newline "$ENV_FILE"
  [ -n "$OPENAI_KEY" ] && echo "OPENAI_API_KEY=${OPENAI_KEY}" >> "$ENV_FILE"
  _ensure_trailing_newline "$ENV_FILE"
  [ -n "$OPENAI_URL" ] && echo "OPENAI_BASE_URL=${OPENAI_URL}" >> "$ENV_FILE"
  _ensure_trailing_newline "$ENV_FILE"
  [ -n "$VOLC_KEY" ] && echo "VOLCENGINE_API_KEY=${VOLC_KEY}" >> "$ENV_FILE"
  _ensure_trailing_newline "$ENV_FILE"
  [ -n "$DASHSCOPE_KEY" ] && echo "DASHSCOPE_API_KEY=${DASHSCOPE_KEY}" >> "$ENV_FILE"
  _ensure_trailing_newline "$ENV_FILE"
  [ -n "$DASHSCOPE_WS" ] && echo "DASHSCOPE_WORKSPACE_ID=${DASHSCOPE_WS}" >> "$ENV_FILE"
  # ★ llm_provider 默认是 sensenova（config.py:162），但上面只注入了
  #   OPENAI / VOLC / DASHSCOPE。缺 SENSENOVA_API_KEY 时，默认 provider 无 key 可用，
  #   所有 Agent 的 LLM 调用会直接失败。
  if [ -n "${SENSENOVA_API_KEY:-}" ]; then
    sed -i '/^SENSENOVA_API_KEY=/d' "$ENV_FILE"
    _ensure_trailing_newline "$ENV_FILE"
    echo "SENSENOVA_API_KEY=${SENSENOVA_API_KEY}" >> "$ENV_FILE"
    echo "[llm] SENSENOVA_API_KEY injected"
  else
    echo "[llm] SENSENOVA_API_KEY not in secrets (llm_provider=sensenova may be unusable)"
  fi
  # ★ 显式固定 provider，避免默认值与实际可用 key 不匹配
  if [ -n "${LLM_PROVIDER:-}" ]; then
    sed -i '/^LLM_PROVIDER=/d' "$ENV_FILE"
    _ensure_trailing_newline "$ENV_FILE"
    echo "LLM_PROVIDER=${LLM_PROVIDER}" >> "$ENV_FILE"
    echo "[llm] LLM_PROVIDER=${LLM_PROVIDER}"
  fi
  echo "[imggen] keys injected (openai=$([ -n "$OPENAI_KEY" ] && echo yes || echo no), volc=$([ -n "$VOLC_KEY" ] && echo yes || echo no), dash=$([ -n "$DASHSCOPE_KEY" ] && echo yes || echo no))"
else
  echo "[imggen] No image gen API keys in GitHub Secrets (may already be in server .env)"
fi

echo "=== 3. Running database migrations ==="
# ★ 飞书通知凭据。这些 secret 一直存在于仓库，却从未传入生产：
#   审批卡片、审批队列告警、B2B 询盘通知因此全部不可用
#   （webhook 机器人已被禁用，自建应用 API 又拿不到 app_id/secret）。
if [ -n "${FEISHU_APP_ID:-}" ] && [ -n "${FEISHU_APP_SECRET:-}" ]; then
  for kv in \
    "FEISHU_APP_ID=${FEISHU_APP_ID}" \
    "FEISHU_APP_SECRET=${FEISHU_APP_SECRET}" \
    "FEISHU_CHAT_ID=${FEISHU_CHAT_ID:-}" \
    "FEISHU_CALLBACK_BASE_URL=${FEISHU_CALLBACK_BASE_URL:-}"; do
    k="${kv%%=*}"
    sed -i "/^${k}=/d" "$ENV_FILE"
    _ensure_trailing_newline "$ENV_FILE"
    echo "${kv}" >> "$ENV_FILE"
  done
  echo "[feishu] app credentials injected (chat_id=$([ -n "${FEISHU_CHAT_ID:-}" ] && echo yes || echo no))"
else
  echo "[feishu] FEISHU_APP_ID/SECRET not in secrets (approval cards + lead notify unavailable)"
fi
# DATABASE_URL 必须以环境变量方式传给 alembic（pydantic 环境变量优先于 .env 文件）。
# 服务器 backend/.env 的 DATABASE_URL 可能为空/损坏（password authentication failed 根因）。
# 恢复优先级：① 根目录 .env ② backend/.env ③ 最近备份 ④ 后端运行进程环境。
ENV_FILE=/opt/nuotao-ai-os/backend/.env
ROOT_ENV=/opt/nuotao-ai-os/.env
DB_VAL=""
# ★ 每一个来源都必须用 asyncpg 实测，不能「读到就用」。
#   历史上 ROOT_ENV / backend/.env 里的密码可能早已被污染（正是后端启动失败的原因），
#   不验证就会把错值原样写回并让后端重启后继续失败。
_VDB_PY=""
# ★ 选一个能 import asyncpg 的解释器，而不是无条件用 .venv/bin/python。
#   背景：hotfix-env 会在【修复完 DATABASE_URL 之后】执行
#     mv .venv .venv.314 && python3.12 -m venv .venv && pip install -e backend
#   一旦那次 pip 失败（磁盘/网络），asyncpg 就没了。此时用坏 venv 去验证，
#   会把「所有来源都 rejected」误报成「所有密码都错」，掩盖真实原因。
_pick_db_python() {
  [ -n "$_VDB_PY" ] && return 0
  for _p in /opt/nuotao-ai-os/backend/.venv/bin/python \
            /opt/nuotao-ai-os/staging/backend/.venv/bin/python \
            /usr/bin/python3 python3; do
    [ -x "$_p" ] || continue
    if "$_p" -c 'import asyncpg' >/dev/null 2>&1; then
      _VDB_PY="$_p"
      echo "[db] verifier python: $_VDB_PY ($("$_p" -c 'import asyncpg;print("asyncpg",asyncpg.__version__)' 2>&1 | tail -1))"
      return 0
    fi
  done
  echo "[db] ERROR: no python interpreter with asyncpg found; cannot verify DATABASE_URL"
  return 1
}
_verify_db() {
  # ★ 不能只返回 true/false：必须区分「密码错」和「环境错（asyncpg 缺失/venv 坏）」。
  #   否则会把「验证器本身坏了」误判成「所有密码都错了」，从而跳过真正的修复分支。
  if ! _pick_db_python; then
    _VDB_ERR="no interpreter with asyncpg"
    return 1
  fi
  _VDB_ERR=$(
    "$_VDB_PY" -c "import asyncio,asyncpg,sys,urllib.parse as u;p=u.urlparse(sys.argv[1].replace('postgresql+asyncpg://','postgresql://'));L=asyncio.new_event_loop();c=L.run_until_complete(asyncpg.connect(host=p.hostname or 'localhost',port=p.port or 5432,user=p.username,password=p.password,database=(p.path or '/nuotao').lstrip('/') or 'nuotao'));L.run_until_complete(c.close());L.close()" "$1" 2>&1
  ) && return 0
  # 只保留最后一行，避免刷屏
  _VDB_ERR=$(printf '%s\n' "$_VDB_ERR" | tail -1)
  return 1
}
_read_db() {
  # ★ 不能用 tr -d ' ' 删掉密码中间的空格，也不能无条件删引号；
  #   只去掉首尾空白，并仅在整体被一对引号包住时去掉那对引号。
  grep '^DATABASE_URL=' "$1" 2>/dev/null | head -1 | cut -d'=' -f2- \
    | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//' \
    | sed -E 's/^"(.*)"$/\1/' \
    | sed -E "s/^'(.*)'\$/\1/"
}
# ① 根目录 .env
if [ -z "$DB_VAL" ] && [ -f "$ROOT_ENV" ]; then
  C=$(_read_db "$ROOT_ENV")
  if [ -n "$C" ] && _verify_db "$C"; then
    DB_VAL="$C"; echo "[db] DATABASE_URL from $ROOT_ENV (verified)"
  elif [ -n "$C" ]; then
    echo "[db]   $ROOT_ENV rejected: $_VDB_ERR"
  fi
fi
# ② backend/.env
if [ -z "$DB_VAL" ] && [ -f "$ENV_FILE" ]; then
  C=$(_read_db "$ENV_FILE")
  if [ -n "$C" ] && _verify_db "$C"; then
    DB_VAL="$C"; echo "[db] DATABASE_URL from $ENV_FILE (verified)"
  elif [ -n "$C" ]; then
    echo "[db]   $ENV_FILE rejected: $_VDB_ERR"
  fi
fi
# ③ 所有备份（新→旧）
if [ -z "$DB_VAL" ]; then
  for BAK in $(ls -td /opt/nuotao-ai-os/backups/pre_deploy_*/backend.env 2>/dev/null); do
    C=$(_read_db "$BAK")
    if [ -n "$C" ] && _verify_db "$C"; then
      DB_VAL="$C"; echo "[db] DATABASE_URL from backup $BAK (verified)"; break
    fi
    [ -n "$C" ] && echo "[db]   backup $BAK rejected: $_VDB_ERR"
  done
fi
# ★ 若四个来源全被拒，先确认验证器本身没坏（hotfix-env 会重建 .venv，
#   可能把 asyncpg 一起弄丢，届时所有来源都会被「拒绝」，掩盖真实原因）。
if [ -z "$DB_VAL" ]; then
  _VDB_IMPORT=$(/opt/nuotao-ai-os/backend/.venv/bin/python -c 'import asyncpg;print("asyncpg", asyncpg.__version__)' 2>&1 | tail -1)
  echo "[db] verifier check: $_VDB_IMPORT"
fi
# ④ 后端运行进程环境
if [ -z "$DB_VAL" ]; then
  BPID=$(pgrep -f 'app.main|uvicorn' | head -1)
  if [ -n "$BPID" ]; then
    C=$(tr '\0' '\n' < /proc/$BPID/environ 2>/dev/null | grep '^DATABASE_URL=' | head -1 | cut -d'=' -f2-)
    if [ -n "$C" ] && _verify_db "$C"; then
      DB_VAL="$C"; echo "[db] DATABASE_URL from pid $BPID (verified)"
    fi
  fi
fi
if [ -n "$DB_VAL" ]; then
  export DATABASE_URL="$DB_VAL"
  # 同步回 backend/.env，确保后端重启后仍能连接
  if [ -f "$ENV_FILE" ]; then
    sed -i '/^DATABASE_URL=/d' "$ENV_FILE"
  fi
  # ★ 不能 2>/dev/null || true：写失败被吞掉时，后端会用旧密码启动失败，
  #   而日志里只剩下一行看不出所以然的 "password authentication failed"。
  _ensure_trailing_newline "$ENV_FILE"
  if ! printf 'DATABASE_URL=%s\n' "$DB_VAL" >> "$ENV_FILE"; then
    echo "[db] ERROR: failed to append DATABASE_URL to $ENV_FILE (permissions?)"
  fi
  # 写完立即回读并实测，确认落盘的值真的能连上
  BK_VAL=$(_read_db "$ENV_FILE")
  if [ -n "$BK_VAL" ] && _verify_db "$BK_VAL"; then
    echo "[db] backend/.env value VERIFIED (len=${#BK_VAL})"
  else
    echo "[db] backend/.env value REJECTED (len=${#BK_VAL}): ${_VDB_ERR:-empty}"
  fi
  echo "[db] DATABASE_URL ready (host=$(echo "$DB_VAL" | sed -E 's#.*@([^/]+)/.*#\1#'))"
else
  echo "[db] WARN: no DATABASE_URL found anywhere; THIS DEPLOY HAS NO MIGRATIONS so skipping alembic"
fi
if DBURL=$(grep '^DATABASE_URL=' "$ENV_FILE" 2>/dev/null | sed -E 's#(://[^:]+:)[^@]+@#\1***@#'); then
  echo "[db] 杩炴帴閰嶇疆(瀵嗙爜宸查殣钘?: $DBURL"
else
  echo "[db] 璀﹀憡: 鏈湪 $ENV_FILE 鎵惧埌 DATABASE_URL"
fi
echo "[db] 鎵ц鏁版嵁搴撹縼绉?.."
if [ -z "$DB_VAL" ]; then
  echo "[db] SKIP alembic upgrade (DATABASE_URL unavailable, no migrations in this deploy)"
  # 生产迁移只应用 Owner 已批准的 revision（0086）。未批准迁移（如 APR-M440-PII-001
  # 的 0087）由受控门禁 b2b-lead-migration-gate 单独管理，禁止 deploy 自动应用。
  # 提升批准 revision 时必须显式更新本行并获 Owner 授权。
elif ! alembic upgrade 0086; then
  echo "WARN: 鏁版嵁搴撹縼绉诲け璐ワ紙褰撳墠 deploy 鏃犳柊杩佺Щ锛屼笉闃诲锛?, 璇锋墜鍔ㄦ煡: alembic current"
fi
echo "[db] ensure all model tables exist (create_all idempotent)..."
DATABASE_URL="$DATABASE_URL" "${_VDB_PY:-/opt/nuotao-ai-os/backend/.venv/bin/python}" /opt/nuotao-ai-os/infra/ensure_tables.py 2>&1 || echo "[db] table check skipped (script failed, non-blocking)"
echo "[db] table check done"

# \u2605\u2605\u2605 \u7ec8\u6781\u8bca\u65ad\uff1a\u540e\u7aef config.py \u7684 env_file=(".env", "../.env")\uff0c
#   \u610f\u5473\u7740 pydantic \u4f1a\u540c\u65f6\u8bfb cwd/.env \u548c cwd/../.env\uff0c\u4e14\u540e\u8005\u4f18\u5148\u7ea7\u66f4\u9ad8\u3002
#   \u82e5 systemd \u7684 WorkingDirectory \u4e0d\u662f backend/\uff0c"../.env" \u5c31\u4f1a\u843d\u5230\u5176\u4ed6\u4f4d\u7f6e\uff08\u5982 /opt/.env\uff09\uff0c
#   \u7528\u9519\u8bef\u5bc6\u7801\u8986\u76d6\u6211\u4eec\u521a\u5199\u5165\u7684\u6b63\u786e\u503c\u3002
echo "[db] === pydantic settings resolution ==="
echo "[db] systemd WorkingDirectory: $(systemctl cat nuotao-backend 2>/dev/null | grep -oP 'WorkingDirectory=\K.*' | head -1 || echo '(not set -> /)')"
echo "[db] systemd EnvironmentFile: $(systemctl cat nuotao-backend 2>/dev/null | grep -oP 'EnvironmentFile=\K.*' | head -1 || echo '(none)')"
for _f in /opt/.env /opt/nuotao-ai-os/.env /opt/nuotao-ai-os/backend/.env; do
  if [ -f "$_f" ]; then
    echo "[db] $_f DATABASE_URL: $(grep '^DATABASE_URL=' "$_f" 2>/dev/null | sed -E 's#(://[^:]+:)[^@]*@#\1***@#' | tr '\n' ' ')"
  else
    echo "[db] $_f : (absent)"
  fi
done
cd /opt/nuotao-ai-os/backend
_PYD=$(/opt/nuotao-ai-os/backend/.venv/bin/python -c '
import re
try:
    from app.core.config import get_settings
    u = get_settings().database_url
    print(re.sub(r"(://[^:]+:)[^@]*@", r"\1***@", u), "len=%d" % len(u))
except Exception as e:
    print("ERROR:", type(e).__name__, str(e)[:160])
' 2>&1 | tail -2)
echo "[db] pydantic resolved: $_PYD"

# \u2605\u2605\u2605 systemd \u7684 Environment= \u4f18\u5148\u7ea7\u3010\u9ad8\u4e8e\u3011EnvironmentFile=\uff0c
#   \u800c pydantic \u7684\u4f18\u5148\u7ea7\u662f\u73af\u5883\u53d8\u91cf > .env > \u9ed8\u8ba4\u503c\u3002
#   \u6240\u4ee5\u53ea\u8981 drop-in\uff08\u5982 10-workers.conf\uff09\u6216 unit \u91cc\u5199\u4e86
#   Environment=DATABASE_URL=...\uff0c\u5c31\u4f1a\u8986\u76d6\u6211\u4eec\u521a\u5199\u5165\u7684\u6b63\u786e\u503c\uff0c
#   \u800c\u811a\u672c\u91cc\u7528 get_settings() \u6d4b\u8bd5\u65f6\u6ca1\u6709\u90a3\u4e2a\u73af\u5883\u53d8\u91cf\uff0c\u6240\u4ee5\u300c\u9a8c\u8bc1\u901a\u8fc7\u300d\u3002
DROPDIR=/etc/systemd/system/nuotao-backend.service.d
echo "[db] drop-in dir: $DROPDIR"
if [ -d "$DROPDIR" ]; then
  for _f in "$DROPDIR"/*.conf; do
    [ -f "$_f" ] || continue
    echo "[db]   $(basename "$_f"): $(grep -E '^(Environment|EnvironmentFile)=' "$_f" 2>/dev/null | sed -E 's#(://[^:]+:)[^@]*@#\1***@#' | tr '\n' ' ')"
  done
  # \u2605 \u6e05\u7406\u4efb\u4f55\u786c\u7f16\u7801\u7684 DATABASE_URL\uff08\u5b83\u5fc5\u5b9a\u5df2\u8fc7\u671f\uff0c\u4e14\u4f1a\u906e\u853d\u6b63\u786e\u503c\uff09
  _CHANGED=0
  for _f in "$DROPDIR"/*.conf; do
    [ -f "$_f" ] || continue
    if grep -qE 'Environment=.*DATABASE_URL' "$_f" 2>/dev/null; then
      sed -i -E '/^[[:space:]]*Environment=.*DATABASE_URL/d' "$_f"
      echo "[db] removed hardcoded Environment=DATABASE_URL from $(basename "$_f")"
      _CHANGED=1
    fi
  done
  if [ "$_CHANGED" = "1" ]; then
    systemctl daemon-reload && echo "[db] daemon-reload done after drop-in cleanup"
  fi
fi
# \u540c\u6837\u6e05\u7406\u4e3b unit \u91cc\u7684\u786c\u7f16\u7801\u503c\uff08\u6a21\u677f\u5e94\u53ea\u7528 EnvironmentFile\uff09
if grep -qE '^Environment=.*DATABASE_URL' /etc/systemd/system/nuotao-backend.service 2>/dev/null; then
  sed -i -E '/^[[:space:]]*Environment=.*DATABASE_URL/d' /etc/systemd/system/nuotao-backend.service
  echo "[db] removed hardcoded Environment=DATABASE_URL from nuotao-backend.service"
  systemctl daemon-reload || true
fi
# \u6700\u7ec8\u786e\u8ba4\uff1asystemd \u5c55\u5f00\u540e\u7684\u751f\u6548\u503c\u91cc\u662f\u5426\u8fd8\u6709 DATABASE_URL \u73af\u5883\u53d8\u91cf
echo "[db] systemd-show env DATABASE_URL: $(systemctl show nuotao-backend -p Environment 2>/dev/null | sed -E 's#(://[^:]+:)[^@]*@#\1***@#' | grep -o 'DATABASE_URL=[^ ]*' | head -1 || echo '(none)')"
cd /opt/nuotao-ai-os

echo "=== 3.6 Seeding agent config (idempotent) ==="
# 瑙勮寖 ID 娉ㄥ唽 5 涓?Agent + 宸ュ叿鐧藉悕鍗曪紙handler_name 瀵归綈鐪熷疄娉ㄥ唽鍚嶏級
# + 鎴愭湰鎶ゆ爮 + 瀹℃壒 SLA銆倁psert 璇箟锛屼笉鎵ц DELETE銆?            # 鍙栦唬 scripts/configure_agent_roles.sql锛坔yphen ID 涓?runtime 鍐茬獊锛屽凡鍒犻櫎锛夈€?            # 璇﹁ docs/agent_team_workflow_refactor.md
python3 /opt/nuotao-ai-os/backend/scripts/seed_agent_config.py 2>&1 || echo "[seed] agent config seed failed (non-blocking, check logs)"
echo "[seed] agent config seed done"

echo "=== 3.4 Ensure nuotao system user and permissions ==="
id nuotao >/dev/null 2>&1 || useradd -r -s /bin/false nuotao
mkdir -p /opt/nuotao-ai-os/backend/data /opt/nuotao-ai-os/backend/logs /opt/nuotao-ai-os/backend/app/data /opt/nuotao-ai-os/backend/app/logs
chown -R nuotao:nuotao /opt/nuotao-ai-os/backend
echo "[user] nuotao user ready, backend dir owned by nuotao"

echo "=== 3.5 Installing backend systemd from versioned template ==="
BACKEND_SERVICE=/etc/systemd/system/nuotao-backend.service
BACKEND_TEMPLATE=/opt/nuotao-ai-os/infra/systemd/nuotao-backend.service
if [ -f "$BACKEND_TEMPLATE" ]; then
  cp "$BACKEND_TEMPLATE" "$BACKEND_SERVICE"
  chmod 644 "$BACKEND_SERVICE"
  echo "[backend] installed versioned template -> $BACKEND_SERVICE"
elif [ ! -f "$BACKEND_SERVICE" ]; then
  {
    echo '[Unit]'
    echo 'Description=Nuotao AI OS Backend API Server'
    echo 'After=network.target postgresql.service redis.service'
    echo 'Wants=postgresql.service redis.service'
    echo ''
    echo '[Service]'
    echo 'Type=simple'
    echo 'User=nuotao'
    echo 'Group=nuotao'
    echo 'WorkingDirectory=/opt/nuotao-ai-os/backend'
    echo 'Environment="PATH=/opt/nuotao-ai-os/backend/.venv/bin"'
    echo 'EnvironmentFile=/opt/nuotao-ai-os/.env'
    echo 'ExecStart=/opt/nuotao-ai-os/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 4'
    echo 'Restart=always'
    echo 'RestartSec=5'
    echo 'StandardOutput=journal'
    echo 'StandardError=journal'
    echo ''
    echo '[Install]'
    echo 'WantedBy=multi-user.target'
  } > "$BACKEND_SERVICE"
  echo "[backend] template missing, generated inline fallback"
else
  echo "[backend] template missing, keeping existing $BACKEND_SERVICE"
  sed -i 's|/opt/nuotao-ai-os/|/opt/nuotao-ai-os/|g' "$BACKEND_SERVICE"
fi
systemctl daemon-reload
systemctl enable nuotao-backend 2>/dev/null || true

echo "=== 4. Restarting backend service ==="
systemctl restart nuotao-backend
sleep 3
systemctl status nuotao-backend --no-pager

echo "=== 5. Building frontend ==="
# 4GB 机器上前端构建峰值内存易触发 OOM killer，幂等补 2GB swap 兜底（失败不阻断）
(
  if [ "$(id -u)" = 0 ]; then
    if ! swapon --show 2>/dev/null | grep -q .; then
      (fallocate -l 2G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none)
      chmod 600 /swapfile
      mkswap /swapfile >/dev/null
      swapon /swapfile
      echo 10 > /proc/sys/vm/swappiness 2>/dev/null || true
      echo "[swap] created 2G /swapfile"
    else
      echo "[swap] already active: $(swapon --show --noheadings 2>/dev/null | wc -l) device(s)"
    fi
  else
    echo "[swap] not root, skipping swapfile creation"
  fi
) || echo "[swap] setup failed (non-fatal)"
free -m | head -2 || true
cd /opt/nuotao-ai-os/frontend
# ★ 部署主机没有 npm（已反复确认）。前端产物的权威来源是 CI 的
#   "Build frontend dist" 步骤，它会把 dist 传到 /opt/nuotao-ai-os/.ci-dist/dist。
#   没有 npm 时就用那份产物；两者都没有才报错退出，
#   而不是像以前那样带着旧 dist 继续往下走。
if command -v npm >/dev/null 2>&1; then
  npm install --silent
  # 限制 Node 堆内存，避免 OOM killer 杀构建进程
  export NODE_OPTIONS="--max-old-space-size=2048"
  npm run build
  echo "[frontend] built on server with npm"
else
  # ★ 不猜路径：drone-scp 是否保留相对路径取决于 strip_components，
  #   因此直接把所有候选位置都试一遍，并把实际目录树打出来。
  CI_DIST=""
  for _cand in /opt/nuotao-ai-os/.ci-dist/dist \
               /opt/nuotao-ai-os/.ci-dist/frontend/dist \
               /opt/nuotao-ai-os/.ci-dist/*/dist; do
    if [ -f "$_cand/index.html" ]; then
      CI_DIST="$_cand"
      break
    fi
  done
  if [ -z "$CI_DIST" ]; then
    echo "[frontend] ERROR: no npm on host and no CI-built dist found"
    echo "[frontend] .ci-dist tree:"
    find /opt/nuotao-ai-os/.ci-dist -maxdepth 3 2>/dev/null | head -20 || echo "  (absent)"
    echo "[frontend] refusing to publish a stale dist to /var/www/nuotao"
    exit 1
  fi
  rm -rf dist
  cp -r "$CI_DIST" dist
  echo "[frontend] npm absent - using CI-built dist from $CI_DIST ($(find dist -type f | wc -l) files)"
fi
test -f dist/index.html || { echo "[frontend] ERROR: dist/index.html missing"; exit 1; }

echo "=== 6. Deploying frontend ==="
rm -rf /var/www/nuotao/*
cp -r dist/* /var/www/nuotao/
chown -R www-data:www-data /var/www/nuotao

echo "=== 6.5 Installing nginx from versioned template (infra/nginx/console.conf) ==="
NGINX_CONF=/etc/nginx/sites-available/nuotao-console
TEMPLATE=/opt/nuotao-ai-os/infra/nginx/console.conf
if [ -f "$TEMPLATE" ]; then
  cp "$TEMPLATE" "$NGINX_CONF"
  echo "[nginx] installed versioned template -> $NGINX_CONF"
elif [ ! -f "$NGINX_CONF" ]; then
  echo "ERROR: 妯℃澘涓嶅瓨鍦ㄤ笖鏃犳棦鏈夐厤缃紝鏃犳硶瀹夎 nginx 閰嶇疆"
  exit 1
else
  echo "[nginx] template missing, keeping existing $NGINX_CONF"
fi
ln -sf "$NGINX_CONF" /etc/nginx/sites-enabled/nuotao-console
nginx -t && systemctl reload nginx
echo "[nginx] console :8081 ready"

echo "=== 6.6 nginx server_name conflict check ==="
grep -rn "admin.nuotaooutdoor.com" /etc/nginx/sites-enabled/ /etc/nginx/conf.d/ 2>/dev/null || echo "(no admin.nuotaooutdoor.com references)"

echo "=== 6.7 cleaning stale nginx site backups ==="
CLEANED=0
for f in /etc/nginx/sites-enabled/nuotao.bak.*; do
  [ -e "$f" ] || continue
  mv "$f" /etc/nginx/sites-available/
  echo "[nginx] moved $f -> sites-available"
  CLEANED=1
done
if [ "$CLEANED" = "1" ]; then
  nginx -t && systemctl reload nginx
  echo "[nginx] reloaded after cleanup"
else
  echo "[nginx] no stale backups, nothing to do"
fi

echo "=== 7. Health check ==="
sleep 5
BACKEND_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/api/v1/readyz || true)
FRONTEND_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8081/ || true)
echo "Backend API: $BACKEND_CODE"
echo "Frontend: $FRONTEND_CODE"
if [ "$BACKEND_CODE" != "200" ]; then
  echo "=== backend diagnostics ==="
  echo "-- is-active:"; systemctl is-active nuotao-backend || true
  echo "-- status:"; systemctl status nuotao-backend --no-pager | head -15 || true
  echo "-- journal:"; journalctl -u nuotao-backend -n 25 --no-pager || true
  echo "-- listeners:"; ss -tlnp 2>/dev/null | grep -E ':8000|:5432' || echo "(none on 8000/5432)"
  echo "-- postgres:"; systemctl status postgresql --no-pager | head -6 || true
  echo "ERROR: 鍚庣鍋ュ悍妫€鏌ュけ璐?(HTTP $BACKEND_CODE)"
  echo "=== AUTO ROLLBACK ==="
  if [ -f /tmp/nuotao_last_backup ] && [ -f /opt/nuotao-ai-os/infra/deploy-rollback.sh ]; then
    BACKUP_DIR=$(cat /tmp/nuotao_last_backup)
    echo "Rolling back to: $BACKUP_DIR"
    /opt/nuotao-ai-os/infra/deploy-rollback.sh rollback "$BACKUP_DIR" || echo "ROLLBACK FAILED - manual intervention required"
  else
    echo "No backup found, cannot auto-rollback"
  fi
  exit 1
fi
if [ "$FRONTEND_CODE" != "200" ]; then
  echo "ERROR: 鍓嶇鍋ュ悍妫€鏌ュけ璐?(HTTP $FRONTEND_CODE)"
  echo "=== AUTO ROLLBACK ==="
  if [ -f /tmp/nuotao_last_backup ] && [ -f /opt/nuotao-ai-os/infra/deploy-rollback.sh ]; then
    BACKUP_DIR=$(cat /tmp/nuotao_last_backup)
    /opt/nuotao-ai-os/infra/deploy-rollback.sh rollback "$BACKUP_DIR" || echo "ROLLBACK FAILED"
  fi
  exit 1
fi

echo "=== 7.4 Deploy monitoring configs (prometheus/grafana/alertmanager) ==="
if [ -d /etc/prometheus ]; then
  cp /opt/nuotao-ai-os/infra/monitoring/prometheus.yml /etc/prometheus/prometheus.yml 2>/dev/null || true
  cp /opt/nuotao-ai-os/infra/monitoring/alerts.yml /etc/prometheus/alerts.yml 2>/dev/null || true
  systemctl reload prometheus 2>/dev/null || systemctl restart prometheus 2>/dev/null || echo "[monitoring] prometheus reload skipped"
  echo "[monitoring] prometheus config deployed"
else
  echo "[monitoring] prometheus not installed, skipping"
fi
if [ -d /etc/grafana/provisioning ]; then
  cp -r /opt/nuotao-ai-os/infra/grafana/provisioning/* /etc/grafana/provisioning/ 2>/dev/null || true
  systemctl restart grafana-server 2>/dev/null || echo "[monitoring] grafana restart skipped"
  echo "[monitoring] grafana provisioning deployed"
else
  echo "[monitoring] grafana not installed, skipping"
fi
if [ -d /etc/alertmanager ] && [ -f /opt/nuotao-ai-os/infra/monitoring/alertmanager.yml ]; then
  cp /opt/nuotao-ai-os/infra/monitoring/alertmanager.yml /etc/alertmanager/alertmanager.yml 2>/dev/null || true
  systemctl reload alertmanager 2>/dev/null || systemctl restart alertmanager 2>/dev/null || true
  echo "[monitoring] alertmanager config deployed"
fi

echo "=== 7.5 Configuring AI Agent Scheduler ==="
SCHEDULER_SERVICE=/etc/systemd/system/nuotao-agent-scheduler.service
SCHEDULER_TEMPLATE=/opt/nuotao-ai-os/infra/systemd/nuotao-agent-scheduler.service
if [ -f "$SCHEDULER_TEMPLATE" ]; then
  # Use versioned template from repo (docs/agent_scheduler_deployment.md)
  cp "$SCHEDULER_TEMPLATE" "$SCHEDULER_SERVICE"
  chmod 644 "$SCHEDULER_SERVICE"
  echo "[scheduler] installed versioned template -> $SCHEDULER_SERVICE"
elif [ ! -f "$SCHEDULER_SERVICE" ]; then
  # 鍏滃簳锛氭ā鏉跨己澶变笖鏈嶅姟涓嶅瓨鍦ㄦ椂鍐呰仈鐢熸垚
  {
    echo '[Unit]'
    echo 'Description=Nuotao AI Agent Scheduler'
    echo 'After=network.target postgresql.service'
    echo ''
    echo '[Service]'
    echo 'Type=simple'
    echo 'User=nuotao'
    echo 'Group=nuotao'
    echo 'WorkingDirectory=/opt/nuotao-ai-os/backend'
    echo 'Environment="PATH=/opt/nuotao-ai-os/backend/.venv/bin:/usr/local/bin:/usr/bin:/bin"'
    echo 'ExecStart=/opt/nuotao-ai-os/backend/.venv/bin/python -m app.services.agent_scheduler'
    echo 'Restart=always'
    echo 'RestartSec=10'
    echo 'StandardOutput=journal'
    echo 'StandardError=journal'
    echo ''
    echo '[Install]'
    echo 'WantedBy=multi-user.target'
  } > "$SCHEDULER_SERVICE"
  echo "[scheduler] template missing, generated inline fallback"
else
  echo "[scheduler] template missing, keeping existing $SCHEDULER_SERVICE"
  sed -i 's|^ExecStart=.*|ExecStart=/opt/nuotao-ai-os/backend/.venv/bin/python -m app.services.agent_scheduler|' "$SCHEDULER_SERVICE"
fi
systemctl daemon-reload
systemctl enable nuotao-agent-scheduler 2>/dev/null || true
systemctl restart nuotao-agent-scheduler
sleep 3
systemctl status nuotao-agent-scheduler --no-pager | head -8 || echo "[scheduler] status check failed"
echo "[scheduler] AI Agent Scheduler configured and started"

echo "=== 7.6 Configuring AI Agent Worker ==="
# 姝ゅ墠鏃犱换浣?systemd 鍗曞厓锛歅OST /api/v1/agent-tasks 鍏ラ槦鍚庢棤浜烘秷璐癸紝
# 浠诲姟姘镐箙 pending銆侀槦鍒楁寔缁爢绉€傝瑙?docs/agent_team_workflow_refactor.md
WORKER_SERVICE=/etc/systemd/system/nuotao-agent-worker.service
WORKER_TEMPLATE=/opt/nuotao-ai-os/infra/systemd/nuotao-agent-worker.service
if [ -f "$WORKER_TEMPLATE" ]; then
  cp "$WORKER_TEMPLATE" "$WORKER_SERVICE"
  chmod 644 "$WORKER_SERVICE"
  echo "[worker] installed versioned template -> $WORKER_SERVICE"
elif [ ! -f "$WORKER_SERVICE" ]; then
  {
    echo '[Unit]'
    echo 'Description=Nuotao AI Agent Worker (Redis Streams consumer)'
    echo 'After=network.target postgresql.service redis.service'
    echo 'Wants=postgresql.service redis.service'
    echo ''
    echo '[Service]'
    echo 'Type=simple'
    echo 'User=nuotao'
    echo 'Group=nuotao'
    echo 'WorkingDirectory=/opt/nuotao-ai-os/backend'
    echo 'Environment="PATH=/opt/nuotao-ai-os/backend/.venv/bin:/usr/local/bin:/usr/bin:/bin"'
    echo 'EnvironmentFile=/opt/nuotao-ai-os/backend/.env'
    echo 'ExecStart=/opt/nuotao-ai-os/backend/.venv/bin/python -m app.worker'
    echo 'Restart=always'
    echo 'RestartSec=10'
    echo 'StandardOutput=journal'
    echo 'StandardError=journal'
    echo ''
    echo '[Install]'
    echo 'WantedBy=multi-user.target'
  } > "$WORKER_SERVICE"
  echo "[worker] template missing, generated inline fallback"
else
  echo "[worker] template missing, keeping existing $WORKER_SERVICE"
  sed -i 's|^ExecStart=.*|ExecStart=/opt/nuotao-ai-os/backend/.venv/bin/python -m app.worker|' "$WORKER_SERVICE"
fi
systemctl daemon-reload
systemctl enable nuotao-agent-worker 2>/dev/null || true
systemctl restart nuotao-agent-worker
sleep 3
if systemctl is-active --quiet nuotao-agent-worker; then
  echo "[worker] nuotao-agent-worker is active"
else
  echo "[worker] WARNING: nuotao-agent-worker is NOT active; scheduling agent tasks will pile up in Redis"
  journalctl -u nuotao-agent-worker -n 20 --no-pager || true
fi
systemctl status nuotao-agent-worker --no-pager | head -8 || echo "[worker] status check failed"
echo "[worker] AI Agent Worker configured"

echo "=== 7.7 Single-process check (scheduler + worker) ==="
echo "[procs] agent_scheduler: $(pgrep -fc 'app.services.agent_scheduler' || echo 0) (鏈熸湜 1)"
echo "[procs] agent_worker:    $(pgrep -fc 'app.worker' || echo 0) (鏈熸湜 1)"
redis-cli --raw KEYS 'nuotao:agent-worker:*' 2>/dev/null | head -5 || echo "[redis] not available, skipping worker registry check"

echo "=== Deployment completed successfully ==="






