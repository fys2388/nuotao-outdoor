"""L3 regression tests: trace middleware must keep Content-Length consistent.

``_inject_trace_id_into_body`` rewrites JSON bodies, which changes their byte
length. Rebuilding the response with the original headers used to keep the old
``Content-Length``, so uvicorn raised ``Response content longer than
Content-Length`` for every JSON response (including ``/auth/login``).

``BaseHTTPMiddleware.call_next`` returns a *streaming* response carrying the
downstream headers, so these tests model that with ``StreamingResponse``.
"""

from __future__ import annotations

import json

from starlette.requests import Request
from starlette.responses import StreamingResponse

from app.main import (
    TRACE_ID_HEADER,
    _inject_trace_id_into_body,
    _without_content_length,
    trace_middleware,
)


def _request(path: str = "/api/v1/orders") -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": [],
        "query_string": b"",
        "server": ("test", 80),
        "client": ("test", 123),
        "scheme": "http",
    }
    return Request(scope)


def _streaming(body: bytes, media_type: str = "application/json", extra=None):
    """Model what BaseHTTPMiddleware hands to ``call_next`` callers."""

    async def _gen():
        yield body

    headers = {"content-length": str(len(body))}
    if extra:
        headers.update(extra)
    return StreamingResponse(_gen(), media_type=media_type, headers=headers)


async def _collect(response) -> bytes:
    """Read a response body whether it is streaming or already buffered."""

    if hasattr(response, "body_iterator"):
        return b"".join([chunk async for chunk in response.body_iterator])
    return response.body


async def test_json_body_content_length_recomputed():
    response = _streaming(b'{"status":"ok"}')
    rebuilt = await _inject_trace_id_into_body(response, _request(), "trace-1")
    body = await _collect(rebuilt)

    assert rebuilt.headers["content-length"] == str(len(body))
    assert json.loads(body)["trace_id"] == "trace-1"


async def test_body_grows_but_header_follows():
    original = b'{"a":1}'
    response = _streaming(original)
    rebuilt = await _inject_trace_id_into_body(response, _request(), "t" * 32)
    body = await _collect(rebuilt)

    assert len(body) > len(original)
    assert rebuilt.headers["content-length"] == str(len(body))


async def test_non_json_passthrough_unchanged():
    response = _streaming(b"<html></html>", media_type="text/html")
    rebuilt = await _inject_trace_id_into_body(response, _request(), "t")
    body = await _collect(rebuilt)

    assert body == b"<html></html>"
    assert rebuilt.headers["content-length"] == str(len(body))


async def test_skip_paths_not_injected():
    response = _streaming(b'{"status":"ok"}')
    rebuilt = await _inject_trace_id_into_body(
        response, _request("/api/v1/healthz"), "t"
    )
    body = await _collect(rebuilt)

    assert b"trace_id" not in body
    assert rebuilt.headers["content-length"] == str(len(body))


async def test_empty_body_length_zero():
    response = _streaming(b"")
    rebuilt = await _inject_trace_id_into_body(response, _request(), "t")
    body = await _collect(rebuilt)

    assert body == b""
    assert rebuilt.headers["content-length"] == "0"


async def test_other_headers_preserved():
    response = _streaming(b'{"ok":true}', extra={"x-custom": "keep-me"})
    rebuilt = await _inject_trace_id_into_body(response, _request(), "t")
    await _collect(rebuilt)

    assert rebuilt.headers["x-custom"] == "keep-me"
    assert rebuilt.headers[TRACE_ID_HEADER] == "t"


async def test_top_level_list_passthrough():
    response = _streaming(b"[1,2,3]")
    rebuilt = await _inject_trace_id_into_body(response, _request(), "t")
    body = await _collect(rebuilt)

    assert json.loads(body) == [1, 2, 3]
    assert rebuilt.headers["content-length"] == str(len(body))


async def test_malformed_json_passthrough():
    response = _streaming(b"not-json")
    rebuilt = await _inject_trace_id_into_body(response, _request(), "t")
    body = await _collect(rebuilt)

    assert body == b"not-json"
    assert rebuilt.headers["content-length"] == str(len(body))


