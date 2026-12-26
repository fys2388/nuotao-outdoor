"""Application settings loaded from environment variables / .env files."""

from decimal import Decimal
from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Insecure default for the WooCommerce webhook secret. Production MUST override
# this; a known default lets attackers forge valid HMAC-SHA256 signatures.
INSECURE_WEBHOOK_SECRET_DEFAULT = "dev-webhook-secret-change-me"


class Settings(BaseSettings):
    """Central configuration for the Nuotao AI OS backend.

    Values are read from environment variables (mapped case-insensitively,
    e.g. ``DATABASE_URL`` -> ``database_url``) or from ``.env`` files in the
    current working directory or its parent.
    """

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Nuotao AI OS"
    # Accept both ENVIRONMENT and APP_ENV. Production's .env uses APP_ENV;
    # without the alias pydantic-settings matched only the field name, so
    # `environment` silently fell back to "development" and is_production was
    # False in production - which defeated the production-only guards in
    # customer_identity_service._identity_secret() and any other
    # is_production check.
    environment: str = Field(
        default="development",
        validation_alias=AliasChoices("ENVIRONMENT", "APP_ENV"),
        description="development | staging | production",
    )
    debug: bool = False
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://nuotao:REDACTED_DEFAULT_DB@localhost:5432/nuotao"
    redis_url: str = "redis://localhost:6379/0"

    # JWT signing key. 2026-10-11 incident: a hardcoded dev value lived in
    # app/core/security.py and was committed to a public repo, which let anyone
    # forge admin access/refresh tokens. The empty default makes production
    # fail closed (see security.py); set JWT_SECRET_KEY in .env.
    jwt_secret_key: str = ""

    # WooCommerce REST API credentials (read-only consumer). Kept as Settings
    # fields so gates/readiness checks read the SAME .env-backed config as the
    # rest of the app instead of only process environment variables.
    woocommerce_base_url: str = ""
    woocommerce_consumer_key: str = ""
    woocommerce_consumer_secret: str = ""

    # WordPress application password for the WP REST API v2 media endpoint.
    # The WC consumer key/secret is NOT valid for /wp-json/wp/v2/media;
    # that endpoint requires a WP user + application password (Basic Auth).
    # Generated in WP Admin → Users → Profile → Application Passwords.
    wp_username: str = ""
    wp_application_password: str = ""

    # --- House brand ---------------------------------------------------------
    # 自有品牌名。此前 AI 分析提示词要求「没有明确品牌就根据风格起一个品牌名」，
    # 结果是同一个 1688 商品每次上架都换一个品牌（实测 Lightwild / TuoTu /
    # Wild Fun），标题与描述还互相矛盾，品牌资产无法沉淀。
    # 现改为固定使用本配置；留空表示不使用品牌（宁可没有，也不要编造）。
    house_brand: str = Field(
        default="nuotao",
        validation_alias=AliasChoices("BRAND_NAME", "HOUSE_BRAND"),
        description="自有品牌名；留空表示上架/文案中不使用品牌",
    )

    # WooCommerce webhook consumer secret (HMAC-SHA256 signature verification).
    # MUST be overridden in staging/production environments.
    woocommerce_webhook_secret: str = "dev-webhook-secret-change-me"

    # --- Cross-channel customer identity hashing -----------------------------
    # HMAC-SHA256 key used to hash raw customer identity values (email, phone,
    # company tax id, WooCommerce customer id) into a workspace-scoped digest.
    # Only the digest + a short fingerprint are persisted in
    # customer_identity_links; the raw value is never stored.
    #
    # Empty in PRODUCTION is a hard failure: customer_identity_service raises
    # rather than silently reusing a dev default. Empty in dev/staging falls
    # back to woocommerce_webhook_secret, then IDENTITY_KEY_DEFAULT, so local
    # runs work without extra configuration.
    customer_identity_hmac_key: str = ""
    # Version label recorded on every hash (hash_key_version column) so a
    # future key rotation can re-hash legacy rows unambiguously. Bump only
    # when the key above actually changes.
    customer_identity_key_version: str = "v1"

    # --- PII field encryption (APR-M440-PII-001 design; staging-only) --------
    # HMAC-SHA-256 key for email_hash (email lookup index). Empty in production
    # is a hard failure via pii_crypto._pii_hmac_key(). Key separated from the
    # customer_identity_hmac_key so PII lookup digests are not reusable across
    # domains and can be rotated independently.
    pii_hmac_key: str = ""
    # AES-256-GCM key (base64, 32 bytes) for email_encrypted / contact_name_encrypted.
    # Must NOT be committed to Git or the database; production empty => hard failure.
    pii_encryption_key: str = ""
    # Version label recorded on every encrypted column value (pii_key_version).
    pii_key_version: str = "v1"

    # GDPR data subject request (access / export / delete) response deadline,
    # in days, per Art. 12(3): respond within one month of receipt. Used to set
    # DataSubjectRequest.due_at in customer_privacy_service. Overridable per
    # environment for stricter SLAs (e.g. 15 for a contractual requirement).
    data_subject_request_due_days: int = 30

    # --- M5.16 Scrapling scraping capability (compliance-gated) --------------
    # Compliance review (docs/M5.16) approved a low-frequency, robots.txt-
    # respecting, public-fields-only scrape. This is DISABLED by default; the
    # code skeleton exists but never runs unless explicitly enabled + domains
    # are allowlisted. A domain whitelist with a single proxy-less plain
    # request is used - no stealth / Cloudflare bypass / login-wall scraping.
    scraping_enabled: bool = False
    scraping_allowed_domains: list[str] = ["1688.com", "detail.1688.com"]  # Default allowlist for 1688 sourcing
    scraping_qps_per_domain: float = 0.5  # min 2s between requests per domain
    scraping_max_urls_per_job: int = 50
    scraping_global_concurrency: int = 2
    scraping_connect_timeout_seconds: float = 10.0
    scraping_read_timeout_seconds: float = 30.0
    scraping_max_retries: int = 2  # idempotent GET retries, exponential backoff
    scraping_circuit_failures: int = 5  # consecutive failures before circuit opens
    scraping_circuit_cooldown_seconds: int = 600

    # Payment fee estimation used when the payment provider fee is unknown.
    payment_fee_rate: Decimal = Decimal("0.029")
    payment_fee_fixed: Decimal = Decimal("0.30")

    # --- Pricing policy (operating_rules PRICE-002 / PROFIT-001~002) ---------
    # Business experience values live in configuration, never inside formulas
    # (AGENTS.md 搂1.2 rule 5). Consumed by ``services.pricing_policy`` and the
    # pre-publish margin gate in ``services.listing_gate``.
    #
    # ``pricing_min_net_margin`` is the binding floor requested by the business:
    # every product must keep >= 25% net profit. Note this is a *net* margin
    # (after payment, marketing and after-sales), which is stricter than the
    # 20% *gross* floor PRICE-001 assigns to 寮曟祦娆?- net is the binding one.
    pricing_min_net_margin: Decimal = Decimal("0.25")
    # Logistics defaults, used only to estimate landed cost when the product has
    # no measured ProductCost row. Mirrors cost_model_service.default_shipping_cost.
    pricing_default_last_mile: Decimal = Decimal("5.00")
    pricing_default_first_leg: Decimal = Decimal("0.50")
    pricing_default_packaging: Decimal = Decimal("0.20")
    # Variable cost rates applied to the selling price.
    pricing_marketing_rate: Decimal = Decimal("0.15")
    pricing_after_sales_rate: Decimal = Decimal("0.03")
    # CNY -> USD used when the recorded purchase cost is in CNY. Mirrors
    # cost_sync_service._DEFAULT_CNY_USD_RATE; overridable per environment.
    pricing_cny_usd_rate: Decimal = Decimal("0.14")

    # --- LLM Gateway (M2.2): multi-provider, vendor lock-in avoided ---------
    # Primary provider drives default routing; the fallback is used when the
    # primary is unreachable (network / 5xx / rate limit), never on auth errors.
    llm_provider: str = "sensenova"  # sensenova | openai | deepseek
    llm_fallback_provider: str = "deepseek"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_default_model: str = "gpt-4o-mini"
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_default_model: str = "deepseek-chat"
    # SenseNova (鍟嗘堡) 鈥?OpenAI-compatible endpoint, Free public beta.
    # NOTE: sensenova-6.8-flash-lite is a reasoning model; every call emits
    # `reasoning` tokens before `content`, so llm_max_tokens must leave room
    # for both (a trivial prompt measured 230 reasoning tokens).
    sensenova_api_key: str = ""
    sensenova_base_url: str = "https://token.sensenova.cn/v1"
    sensenova_default_model: str = "sensenova-6.8-flash-lite"
    # ★ 60s 实测不足：sensenova 是推理模型，先吐 reasoning 再吐 content，
    #   供应链/营销这类带大上下文（inventory_diagnostic 等）的分析会超时，
    #   表现为 "provider 'sensenova' timed out"，随后 fallback 也失败，
    #   导致 ai_agent_runs 有记录但 agent_suggestions 永远为 0。
    #   180s 给推理模型留足时间；仍可通过 LLM_TIMEOUT_SECONDS 覆盖。
    llm_timeout_seconds: float = 180.0
    llm_max_tokens: int = 4000
    # Client-side concurrency cap for LLM calls. Without it, many agents
    # calling the gateway at once exceed the provider's per-minute rate
    # quota (Agnes returns 429 "inference exceeds tpm/rpm limit"). A low cap
    # throttles concurrency at the source so retries are less likely. (2026-11-16)
    llm_max_concurrent: int = 2

    # --- Vision (multimodal) routing ----------------------------------------
    # P0-5: vision must route to a model that genuinely reads images. The
    # default ``llm_provider`` (sensenova) and ``llm_fallback_provider``
    # (deepseek) both silently ignore ``image_url`` content parts 鈥?deepseek
    # even returns HTTP 200 鈥?so a vision call routed to them is a fake
    # success. These two settings pin the vision path to a verified model and
    # llm_gateway.VISION_CAPABLE refuses anything else. Verified 2026-10-05:
    # agnes-2.5-flash reports usage.prompt_tokens_details.image_tokens = 1024.
    vision_provider: str = "openai"
    vision_model: str = "agnes-2.5-flash"

    # --- Email / SMTP -------------------------------------------------------
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_use_tls: bool = True
    from_email: str = "noreply@nuotaooutdoor.com"
    from_name: str = "Nuotao Outdoor"
    # M2.5.5: internal recipient(s) notified of new B2B public enquiries.
    # Comma-separated list. Empty => notification is skipped gracefully (the
    # lead is still persisted; a notification_failed event is NOT raised just
    # for "no recipient configured" - that is an explicit configuration gap).
    b2b_lead_notify_emails: str | None = None
    # Public base URL for the internal AI OS console (for authenticated lead
    # detail links in notification emails). Never expose private leads via
    # unauthenticated URLs.
    console_base_url: str = "https://admin.nuotaooutdoor.com"

    # --- M5.1 Agent Runtime production hardening ------------------------------
    # Task queue: Redis Streams for Phase 1 (modular monolith; no Celery/Kafka).
    # ``task_queue_backend`` may be ``redis`` (default) or ``memory`` (tests).
    task_queue_backend: str = "redis"
    task_queue_stream: str = "nuotao:agent-tasks"
    task_queue_group: str = "nuotao:agent-worker"
    task_queue_retry_key: str = "nuotao:agent-retry"
    task_queue_maxlen: int = 2000
    task_queue_poll_ms: int = 2000
    task_queue_defer_delay: int = 2
    # Crash recovery: messages idle in the consumer-group PEL for longer than
    # this are reclaimed and reprocessed (the DB task row keeps it idempotent).
    task_queue_reclaim_idle_ms: int = 60000
    task_queue_reclaim_batch: int = 100
    # Reconcile: pending tasks whose enqueued_at is older than this are
    # re-enqueued by the sweeper (DB is the source of truth; the queue is an
    # accelerator). Crash window between DB commit and XADD is covered too.
    task_queue_reconcile_idle_seconds: int = 60
    # Message-level dedup (M5.3): stable per (task, attempt) identity held in
    # Redis with a TTL. This is an optimization on top of the DB guard - the
    # PostgreSQL task row remains the business source of truth.
    task_queue_dedup_key_prefix: str = "nuotao:agent-dedup"
    task_queue_dedup_ttl_seconds: int = 900
    worker_enabled: bool = False  # start the resident worker in the API lifespan
    worker_concurrency: int = 4
    worker_id: str = "worker-1"

    # --- M5.3 Worker registry / heartbeat (Redis-backed, no new tables) ------
    # A worker is considered dead when no heartbeat arrived for longer than
    # ``worker_heartbeat_timeout_seconds``. Keys expire after
    # ``worker_registry_ttl_seconds`` so crashed workers do not linger forever.
    worker_registry_prefix: str = "nuotao:agent-worker"
    worker_heartbeat_timeout_seconds: int = 30
    worker_heartbeat_interval_seconds: int = 10
    worker_registry_ttl_seconds: int = 120
    # Throttle ``agent.queue.worker_heartbeat`` events (they are audit rows).
    worker_heartbeat_event_interval_seconds: int = 60

    # --- M5.3 Queue health thresholds (config-driven, never hardcoded) --------
    queue_health_max_pending: int = 100
    queue_health_max_dead_letters: int = 50
    queue_health_oldest_pending_ms: int = 600000
    queue_health_oldest_running_ms: int = 600000
    queue_health_max_stale_workers: int = 0
    # --- M5.4 Alert Service thresholds (config-driven, never hardcoded) ----
    # An alert is opened when the live queue/worker/metric state crosses one
    # of these thresholds; the same problem keeps ONE active alert (dedup by
    # workspace + agent + alert_type + resource) until it is resolved.
    alert_queue_depth_threshold: int = 100
    alert_oldest_pending_age_ms: int = 600000
    alert_worker_dead_timeout_seconds: int = 60
    alert_failure_rate_threshold: float = 0.15
    alert_retry_rate_threshold: float = 0.50
    alert_dlq_growth_threshold: int = 10
    alert_llm_latency_threshold_ms: int = 30000
    alert_budget_warning_threshold: Decimal = Decimal("0.80")
    alert_approval_timeout_threshold_seconds: int = 3600
    alert_stats_window_minutes: int = 60
    alert_max_severity_queue_backlog: int = 200

    # Window (minutes) used for throughput / success / failure rates in stats.
    queue_stats_window_minutes: int = 60

    # --- M5.5 Agent Platform Productionization --------------------------------
    # Alert Scheduler: a resident background loop that runs the existing
    # ``evaluate_alerts()`` on a configurable interval. Empty scope lists mean
    # "all workspaces / all agents"; the scheduler is never a business action.
    agent_alert_scheduler_enabled: bool = True
    agent_alert_interval_seconds: int = 60
    alert_workspace_ids: list[str] = []
    alert_agent_ids: list[str] = []

    # Approval Center RBAC (M5.5). When enabled, approve/reject checks the
    # actor's workspace roles server-side (403 when the permission is missing).
    # A workspace with NO enabled roles stays in the legacy "any operator"
    # mode for backwards compatibility; production must configure roles.
    approval_rbac_enabled: bool = True

    # Approval SLA (M5.5): pending -> warning -> expired. Per-type rows in
    # ``agent_approval_slas`` override these defaults.
    approval_sla_enabled: bool = True

    # Actor identity (M5.8/M5.14). AUTHENTICATION_GAP: with ``body`` the
    # approval/audit actor is declared in the request body (staging-safe,
    # RBAC still enforced server-side). With ``header`` the actor MUST come
    # from a cryptographically verified RS256 JWT (Clerk, injected by
    # Cloudflare Access / a trusted proxy) - request body actors and raw
    # ``X-Actor`` values are never accepted. Secrets must never live here.
    actor_provider: str = "body"  # body | header
    actor_header_name: str = "X-Actor"  # deprecated legacy seam; unused in header mode

    # --- M5.14 Identity Foundation (STAGING ONLY) ----------------------------
    # Trusted identity header injected by Cloudflare Access / trusted proxy.
    # Its value MUST be a signed RS256 JWT (Clerk) - never a raw actor string.
    trusted_identity_header: str = "CF-Access-Jwt-Assertion"
    # Clerk JWKS / issuer / audience. Empty in dev: the header provider fails
    # closed (401) until staging identity is configured - there is NO fallback
    # to the request body actor. Defaults never hardcode a real Clerk URL.
    clerk_jwks_url: str = ""
    clerk_issuer: str = ""
    clerk_audience: str = ""
    jwt_clock_skew_seconds: int = 30
    jwks_cache_ttl_seconds: int = 300
    jwks_fetch_timeout_seconds: float = 5.0
    approval_default_warning_seconds: int = 3600
    approval_default_expire_seconds: int = 86400

    # --- R2-A Transactional Outbox ------------------------------------------
    # Business writes may enqueue an outbox row in the SAME transaction
    # (atomicity of business fact + event). The dispatcher publishes committed
    # rows to Redis Streams with at-least-once delivery; consumers deduplicate
    # via outbox_consumer_inbox. The resident dispatcher is DISABLED by default
    # so enabling 2.0 event flow is always an explicit, reversible operation.
    outbox_dispatcher_enabled: bool = False
    outbox_stream: str = "nuotao:outbox"
    outbox_maxlen: int = 20000
    outbox_batch_size: int = 100
    outbox_lease_seconds: int = 60
    outbox_max_attempts: int = 5
    outbox_retry_base_seconds: int = 2
    outbox_retry_max_seconds: int = 300
    outbox_dispatcher_interval_seconds: int = 5

    # --- R2-B Goods Receipt -------------------------------------------------
    # The single sanctioned path that increases warehouse stock from
    # procurement. Disabled by default so turning the receipt flow on is always
    # an explicit, reversible operation; while disabled the new endpoint
    # responds 503 and the legacy status-only endpoints keep their old
    # behaviour. When enabled, legacy status-only receipt endpoints are refused
    # so stock can no longer change without a real Goods Receipt.
    goods_receipt_inventory_enabled: bool = False

    # --- R2-C Unified OMS (read-only projection) ----------------------------
    # The OMS is a read-only view over the authoritative B2C/B2B order systems:
    # it never writes orders, payments, refunds, inventory, EventLog or Outbox.
    # Disabled by default; a missing or malformed value must never enable it
    # (pydantic bool parsing only accepts explicit truthy values).
    oms_read_enabled: bool = False
    # Hard cap on the requested offset: the read model merges two sources in
    # memory, so unbounded deep paging would be a resource risk.
    oms_read_max_offset: int = 10000
    oms_read_max_limit: int = 200
    # R2-C B2-A: bounded CSV export. ``max_rows`` is the TOTAL across both
    # sources (never per-source); exceeding it returns 400 instead of silently
    # truncating. ``batch_size`` is the read page size used to stay bounded.
    oms_export_max_rows: int = 10000
    oms_export_batch_size: int = 500

    # Default agent policies (config-driven; overridable per agent in the DB).
    agent_default_execution_timeout: int = 300
    agent_default_approval_timeout: int = 86400
    agent_default_max_concurrent: int = 3
    agent_default_max_context_size: int = 20000
    agent_default_retry_policy: str = "standard"
    agent_default_monthly_budget: Decimal = Decimal("100.00")
    agent_default_max_cost_per_execution: Decimal = Decimal("5.00")
    agent_default_budget_alert_threshold: Decimal = Decimal("0.80")

    # Default "standard" retry policy (per-workspace, versioned).
    retry_standard_max_attempts: int = 3
    retry_standard_backoff_base: int = 2
    retry_standard_backoff_multiplier: Decimal = Decimal("2.0")
    retry_standard_max_backoff: int = 60

    # --- Cache / Redis 缂撳瓨閰嶇疆 ---
    cache_enabled: bool = True
    cache_max_connections: int = 20
    cache_default_ttl: int = 300  # 5 鍒嗛挓

    # --- Supply Chain / Procurement 渚涘簲閾句笌閲囪喘鎴愭湰 -----------------------
    # 浜у搧鎴愭湰琛ㄧ己澶辨椂鐨勫厹搴曢噰璐垚鏈瘮渚嬶紙鍞环鐨勭櫨鍒嗘瘮锛夛紝浠呯敤浜庢棤鎴愭湰璁板綍鐨勫晢鍝?
    procurement_fallback_cost_ratio: Decimal = Decimal("0.40")
    # 榛樿鍥藉唴杩愯垂锛堥噰璐崟缁村害锛屼骇鍝佹垚鏈〃涓棤 domestic_shipping 鏃朵娇鐢級
    procurement_default_domestic_shipping: Decimal = Decimal("5.00")
    # 閲囪喘鍗曡嚜鍔ㄧ敓鎴愬紑鍏筹紙璁㈠崟鏀粯鍚庢槸鍚﹁嚜鍔ㄥ垱寤洪噰璐崟锛?
    procurement_auto_create_on_payment: bool = True

    # --- EDM / Email Marketing 閭欢钀ラ攢瀹夊叏鎺у埗 ---------------------------
    # 鍏ㄥ眬钀ラ攢閭欢鍙戦€佸紑鍏筹紝榛樿鍏抽棴锛圙DPR鍚堣锛氶粯璁ょ姝㈠彂閫佽惀閿€閭欢锛?
    edm_send_enabled: bool = False
    # EDM 榛樿 dry-run 妯″紡锛堝彧璁板綍涓嶅疄闄呭彂閫侊級
    edm_dry_run_default: bool = True
    # 24灏忔椂鍘婚噸绐楀彛锛堝皬鏃讹級锛屽悓涓€鏀朵欢浜哄悓涓€娲诲姩24灏忔椂鍐呬笉閲嶅鍙戦€?
    edm_dedup_window_hours: int = 24
    # EDM 鍙戦€佹渶澶ч噸璇曟鏁?
    edm_max_retries: int = 3
    # EDM 閭欢鏈嶅姟鎻愪緵鍟嗭紙smtp/sendgrid/mailgun/resend锛屾湭閰嶇疆鏃朵笉鍙戦€侊級
    edm_provider: str = ""

    # --- M6 Image Generation (pluggable gateway, cost-guarded) --------------
    # Default model: doubao-seedream-4-0-250828 (Volcengine Ark, 200 free images quota, 楼0.20/img).
    image_gen_default_model: str = "doubao-seedream-4-0-250828"
    image_gen_monthly_budget_cny: Decimal = Decimal("100.00")
    image_gen_high_cost_threshold_cny: Decimal = Decimal("0.15")
    image_gen_storage_dir: str = "data/generated_images"
    image_gen_timeout_seconds: float = 60.0
    image_gen_max_retries: int = 2

    # --- BUG #20: Object Storage / CDN for generated images -----------------
    # When OSS_ENABLED=true, generated images are uploaded to the configured
    # bucket and image_url is replaced with the public CDN URL.
    # Supports S3-compatible services (AWS S3, Alibaba OSS, Tencent COS, MinIO).
    OSS_ENABLED: bool = False
    OSS_ENDPOINT: str = ""
    OSS_BUCKET: str = ""
    OSS_ACCESS_KEY: str = ""
    OSS_SECRET_KEY: str = ""
    OSS_PUBLIC_BASE_URL: str = ""
    OSS_IMAGE_PREFIX: str = "generated-images"

    # Image generation API keys (read from .env; never hardcode).
    dashscope_api_key: str = ""
    dashscope_workspace_id: str = ""
    volcengine_api_key: str = ""
    volcengine_ark_endpoint: str = ""
    volc_accesskey: str = ""
    volc_secretkey: str = ""

    # --- Database Backup (auto daily backup, Neon PostgreSQL) ---------------
    backup_dir: str = "backups/database"
    backup_retention_days: int = 30
    backup_max_files: int = 30
    backup_scheduler_enabled: bool = True
    backup_scheduler_hour: int = 2  # 0-23
    backup_scheduler_minute: int = 0  # 0-59

    @property
    def is_production(self) -> bool:
        """Return True when running in a production environment."""
        return self.environment == "production"

    @property
    def webhook_secret_is_insecure(self) -> bool:
        """True if the WooCommerce webhook secret is empty or the insecure dev default.

        Production must fail closed (reject webhooks) when this is True, because a
        known default secret lets attackers forge valid HMAC-SHA256 signatures.
        """
        s = self.woocommerce_webhook_secret.strip()
        return (not s) or s == INSECURE_WEBHOOK_SECRET_DEFAULT


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings singleton."""
    return Settings()


settings = get_settings()
