"""OS-P1-3: trace_id present in the unified JSON response *body*.

Closes the observability gap where the trace_id was only written to the
``X-Trace-Id`` response *header*; the JSON body carried no trace_id, so a
client that reads only the body (per AGENTS.md 2.4 unified response contract)
could not correlate a request without parsing headers.

The trace middleware now injects a top-level ``trace_id`` into every
``application/json`` response body across all four response paths:
success, business/validation error, HTTP exception, and unexpected exception.
The body value always equals the ``X-Trace-Id`` header, is generated exactly
once per request, and existing body fields are preserved (no client break).
"""

from fastapi.testclient import TestClient

from app.main import app

TRACE_HEADER = "X-Trace-Id"


def _assert_trace_consistency(response) -> str:
    """Shared assertions: header present, body trace_id present and equal."""
    header_trace = response.headers.get(TRACE_HEADER)
    assert header_trace, "X-Trace-Id response header must be present"
    body = response.json()
    assert isinstance(body, dict), "JSON body must be an object"
    assert body.get("trace_id") == header_trace, (
        "response body trace_id must equal the X-Trace-Id header"
    )
    return header_trace


def test_success_response_body_contains_trace_id(client: TestClient) -> None:
    """Success path: GET / carries trace_id in both header and body."""
    response = client.get("/")
    assert response.status_code == 200
    trace = _assert_trace_consistency(response)
    # existing fields preserved
    body = response.json()
    assert body["service"] == "Nuotao AI OS"
    assert body["trace_id"] == trace


def test_validation_error_body_contains_trace_id(client: TestClient) -> None:
    """Business/validation error path (422) carries trace_id in the body."""
    # Trigger a RequestValidationError against a real endpoint that requires a
    # path/body field. Use the showcase lead endpoint with an empty body.
    response = client.post("/api/v1/b2b-showcase/leads", json={})
    assert response.status_code == 422
    _assert_trace_consistency(response)


def test_http_not_found_body_contains_trace_id(client: TestClient) -> None:
    """HTTP exception path (404) carries trace_id in the body."""
    response = client.get("/api/v1/definitely-not-a-route-xyz")
    assert response.status_code == 404
    _assert_trace_consistency(response)


def test_trace_id_generated_once_per_request(client: TestClient) -> None:
    """Each request gets its own trace_id (not shared/reused across requests)."""
    first = client.get("/").json()["trace_id"]
    second = client.get("/").json()["trace_id"]
    assert first and second
    assert first != second


def test_existing_body_fields_not_broken_by_trace_injection(client: TestClient) -> None:
    """Injection must not remove or rename existing response fields."""
    response = client.get("/")
    body = response.json()
    # The root endpoint's original keys are all still present.
    assert set(body) >= {"service", "version", "environment", "docs", "trace_id"}


def test_trace_id_forwarded_from_client_header(client: TestClient) -> None:
    """A client-supplied X-Trace-Id is forwarded (not regenerated) in the body."""
    supplied = "forwarded-trace-abc123"
    response = client.get("/", headers={TRACE_HEADER: supplied})
    assert response.status_code == 200
    body = response.json()
    assert body["trace_id"] == supplied
    assert response.headers[TRACE_HEADER] == supplied