def test_without_content_length_is_case_insensitive():
    headers = {"Content-Length": "10", "X-A": "1", "content-length": "20"}
    result = _without_content_length(headers)

    assert result == {"X-A": "1"}


# ---------------------------------------------------------------------------
# Middleware-combination coverage (trace-only / metrics-only / both)
# ---------------------------------------------------------------------------


def _build_app(*, trace: bool, metrics: bool):
    """Minimal app with the requested middlewares and a JSON + error route."""

    from fastapi import FastAPI, HTTPException

    from app.core.metrics import metrics_middleware

    app = FastAPI()
    if trace:
        app.middleware("http")(trace_middleware)
    if metrics:
        app.middleware("http")(metrics_middleware)

    @app.get("/api/v1/sample")
    async def sample() -> dict[str, int]:
        return {"value": 1}

    @app.get("/api/v1/boom")
    async def boom() -> dict[str, int]:
        raise HTTPException(status_code=418, detail="teapot")

    return app


async def _get(app, path: str):
    import httpx

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


async def _assert_length_matches(response):
    declared = response.headers.get("content-length")
    assert declared is not None, "response is missing content-length"
    assert int(declared) == len(response.content), (
        f"content-length {declared} != body {len(response.content)}"
    )


async def test_trace_only_middleware():
    response = await _get(_build_app(trace=True, metrics=False), "/api/v1/sample")

    assert response.status_code == 200
    assert response.json()["trace_id"]
    assert response.headers[TRACE_ID_HEADER]
    await _assert_length_matches(response)


async def test_metrics_only_middleware():
    response = await _get(_build_app(trace=False, metrics=True), "/api/v1/sample")

    assert response.status_code == 200
    assert "trace_id" not in response.json()
    await _assert_length_matches(response)


async def test_trace_and_metrics_combined():
    response = await _get(_build_app(trace=True, metrics=True), "/api/v1/sample")

    assert response.status_code == 200
    assert response.json()["trace_id"]
    await _assert_length_matches(response)


async def test_http_exception_response_keeps_length_consistent():
    response = await _get(_build_app(trace=True, metrics=True), "/api/v1/boom")

    assert response.status_code == 418
    assert response.json()["detail"] == "teapot"
    await _assert_length_matches(response)


# ---------------------------------------------------------------------------
# Rebuild boundary: status code, background, Transfer-Encoding
# ---------------------------------------------------------------------------


async def test_rebuild_preserves_status_code_and_background():
    from starlette.background import BackgroundTask

    called: list[str] = []

    async def _bg() -> None:
        called.append("ran")

    response = _streaming(b'{"ok":true}')
    response.status_code = 201
    response.background = BackgroundTask(_bg)

    rebuilt = await _inject_trace_id_into_body(response, _request(), "t")

    assert rebuilt.status_code == 201
    assert rebuilt.background is not None


async def test_rebuild_does_not_leave_transfer_encoding_conflict():
    """A buffered rebuild must not announce chunked transfer encoding.

    ``BaseHTTPMiddleware`` hands over a ``StreamingResponse`` that carries no
    ``Transfer-Encoding`` (uvicorn decides framing when sending), so a rebuilt
    buffered body must expose ``Content-Length`` only. A hand-crafted
    ``Transfer-Encoding`` header is out of scope for this minimal fix.
    """

    response = _streaming(b'{"a":1}')
    rebuilt = await _inject_trace_id_into_body(response, _request(), "t")
    body = await _collect(rebuilt)

    assert rebuilt.headers["content-length"] == str(len(body))
    assert "transfer-encoding" not in rebuilt.headers


# ---------------------------------------------------------------------------
# P81-1: body trace_id must always equal the X-Trace-Id header
# ---------------------------------------------------------------------------


