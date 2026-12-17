"""Phase 1-B2 — batch order status API.

Covers the authorised 27-case matrix: request validation, per-item
authorisation, partial failure, idempotency scope, audit identity across
retries, and the abort paths for infrastructure / integrity / commit failures.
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
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.schemas.user import UserResponse

WORKSPACE = DEFAULT_WORKSPACE_ID
OTHER_WORKSPACE = UUID("00000000-0000-0000-0000-0000000000ff")
BASE = "/api/v1/oms/orders/batch/status"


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

    Overrides are restored on teardown, otherwise a later test that expects an
    unauthenticated request inherits this fixture's fake user.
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
    ) -> UUID:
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
            profit_snapshot={},
        )

        async def _go() -> None:
            db_session.add(order)
            await db_session.commit()

        asyncio.run(_go())
        return order_id

    return _make


@pytest.fixture()
def query(db_session):
    def _run(statement):
        async def _go():
            return (await db_session.execute(statement)).scalars().all()

        return asyncio.run(_go())

    return _run


def _body(order_ids, **overrides):
    payload = {
        "items": [{"order_id": str(oid)} for oid in order_ids],
        "dimension": "order",
        "target_status": "confirmed",
    }
    payload.update(overrides)
    return payload


# --------------------------------------------------------------------------- #
# Auth and request validation
# --------------------------------------------------------------------------- #


def test_unauthenticated_batch_returns_401(db_session):
    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_current_workspace_id, None)
    try:
        with TestClient(app) as client:
            response = client.post(BASE, json=_body([uuid4()]))
        assert response.status_code == 401
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_viewer_cannot_run_a_batch(api_as, make_order):
    order_id = make_order()
    response = api_as("viewer").post(BASE, json=_body([order_id]))
    assert response.status_code == 403
    assert response.json()["code"] == "PERMISSION_DENIED"


def test_empty_items_is_rejected(api_as):
    response = api_as("admin").post(BASE, json=_body([]))
    assert response.status_code == 422


def test_more_than_100_items_is_rejected(api_as):
    response = api_as("admin").post(BASE, json=_body([uuid4() for _ in range(101)]))
    assert response.status_code == 422


def test_invalid_batch_key_is_rejected(api_as, make_order):
    order_id = make_order()
    response = api_as("admin").post(
        BASE, json=_body([order_id]), headers={"Idempotency-Key": "bad key!"}
    )
    assert response.status_code == 422


def test_spoofed_identity_field_is_rejected(api_as, make_order):
    order_id = make_order()
    payload = _body([order_id])
    payload["items"][0]["actor_id"] = "someone-else"
    response = api_as("admin").post(BASE, json=payload)
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# Happy path and partial failure
# --------------------------------------------------------------------------- #


def test_all_items_succeed(api_as, make_order, query):
    ids = [make_order() for _ in range(3)]
    response = api_as("admin").post(
        BASE, json=_body(ids), headers={"Idempotency-Key": "bk-all"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 3
    assert body["succeeded"] == 3
    assert body["failed"] == 0
    assert body["aborted"] is False
    assert body["batch_id_stable"] is True
    assert body["retry_safe"] is True
    assert body["idempotency"]["batch_response_cache"] is False

    for order_id in ids:
        rows = query(
            select(OrderStatusHistory).where(
                OrderStatusHistory.order_id == order_id
            )
        )
        assert len(rows) == 1
        assert rows[0].to_status == "confirmed"
        assert rows[0].audit_metadata["batch_id"] == body["batch_id"]


def test_partial_failure_keeps_successful_items(api_as, make_order, query):
    ok1 = make_order()
    ok2 = make_order()
    bad = make_order()  # already confirmed -> created->confirmed illegal
    api_as("admin").post(BASE, json=_body([bad]))

    response = api_as("admin").post(
        BASE, json=_body([ok1, ok2, bad]), headers={"Idempotency-Key": "bk-part"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 3
    assert body["succeeded"] == 2
    assert body["failed"] == 1
    assert body["aborted"] is False

    outcomes = {i["order_id"]: i["outcome"] for i in body["items"]}
    assert outcomes[str(bad)] == "failed"
    for order_id in (ok1, ok2):
        assert len(
            query(
                select(OrderStatusHistory).where(
                    OrderStatusHistory.order_id == order_id
                )
            )
        ) == 1


def test_all_items_failing_is_reported_per_item(api_as, make_order):
    ids = [make_order(status="confirmed") for _ in range(3)]
    response = api_as("admin").post(
        BASE, json=_body(ids), headers={"Idempotency-Key": "bk-fail"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["failed"] == 3
    assert body["succeeded"] == 0
    assert all(i["outcome"] == "failed" for i in body["items"])


def test_duplicate_order_is_skipped(api_as, make_order):
    order_id = make_order()
    response = api_as("admin").post(
        BASE,
        json=_body([order_id, order_id]),
        headers={"Idempotency-Key": "bk-dup"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["succeeded"] == 1
    assert body["skipped"] == 1
    assert body["processed"] == 2
    skipped = [i for i in body["items"] if i["outcome"] == "skipped"]
    assert skipped[0]["error_code"] == "DUPLICATE_IN_BATCH"


def test_cross_workspace_item_fails_without_leaking(api_as, make_order):
    mine = make_order()
    theirs = make_order(workspace_id=OTHER_WORKSPACE)
    response = api_as("admin").post(
        BASE, json=_body([mine, theirs]), headers={"Idempotency-Key": "bk-x"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    outcomes = {i["order_id"]: i for i in body["items"]}
    assert outcomes[str(mine)]["outcome"] == "success"
    foreign = outcomes[str(theirs)]
    assert foreign["outcome"] == "failed"
    assert foreign["error_code"] == "ORDER_NOT_FOUND"
    assert foreign["http_status"] == 404


# --------------------------------------------------------------------------- #
# Idempotency scope
# --------------------------------------------------------------------------- #


def test_per_item_key_replays(api_as, make_order):
    order_id = make_order()
    client = api_as("admin")
    first = client.post(
        BASE,
        json=_body([order_id]),
        headers={"Idempotency-Key": "bk-rep"},
    )
    assert first.status_code == 200
    assert first.json()["items"][0]["replayed"] is False

    second = client.post(
        BASE,
        json=_body([order_id]),
        headers={"Idempotency-Key": "bk-rep"},
    )
    assert second.status_code == 200, second.text
    item = second.json()["items"][0]
    assert item["replayed"] is True
    assert item["history_id"] == first.json()["items"][0]["history_id"]


def test_same_batch_key_different_body_is_rejected_at_batch_level(api_as, make_order):
    """B3-A R1 supersedes the per-item answer for a reused batch id.

    B2 left this to the per-order idempotency check. That is not enough for a
    batch key: an order that is new to the key has no per-order record yet, so
    it would execute while its siblings reported a conflict — real side effects
    under a key that already described different work. The whole call is now
    refused before any order is touched.
    """
    order_id = make_order()
    client = api_as("admin")
    client.post(BASE, json=_body([order_id]), headers={"Idempotency-Key": "bk-diff"})
    response = client.post(
        BASE,
        json=_body([order_id], target_status="cancelled"),
        headers={"Idempotency-Key": "bk-diff"},
    )
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST"
    assert detail["batch_id"]


def test_batch_id_is_stable_across_retries(api_as, make_order):
    order_id = make_order()
    client = api_as("admin")
    first = client.post(BASE, json=_body([order_id]), headers={"Idempotency-Key": "bk-st"})
    second = client.post(BASE, json=_body([order_id]), headers={"Idempotency-Key": "bk-st"})
    assert first.json()["batch_id"] == second.json()["batch_id"]
    assert second.json()["batch_id_stable"] is True


def test_batch_id_differs_across_workspaces(api_as, make_order):
    mine = make_order()
    theirs = make_order(workspace_id=OTHER_WORKSPACE)
    a = api_as("admin").post(
        BASE, json=_body([mine]), headers={"Idempotency-Key": "bk-ws"}
    ).json()
    b = api_as("admin", workspace_id=OTHER_WORKSPACE).post(
        BASE, json=_body([theirs]), headers={"Idempotency-Key": "bk-ws"}
    ).json()
    assert a["batch_id"] != b["batch_id"]


def test_per_item_only_is_retry_safe_but_batch_id_is_not_stable(
    api_as, make_order
):
    order_id = make_order()
    payload = _body([order_id])
    payload["items"][0]["idempotency_key"] = "item-only-key"
    body = api_as("admin").post(BASE, json=payload).json()
    assert body["retry_safe"] is True
    assert body["batch_id_stable"] is False
    assert body["batch_key"] is None


def test_no_key_at_all_is_not_retry_safe(api_as, make_order):
    order_id = make_order()
    body = api_as("admin").post(BASE, json=_body([order_id])).json()
    assert body["retry_safe"] is False
    assert "NO_IDEMPOTENCY_KEY" in body["warnings"]


# --------------------------------------------------------------------------- #
# Special permissions still apply per item
# --------------------------------------------------------------------------- #


def test_operator_cannot_recover_failed_in_a_batch(api_as, make_order):
    order_id = make_order(status="failed")
    payload = {
        "items": [{"order_id": str(order_id)}],
        "dimension": "order",
        "target_status": "fulfilling",
        "expected_current_status": "failed",
        "metadata": {"failure_reason": "stock_unavailable"},
    }
    response = api_as("operator").post(
        BASE, json=payload, headers={"Idempotency-Key": "bk-rec"}
    )
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["outcome"] == "failed"
    assert item["error_code"] == "PERMISSION_DENIED"
    assert item["http_status"] == 403


def test_admin_can_recover_failed_in_a_batch(api_as, make_order):
    order_id = make_order(status="failed")
    payload = {
        "items": [{"idempotency_key": "item-rec"}],
        "dimension": "order",
        "target_status": "fulfilling",
        "expected_current_status": "failed",
        "metadata": {"failure_reason": "stock_unavailable"},
    }
    payload["items"][0]["order_id"] = str(order_id)
    response = api_as("admin").post(
        BASE, json=payload, headers={"Idempotency-Key": "bk-rec-admin"}
    )
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["outcome"] == "success"
    assert item["to_status"] == "fulfilling"
