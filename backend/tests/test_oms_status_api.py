"""Phase 1-B1 — order status API: identity, permission, idempotency, errors.

Every case goes through HTTP so the FastAPI layer, the trusted Principal
dependency, the service permission chain and the exception mapping are all
exercised together. The unit-level guarantees live in
``test_order_status_service.py``; this file proves they survive the API.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1.endpoints.auth import get_current_user, get_current_workspace_id
from app.core.database import get_db
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.main import app
from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.outbox import OutboxEvent
from app.schemas.user import UserResponse

WORKSPACE = DEFAULT_WORKSPACE_ID
OTHER_WORKSPACE = UUID("00000000-0000-0000-0000-0000000000ff")
BASE = "/api/v1/oms/orders"


def _user(role: str, *, user_id: str = "u-1") -> UserResponse:
    return UserResponse(
        id=user_id,
        username=f"user-{role}",
        email=f"{role}@example.com",
        role=role,
        is_active=True,
        created_at=datetime.now(UTC),
    )


@pytest.fixture()
def api_as(api_client):
    """Switch the authenticated role for the following requests.

    The overrides installed here are restored on teardown, otherwise a later
    test that expects an unauthenticated request (for example the P1
    authorization matrix) would inherit this fixture's fake user.
    """
    original_user = app.dependency_overrides.get(get_current_user)
    original_ws = app.dependency_overrides.get(get_current_workspace_id)

    def _switch(
        role: str, *, user_id: str = "u-1", workspace_id: UUID = WORKSPACE
    ) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: _user(
            role, user_id=user_id
        )
        app.dependency_overrides[get_current_workspace_id] = lambda: workspace_id
        return api_client

    yield _switch

    if original_user is not None:
        app.dependency_overrides[get_current_user] = original_user
    else:
        app.dependency_overrides.pop(get_current_user, None)
    if original_ws is not None:
        app.dependency_overrides[get_current_workspace_id] = original_ws
    else:
        app.dependency_overrides.pop(get_current_workspace_id, None)


@pytest.fixture()
def make_order(db_session):
    """Create a committed order and return its id."""

    def _make(
        *,
        workspace_id: UUID = WORKSPACE,
        status: str = "created",
        business_model: str = "B2C",
        payment_status: str = "unpaid",
        fulfillment_status: str = "unfulfilled",
        tracking: str | None = None,
    ) -> UUID:
        snapshot: dict = {}
        if tracking:
            snapshot["tracking"] = {"tracking_number": tracking, "carrier": "test"}
        order_id = uuid4()
        order = Order(
            id=order_id,
            workspace_id=workspace_id,
            external_order_id=f"EXT-{uuid4().hex[:10]}",
            source="woocommerce",
            business_model=business_model,
            status=status,
            payment_status=payment_status,
            fulfillment_status=fulfillment_status,
            total=Decimal("100.00"),
            refunded_amount=Decimal("0.00"),
            profit_snapshot=snapshot,
        )

        async def _go() -> None:
            db_session.add(order)
            await db_session.commit()

        asyncio.run(_go())
        return order_id

    return _make


@pytest.fixture()
def query(db_session):
    """Read rows back from the same session."""

    def _run(statement):
        async def _go():
            return (await db_session.execute(statement)).scalars().all()

        return asyncio.run(_go())

    return _run


# --------------------------------------------------------------------------- #
# 1. Unauthenticated -> 401
# --------------------------------------------------------------------------- #


def test_unauthenticated_status_change_returns_401(db_session):
    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_current_workspace_id, None)
    try:
        with TestClient(app) as client:
            response = client.post(
                f"{BASE}/{uuid4()}/status",
                json={"dimension": "order", "target_status": "confirmed"},
            )
        assert response.status_code == 401
    finally:
        app.dependency_overrides.pop(get_db, None)


# --------------------------------------------------------------------------- #
# 2-6. Role matrix
# --------------------------------------------------------------------------- #


def test_viewer_cannot_change_status(api_as, make_order):
    order_id = make_order()
    response = api_as("viewer").post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "confirmed"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "PERMISSION_DENIED"


def test_operator_can_run_a_normal_transition(api_as, make_order):
    order_id = make_order()
    response = api_as("operator").post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "confirmed"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["from_status"] == "created"
    assert body["to_status"] == "confirmed"
    assert body["replayed"] is False


def test_operator_cannot_recover_a_failed_order(api_as, make_order):
    order_id = make_order(status="failed")
    response = api_as("operator").post(
        f"{BASE}/{order_id}/status",
        json={
            "dimension": "order",
            "target_status": "fulfilling",
            "metadata": {"failure_reason": "stock_unavailable"},
        },
    )
    assert response.status_code == 403


def test_operator_cannot_manual_override(api_as, make_order):
    order_id = make_order(status="unknown")
    response = api_as("operator").post(
        f"{BASE}/{order_id}/status",
        json={
            "dimension": "order",
            "target_status": "confirmed",
            "reason": "operator attempt",
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == "PERMISSION_DENIED"


def test_admin_can_manual_override_with_a_reason(api_as, make_order):
    order_id = make_order(status="unknown")
    response = api_as("admin").post(
        f"{BASE}/{order_id}/status",
        json={
            "dimension": "order",
            "target_status": "confirmed",
            "reason": "verified with the carrier",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["to_status"] == "confirmed"


# --------------------------------------------------------------------------- #
# 7. Spoofed identity fields are rejected outright
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "extra",
    [
        {"actor_id": "someone-else"},
        {"actor_type": "user"},
        {"workspace_id": str(OTHER_WORKSPACE)},
        {"source": "manual_override"},
        {"roles": ["admin"]},
        {"permissions": ["oms.order.manual_override"]},
        {"operator_verified": True},
    ],
)
def test_spoofed_identity_fields_are_rejected(api_as, make_order, extra):
    order_id = make_order()
    payload = {"dimension": "order", "target_status": "confirmed", **extra}
    response = api_as("operator").post(f"{BASE}/{order_id}/status", json=payload)
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# 8. Cross-workspace -> 404
# --------------------------------------------------------------------------- #


def test_cross_workspace_order_is_not_found(api_as, make_order):
    order_id = make_order()
    response = api_as("admin", workspace_id=OTHER_WORKSPACE).post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "confirmed"},
    )
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# 9-11. Idempotency
# --------------------------------------------------------------------------- #


def test_same_key_same_request_replays(api_as, make_order):
    order_id = make_order()
    client = api_as("admin")
    payload = {"dimension": "order", "target_status": "confirmed"}
    first = client.post(
        f"{BASE}/{order_id}/status",
        json=payload,
        headers={"Idempotency-Key": "k-1"},
    )
    second = client.post(
        f"{BASE}/{order_id}/status",
        json=payload,
        headers={"Idempotency-Key": "k-1"},
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json()["replayed"] is True
    assert second.json()["history_id"] == first.json()["history_id"]


def test_same_key_different_request_conflicts(api_as, make_order):
    order_id = make_order()
    client = api_as("admin")
    first = client.post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "confirmed"},
        headers={"Idempotency-Key": "k-2"},
    )
    assert first.status_code == 200, first.text
    response = client.post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "cancelled"},
        headers={"Idempotency-Key": "k-2"},
    )
    assert response.status_code == 409


def test_viewer_cannot_replay_an_admin_key(api_as, make_order):
    order_id = make_order()
    api_as("admin").post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "confirmed"},
        headers={"Idempotency-Key": "k-3"},
    )
    response = api_as("viewer").post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "confirmed"},
        headers={"Idempotency-Key": "k-3"},
    )
    assert response.status_code == 403


# --------------------------------------------------------------------------- #
# 12. B2B tracking rule survives the API
# --------------------------------------------------------------------------- #


def test_b2b_fulfilled_without_tracking_is_rejected(api_as, make_order):
    order_id = make_order(
        business_model="B2B",
        status="fulfilling",
        fulfillment_status="partial",
    )
    response = api_as("admin").post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "fulfillment", "target_status": "fulfilled"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "TRACKING_REQUIRED_FOR_B2B"


# --------------------------------------------------------------------------- #
# 13. A rejected request leaves nothing behind
# --------------------------------------------------------------------------- #


def test_rejected_transition_writes_nothing(api_as, make_order, query):
    order_id = make_order()
    response = api_as("admin").post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "delivered"},
    )
    assert response.status_code == 409

    rows = query(
        select(OrderStatusHistory).where(OrderStatusHistory.order_id == order_id)
    )
    logs = query(select(OperationLog).where(OperationLog.target_id == str(order_id)))
    events = query(
        select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order_id))
    )
    assert rows == []
    assert logs == []
    assert events == []


# --------------------------------------------------------------------------- #
# 14. trace_id propagation
# --------------------------------------------------------------------------- #


def test_trace_id_is_propagated_and_recorded(api_as, make_order, query):
    order_id = make_order()
    response = api_as("admin").post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "confirmed"},
        headers={"X-Trace-Id": "trace-b1-001"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-Trace-Id"] == "trace-b1-001"
    assert response.json()["trace_id"] == "trace-b1-001"

    rows = query(
        select(OrderStatusHistory).where(OrderStatusHistory.order_id == order_id)
    )
    assert len(rows) == 1
    assert rows[0].trace_id == "trace-b1-001"


# --------------------------------------------------------------------------- #
# Read endpoints
# --------------------------------------------------------------------------- #


def test_status_history_returns_audit_rows(api_as, make_order):
    order_id = make_order()
    client = api_as("admin")
    first = client.post(
        f"{BASE}/{order_id}/status",
        json={"dimension": "order", "target_status": "confirmed"},
    )
    assert first.status_code == 200, first.text

    response = client.get(f"{BASE}/{order_id}/status-history")
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["to_status"] == "confirmed"
    assert items[0]["actor_id"] == "u-1"
    assert items[0]["source"] == "api"


def test_allowed_transitions_lists_legal_states(api_as, make_order):
    order_id = make_order()
    response = api_as("operator").get(f"{BASE}/{order_id}/allowed-transitions")
    assert response.status_code == 200, response.text
    assert response.json()["allowed"] == ["cancelled", "confirmed", "failed"]


def test_allowed_transitions_cross_workspace_is_404(api_as, make_order):
    order_id = make_order()
    response = api_as("admin", workspace_id=OTHER_WORKSPACE).get(
        f"{BASE}/{order_id}/allowed-transitions"
    )
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# B1-R1: an idempotent replay must not launder a special permission
# --------------------------------------------------------------------------- #


def _audit_rows(query, order_id):
    return query(
        select(OrderStatusHistory).where(OrderStatusHistory.order_id == order_id)
    )


def _log_rows(query, order_id):
    return query(select(OperationLog).where(OperationLog.target_id == str(order_id)))


def _event_rows(query, order_id):
    return query(
        select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order_id))
    )


def test_operator_cannot_replay_an_admin_recovery(api_as, make_order, query):
    """A: replaying failed->fulfilling needs update + recover_failed."""
    order_id = make_order(status="failed")
    payload = {
        "dimension": "order",
        "target_status": "fulfilling",
        "metadata": {"failure_reason": "stock_unavailable"},
    }

    admin = api_as("admin", user_id="admin-1")
    first = admin.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K1"}
    )
    assert first.status_code == 200, first.text
    assert first.json()["replayed"] is False

    before_history = len(_audit_rows(query, order_id))
    before_logs = len(_log_rows(query, order_id))
    before_events = len(_event_rows(query, order_id))

    operator = api_as("operator", user_id="op-1")
    replay = operator.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K1"}
    )

    assert replay.status_code == 403
    body = replay.json()
    assert body["code"] == "PERMISSION_DENIED"
    assert "history_id" not in body
    assert "replayed" not in body

    assert len(_audit_rows(query, order_id)) == before_history
    assert len(_log_rows(query, order_id)) == before_logs
    assert len(_event_rows(query, order_id)) == before_events


def test_operator_cannot_replay_an_admin_manual_override(api_as, make_order, query):
    """B: replaying unknown->confirmed needs update + manual_override."""
    order_id = make_order(status="unknown")
    payload = {
        "dimension": "order",
        "target_status": "confirmed",
        "reason": "verified with the carrier",
    }

    admin = api_as("admin", user_id="admin-2")
    first = admin.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K2"}
    )
    assert first.status_code == 200, first.text

    before_history = len(_audit_rows(query, order_id))
    before_logs = len(_log_rows(query, order_id))
    before_events = len(_event_rows(query, order_id))

    operator = api_as("operator", user_id="op-2")
    replay = operator.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K2"}
    )

    assert replay.status_code == 403
    body = replay.json()
    assert body["code"] == "PERMISSION_DENIED"
    assert "history_id" not in body
    assert "replayed" not in body

    assert len(_audit_rows(query, order_id)) == before_history
    assert len(_log_rows(query, order_id)) == before_logs
    assert len(_event_rows(query, order_id)) == before_events


def test_admin_can_replay_its_own_recovery(api_as, make_order):
    """C: the original actor keeps working; replay stays idempotent."""
    order_id = make_order(status="failed")
    payload = {
        "dimension": "order",
        "target_status": "fulfilling",
        "metadata": {"failure_reason": "stock_unavailable"},
    }
    admin = api_as("admin", user_id="admin-3")
    first = admin.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K3"}
    )
    assert first.status_code == 200, first.text

    second = admin.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K3"}
    )
    assert second.status_code == 200, second.text
    assert second.json()["replayed"] is True
    assert second.json()["history_id"] == first.json()["history_id"]


def test_admin_can_replay_its_own_manual_override(api_as, make_order):
    order_id = make_order(status="unknown")
    payload = {
        "dimension": "order",
        "target_status": "confirmed",
        "reason": "verified with the carrier",
    }
    admin = api_as("admin", user_id="admin-4")
    first = admin.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K4"}
    )
    assert first.status_code == 200, first.text

    second = admin.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K4"}
    )
    assert second.status_code == 200, second.text
    assert second.json()["replayed"] is True


def test_operator_replay_of_an_ordinary_transition_still_replays(api_as, make_order):
    """C: an ordinary transition keeps the plain idempotency contract."""
    order_id = make_order()
    payload = {"dimension": "order", "target_status": "confirmed"}
    operator = api_as("operator", user_id="op-3")
    first = operator.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K5"}
    )
    assert first.status_code == 200, first.text

    second = operator.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K5"}
    )
    assert second.status_code == 200, second.text
    assert second.json()["replayed"] is True
    assert second.json()["history_id"] == first.json()["history_id"]


def test_viewer_cannot_replay_any_existing_operation(api_as, make_order, query):
    """C/D: a read-only principal is refused even for a stored result."""
    order_id = make_order()
    payload = {"dimension": "order", "target_status": "confirmed"}
    api_as("admin", user_id="admin-5").post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K6"}
    )

    before_history = len(_audit_rows(query, order_id))
    before_logs = len(_log_rows(query, order_id))
    before_events = len(_event_rows(query, order_id))

    response = api_as("viewer", user_id="viewer-1").post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K6"}
    )

    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "PERMISSION_DENIED"
    assert "history_id" not in body
    assert "replayed" not in body

    assert len(_audit_rows(query, order_id)) == before_history
    assert len(_log_rows(query, order_id)) == before_logs
    assert len(_event_rows(query, order_id)) == before_events


def test_unauthorised_replay_with_different_payload_is_403_not_409(
    api_as, make_order, query
):
    """Permission is checked before the payload hash.

    An operator without recover_failed must not be able to distinguish "key
    already used" from "key free" by sending a different body: both answers must
    be 403, otherwise the response leaks that the key exists.
    """
    order_id = make_order(status="failed")
    payload = {
        "dimension": "order",
        "target_status": "fulfilling",
        "metadata": {"failure_reason": "stock_unavailable"},
    }
    admin = api_as("admin", user_id="admin-6")
    first = admin.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K7"}
    )
    assert first.status_code == 200, first.text

    before_history = len(_audit_rows(query, order_id))

    operator = api_as("operator", user_id="op-6")
    # Same key, deliberately different body.
    response = operator.post(
        f"{BASE}/{order_id}/status",
        json={
            "dimension": "order",
            "target_status": "fulfilling",
            "metadata": {"failure_reason": "carrier_error"},
        },
        headers={"Idempotency-Key": "K7"},
    )

    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "PERMISSION_DENIED"
    assert "history_id" not in body
    assert len(_audit_rows(query, order_id)) == before_history


def test_authorised_replay_with_different_payload_is_still_409(
    api_as, make_order
):
    """The ordering change must not weaken the existing conflict contract."""
    order_id = make_order(status="failed")
    payload = {
        "dimension": "order",
        "target_status": "fulfilling",
        "metadata": {"failure_reason": "stock_unavailable"},
    }
    admin = api_as("admin", user_id="admin-7")
    first = admin.post(
        f"{BASE}/{order_id}/status", json=payload, headers={"Idempotency-Key": "K8"}
    )
    assert first.status_code == 200, first.text

    response = admin.post(
        f"{BASE}/{order_id}/status",
        json={
            "dimension": "order",
            "target_status": "fulfilling",
            "metadata": {"failure_reason": "carrier_error"},
        },
        headers={"Idempotency-Key": "K8"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