async def test_body_gets_trace_id_when_downstream_omits_it():
    response = _streaming(b'{"status":"ok"}')
    rebuilt = await _inject_trace_id_into_body(response, _request(), "header-id")
    body = await _collect(rebuilt)

    assert json.loads(body)["trace_id"] == "header-id"
    assert rebuilt.headers[TRACE_ID_HEADER] == "header-id"


async def test_body_keeps_trace_id_when_downstream_matches():
    response = _streaming(b'{"status":"ok","trace_id":"header-id"}')
    rebuilt = await _inject_trace_id_into_body(response, _request(), "header-id")
    body = await _collect(rebuilt)

    assert json.loads(body)["trace_id"] == "header-id"


async def test_body_trace_id_overwritten_when_downstream_disagrees():
    """A stale downstream value must never win over the header."""

    response = _streaming(b'{"status":"ok","trace_id":"stale-id"}')
    rebuilt = await _inject_trace_id_into_body(response, _request(), "header-id")
    body = await _collect(rebuilt)

    assert json.loads(body)["trace_id"] == "header-id"
    assert rebuilt.headers[TRACE_ID_HEADER] == "header-id"


# ---------------------------------------------------------------------------
# P81-2 / P81-3: exception, probe, header and middleware compatibility
# ---------------------------------------------------------------------------


def _build_probe_app(*, trace: bool = True, metrics: bool = True):
    from fastapi import FastAPI, HTTPException

    from app.core.metrics import metrics_middleware

    app = FastAPI()
    if trace:
        app.middleware("http")(trace_middleware)
    if metrics:
        app.middleware("http")(metrics_middleware)

    @app.get("/api/v1/sample")
    async def sample() -> dict[str, int]:
        return {"value": 1}

    @app.get("/api/v1/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/v1/readyz")
    async def readyz() -> dict[str, str]:
        return {"status": "ready"}

    @app.get("/api/v1/boom")
    async def boom() -> dict[str, int]:
        raise HTTPException(status_code=500, detail="kaboom")

    @app.get("/api/v1/crash")
    async def crash() -> dict[str, int]:
        raise RuntimeError("unexpected")

    return app


async def test_probes_keep_strict_body_contract():
    app = _build_probe_app()

    for path, expected in (("/api/v1/healthz", "ok"), ("/api/v1/readyz", "ready")):
        response = await _get(app, path)
        assert response.status_code == 200
        payload = response.json()
        assert payload == {"status": expected}
        assert "trace_id" not in payload
        await _assert_length_matches(response)


async def test_http_500_response_is_traced_and_length_consistent():
    response = await _get(_build_probe_app(), "/api/v1/boom")

    assert response.status_code == 500
    assert response.json()["trace_id"]
    await _assert_length_matches(response)


async def test_unexpected_exception_yields_consistent_500():
    """An unexpected exception yields a plain-text 500.

    ``ServerErrorMiddleware`` renders that response *outside* the trace
    middleware, so neither a JSON body rewrite nor an ``X-Trace-Id`` header is
    expected here. What must hold is that the 500 still has a consistent
    ``Content-Length`` and does not break the middleware chain.
    """

    response = await _get(_build_probe_app(), "/api/v1/crash")

    assert response.status_code == 500
    await _assert_length_matches(response)


async def test_rebuild_preserves_content_type_and_encoding():
    response = _streaming(
        b'{"ok":true}',
        extra={"content-encoding": "identity", "x-custom": "keep"},
    )
    rebuilt = await _inject_trace_id_into_body(response, _request(), "t")
    body = await _collect(rebuilt)

    assert rebuilt.headers["content-type"].startswith("application/json")
    assert rebuilt.headers["content-encoding"] == "identity"
    assert rebuilt.headers["x-custom"] == "keep"
    assert rebuilt.headers["content-length"] == str(len(body))


async def test_trace_metrics_middleware_combination_keeps_body_and_header_aligned():
    response = await _get(_build_probe_app(trace=True, metrics=True), "/api/v1/sample")

    assert response.status_code == 200
    body_trace = response.json()["trace_id"]
    assert body_trace == response.headers[TRACE_ID_HEADER]
    await _assert_length_matches(response)
