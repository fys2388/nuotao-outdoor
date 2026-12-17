"""Nuotao AI OS backend entrypoint.

Exposes the FastAPI application with:
- ``GET /``: service information
- ``GET /api/v1/healthz``: liveness probe (no dependencies)
- ``GET /api/v1/readyz``: readiness probe (PostgreSQL + Redis checks)
"""

import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

# Disable proxy environment variables globally to avoid httpx URL parsing issues
# on Windows where proxy settings may contain special characters that
# httpx's URL parser cannot handle (e.g., InvalidURL: Invalid port ':1]').
os.environ["HTTP_PROXY"] = ""
os.environ["HTTPS_PROXY"] = ""
os.environ["NO_PROXY"] = "*"

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import api_router
from app.core.actor import ActorResolutionError
from app.core.config import get_settings
from app.core.identity import (
    JwtAuthenticationError,
    PermissionDeniedError,
    WorkspaceAccessError,
)
from app.core.logging import setup_logging
from app.core.metrics import setup_metrics
from app.core.redis import create_redis_client
from app.core.tracing import (
    TRACE_ID_HEADER,
    new_trace_id,
    reset_trace_id,
    set_trace_id,
)
from app.services.order_status_service import OrderStatusError

setup_logging()

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application lifecycle: Redis client (Worker/Scheduler disabled for API stability)."""
    app.state.redis = create_redis_client()

    # Register M6 e-commerce capability tool handlers in the tool gateway.
    from app.services.m6_tool_registry import register_m6_tool_handlers
    register_m6_tool_handlers()

    # Start database backup scheduler (daily at configured time).
    from app.services.database_backup_service import get_backup_service
    backup_service = get_backup_service()
    app.state.backup_service = backup_service
    if settings.backup_scheduler_enabled:
        await backup_service.start_scheduler(
            hour=settings.backup_scheduler_hour,
            minute=settings.backup_scheduler_minute,
        )

    # NOTE: Worker + Scheduler temporarily disabled in-process for API stability.
    # Run them separately via run_worker.py when Redis Stream support is available.
    try:
        yield
    finally:
        if settings.backup_scheduler_enabled:
            await backup_service.stop_scheduler()
        await app.state.redis.aclose()


# Bump on each release; not read from .env to avoid drift between dev and prod.
APP_VERSION = "1.0.0"

# Rate limiting configuration
from slowapi.errors import RateLimitExceeded

from app.core.rate_limit import limiter, rate_limit_exceeded_handler

app = FastAPI(
    title=settings.app_name,
    version=APP_VERSION,
    description="Nuotao AI OS - 户外电商智能运营系统 API 接口文档",
    lifespan=lifespan,
    docs_url="/docs" if not settings.is_production else None,
    redoc_url="/redoc" if not settings.is_production else None,
    swagger_ui_parameters={
        "lang": "zh-CN",
        "docExpansion": "list",
        "defaultModelsExpandDepth": 1,
        "displayRequestDuration": True,
        "showExtensions": True,
    },
)

# Add rate limiter to app state
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

# Auth audit logging middleware
from app.middleware.auth_audit import AuthAuditMiddleware

app.add_middleware(AuthAuditMiddleware)

# CORS 中间件配置 - 允许前端跨域访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
        "https://nuotaooutdoor.com",
        "https://www.nuotaooutdoor.com",
        # B2B portal is a static SPA on Cloudflare Pages; it calls the backend
        # cross-origin on the console origin.
        "https://b2b.nuotaooutdoor.com",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Trace-Id"],
)

app.include_router(api_router, prefix=settings.api_prefix)

# Set up Prometheus metrics (middleware + /metrics endpoint)
setup_metrics(app)

# M5.4 Runtime Console (static pages under /agent-runtime). The directory is
# served as-is when it exists; check_dir=False keeps the API usable in
# environments where the frontend folder is absent.
_runtime_console_dir = Path(__file__).resolve().parents[2] / "frontend" / "agent-runtime"
app.mount(
    "/agent-runtime",
    StaticFiles(directory=str(_runtime_console_dir), html=True, check_dir=False),
    name="runtime-console",
)

# Ops Dashboard 运营监控中心（直接返回 HTML 内容，不依赖静态文件目录）
_ops_dashboard_html = None
_ops_dashboard_file = Path(__file__).resolve().parent.parent / "frontend" / "ops-dashboard" / "index.html"

@app.get("/api/v1/ops-dashboard/", include_in_schema=False)
async def ops_dashboard() -> Response:
    """返回运营监控中心 HTML 页面。"""
    global _ops_dashboard_html
    if _ops_dashboard_html is None:
        try:
            _ops_dashboard_html = _ops_dashboard_file.read_text(encoding="utf-8")
        except Exception:
            _ops_dashboard_html = "<html><body><h1>Ops Dashboard not found</h1></body></html>"
    return Response(content=_ops_dashboard_html, media_type="text/html; charset=utf-8")


@app.exception_handler(RequestValidationError)
async def _request_validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """BUG #7 修复：统一 validation error 响应格式。

    FastAPI 默认的 RequestValidationError 返回 {"detail": [...]}，但前端
    拦截器（axios / fetch）经常把这个格式误判为"empty body"（因为 detail
    是嵌套数组而非字符串），导致用户看到"未知错误"或空白提示。

    改为统一格式：{"code": "VALIDATION_ERROR", "message": <中文可读消息>,
    "details": [...原始错误...]}。message 是第一个错误的用户可读中文翻译。
    """
    messages: list[str] = []
    for err in exc.errors():
        loc = err.get("loc", [])
        field = ".".join(str(p) for p in loc[1:]) if len(loc) > 1 else "body"
        msg = err.get("msg", "invalid")
        # Pydantic 常见错误翻译
        if msg == "field required":
            cn = f"字段「{field}」必填"
        elif msg == "value is not a valid list":
            cn = f"字段「{field}」必须是数组"
        elif msg == "value is not a valid integer":
            cn = f"字段「{field}」必须是整数"
        elif msg.startswith("String should have at least"):
            cn = f"字段「{field}」长度不足：{msg}"
        else:
            cn = f"字段「{field}」：{msg}"
        messages.append(cn)

    first_msg = messages[0] if messages else "请求参数校验失败"
    return JSONResponse(
        status_code=422,
        content={
            "code": "VALIDATION_ERROR",
            "message": first_msg,
            # 兼容旧前端：`frontend/src/pages/*.tsx` 里 10 处仍在读 `err.detail`
            # （例如 Products.tsx:203、PurchaseOrders.tsx:102）。等 P1 前端改造
            # 完成后可移除，届时前端统一读 `message`。
            "detail": first_msg,
            "details": messages,
        },
    )


@app.exception_handler(ActorResolutionError)
async def _actor_resolution_error_handler(request: Request, exc: ActorResolutionError) -> Response:
    """Map actor resolution failures (missing/invalid body actor, body mode)."""
    return Response(
        status_code=400,
        media_type="application/json",
        content=json.dumps({"detail": str(exc), "code": "ACTOR_RESOLUTION"}),
    )


@app.exception_handler(JwtAuthenticationError)
async def _jwt_auth_error_handler(request: Request, exc: JwtAuthenticationError) -> Response:
    """Map identity-token failures to 401 (never a body-actor fallback)."""
    return Response(
        status_code=401,
        media_type="application/json",
        content=json.dumps({"detail": str(exc), "code": "IDENTITY_AUTH"}),
    )


@app.exception_handler(WorkspaceAccessError)
async def _workspace_access_error_handler(request: Request, exc: WorkspaceAccessError) -> Response:
    """Map identity workspace failures to 403."""
    return Response(
        status_code=403,
        media_type="application/json",
        content=json.dumps({"detail": str(exc), "code": "WORKSPACE_ACCESS"}),
    )


@app.exception_handler(OrderStatusError)
async def _order_status_error_handler(
    request: Request, exc: OrderStatusError
) -> Response:
    """Map an order-status failure to the status it declares.

    The service owns the mapping (``http_status`` on each error), so the API
    layer never re-implements a business rule: 409 for a rejected transition or
    a stale/duplicated request, 404 for an absent or foreign-workspace order,
    422 for a bad status or missing business input, 403 for a non-human actor.
    """
    return Response(
        status_code=exc.http_status,
        media_type="application/json",
        content=json.dumps({"detail": str(exc), "code": exc.code}),
    )


@app.exception_handler(PermissionDeniedError)
async def _permission_denied_error_handler(
    request: Request, exc: PermissionDeniedError
) -> Response:
    """Map permission failures to 403."""
    return Response(
        status_code=403,
        media_type="application/json",
        content=json.dumps({"detail": str(exc), "code": "PERMISSION_DENIED"}),
    )


@app.middleware("http")
async def trace_middleware(request: Request, call_next) -> Response:
    """Attach a trace_id to every request (forwarded or generated).

    The trace_id is written to the ``X-Trace-Id`` response header and, for JSON
    bodies, injected as a top-level ``trace_id`` field so the unified response
    contract (AGENTS.md 2.4) holds across success, business-error, HTTP-exception
    and unexpected-exception paths. Existing body fields are preserved; the
    header remains the authoritative source and is never overwritten by a body
    value.
    """
    trace_id = request.headers.get(TRACE_ID_HEADER) or new_trace_id()
    token = set_trace_id(trace_id)
    try:
        response = await call_next(request)
    except Exception as exc:
        import logging
        logger = logging.getLogger("app")
        logger.error(f"Middleware caught exception: {type(exc).__name__}: {exc}", exc_info=True)
        raise
    finally:
        reset_trace_id(token)
    response.headers[TRACE_ID_HEADER] = trace_id
    response = await _inject_trace_id_into_body(response, request, trace_id)
    return response


# Liveness/readiness probes have a strict, stable body contract that load
# balancers and monitors parse. Never inject trace_id into them.
_TRACE_BODY_SKIP_PATHS = frozenset({"/api/v1/healthz", "/api/v1/readyz"})

# These endpoints return *business* trace data: their top-level ``trace_id`` is
# the trace being queried, not the envelope of the current request. Rewriting it
# would corrupt the payload, so the envelope injection is skipped here too.
_TRACE_BODY_SKIP_PREFIXES = ("/api/v1/agent-traces/",)


def _without_content_length(headers) -> dict[str, str]:
    """Drop the stale Content-Length so Response recomputes it for the new body.

    ``_inject_trace_id_into_body`` rewrites the JSON body, which changes its
    byte length. Rebuilding the response with the original headers would keep
    the old ``Content-Length`` (Starlette only recomputes it when the header is
    absent), so the server would send fewer bytes than it announced and uvicorn
    raises ``Response content longer than Content-Length``. Every other header
    is preserved verbatim.
    """
    return {k: v for k, v in headers.items() if k.lower() != "content-length"}


async def _inject_trace_id_into_body(
    response: Response, request: Request, trace_id: str
) -> Response:
    """Inject ``trace_id`` into a JSON response body (idempotent).

    ``call_next`` returns a *streaming* response whose body is not yet buffered,
    so we must consume the body iterator, parse the JSON, inject ``trace_id`` and
    rebuild the response. Only ``application/json`` responses are touched; HTML,
    file and streaming responses pass through unchanged. Because consuming the
    iterator exhausts it, the body is ALWAYS rebuilt from the buffered bytes —
    otherwise non-dict JSON bodies (e.g. top-level lists) would come back empty.
    Existing body fields are preserved and ``trace_id`` is only added to objects
    when absent, so current API clients are unaffected.

    Health/readiness probes are excluded: their minimal body (``{"status": ...}``)
    is a stable contract consumed by load balancers and monitors.
    """
    if request.url.path in _TRACE_BODY_SKIP_PATHS or request.url.path.startswith(
        _TRACE_BODY_SKIP_PREFIXES
    ):
        return response

    content_type = response.headers.get("content-type", "")
    if "application/json" not in content_type:
        return response

    raw = b""
    async for chunk in response.body_iterator:
        raw += chunk

    payload: object
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        payload = None  # malformed/empty body — rebuild as-is below

    if isinstance(payload, dict):
        # The header is authoritative: overwrite any downstream value so the
        # body can never disagree with ``X-Trace-Id``.
        payload["trace_id"] = trace_id
        new_body = json.dumps(payload).encode("utf-8")
    else:
        # Top-level list / scalar / malformed JSON — pass through untouched.
        new_body = raw

    rebuilt = Response(
        content=new_body,
        status_code=response.status_code,
        media_type="application/json",
        headers=_without_content_length(response.headers),
        background=response.background,
    )
    # Keep the authoritative header value (Response.__init__ would not unset it,
    # but be explicit so header and body can never diverge).
    rebuilt.headers[TRACE_ID_HEADER] = trace_id
    return rebuilt


# ---------------------------------------------------------------------------
# OpenAPI security schemes for Swagger UI Authorize button
# ---------------------------------------------------------------------------
# Two authentication modes are documented:
# - ApiKeyAuth (X-Actor header): development body-actor mode (ACTOR_PROVIDER=body)
# - BearerAuth (Authorization: Bearer <JWT>): production identity mode (ACTOR_PROVIDER=header)
# These are documentation-only; actual enforcement lives in app/core/actor.py
# and app/api/deps.py. Adding them here makes the Swagger UI "Authorize"
# button appear so operators can pre-fill credentials for endpoint testing.
@app.get("/", summary="Service information", tags=["meta"])
async def root() -> dict[str, str]:
    """Return basic service metadata for operators."""
    return {
        "service": settings.app_name,
        "version": APP_VERSION,
        "environment": settings.environment,
        "docs": "/docs",
    }


def _custom_openapi() -> dict:
    """Inject securitySchemes into the generated OpenAPI spec."""
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi

    schema = get_openapi(
        title=app.title,
        version=app.version,
        openapi_version=app.openapi_version,
        description=app.description,
        routes=app.routes,
    )
    schema.setdefault("components", {}).setdefault("securitySchemes", {})
    schema["components"]["securitySchemes"]["ApiKeyAuth"] = {
        "type": "apiKey",
        "in": "header",
        "name": "X-Actor",
        "description": "开发模式（ACTOR_PROVIDER=body）：在请求头中声明操作者身份。"
        "使用任意安全标识符（如 'dev-user-001'）。也可以在请求体中以 'actor' 字段提供。\n"
        "Development mode (ACTOR_PROVIDER=body): actor identity declared in request header. "
        "Use any safe identifier (e.g. 'dev-user-001'). Also accepted in request body as 'actor'.",
    }
    schema["components"]["securitySchemes"]["BearerAuth"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
        "description": "生产模式（ACTOR_PROVIDER=header）：来自 Clerk 的 RS256 签名 JWT，"
        "携带在受信身份头中（默认为 CF-Access-Jwt-Assertion）。"
        "需要配置 CLERK_JWKS_URL、CLERK_ISSUER、CLERK_AUDIENCE。\n"
        "Production mode (ACTOR_PROVIDER=header): RS256-signed JWT from Clerk, "
        "carried in the trusted identity header (CF-Access-Jwt-Assertion by default). "
        "Requires CLERK_JWKS_URL, CLERK_ISSUER, CLERK_AUDIENCE configured.",
    }
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi  # type: ignore[method-assign]


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.environ.get("API_PORT", "8000")), reload=True)
