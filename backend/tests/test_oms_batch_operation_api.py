"""Phase 1-B3-A — batch operation records and query endpoints.

The point of these tests is the persistence B2 lacked: after a batch runs, the
operation and its per-order items must be queryable, tenant-isolated, and
consistent with what actually committed.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.api.v1.endpoints.auth import get_current_user, get_current_workspace_id
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.main import app
from app.models.batch_operation import BatchOperation, BatchOperationItem
from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.outbox import OutboxEvent
from app.schemas.user import UserResponse

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

WORKSPACE = DEFAULT_WORKSPACE_ID
OTHER_WORKSPACE = UUID("00000000-0000-0000-0000-0000000000ff")
BATCH_URL = "/api/v1/oms/orders/batch/status"
OPS_URL = "/api/v1/oms/batch-operations"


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
    def _make(*, workspace_id: UUID = WORKSPACE, status: str = "created") -> UUID:
        order_id = uuid4()
        order = Order(
            id=order_id,
            workspace_id=workspace_id,
            external_order_id=f"B3A-{uuid4().hex[:10]}",
            source="woocommerce",
            business_model="B2C",
            status=status,
            payment_status="unpaid",
            fulfillment_status="unfulfilled",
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


def _run_batch(client, ids, *, key="b3a-key", **overrides):
    return client.post(BATCH_URL, json=_body(ids, **overrides), headers={"Idempotency-Key": key})


# --------------------------------------------------------------------------- #
# Records exist and match the response
# --------------------------------------------------------------------------- #


def test_batch_request_creates_operation_and_items(api_as, make_order, query):
    ids = [make_order() for _ in range(2)]
    response = _run_batch(api_as("admin"), ids)
    assert response.status_code == 200, response.text

    operations = query(select(BatchOperation))
    assert len(operations) == 1
    operation = operations[0]
    assert operation.status == "completed"
    assert operation.total == 2
    assert operation.processed == 2
    assert operation.succeeded == 2
    assert operation.failed == 0
    # The counter identity the review asked for.
    assert operation.processed == (
        operation.succeeded
        + operation.failed
        + operation.uncertain
        + operation.skipped
        + operation.not_executed
    )

    items = query(select(BatchOperationItem))
    assert len(items) == 2
    assert {item.outcome for item in items} == {"succeeded"}
    assert all(item.history_id is not None for item in items)
    # No pending row survived as a final state.
    assert not any(item.outcome == "pending" for item in items)


def test_item_history_matches_the_audit_row(api_as, make_order, query):
    order_id = make_order()
    assert _run_batch(api_as("admin"), [order_id], key="b3a-atom").status_code == 200

    items = query(select(BatchOperationItem))
    assert len(items) == 1
    history_id = items[0].history_id

    history = query(
        select(OrderStatusHistory).where(OrderStatusHistory.id == history_id)
    )
    assert len(history) == 1, "the item must point at a committed audit row"
    assert history[0].to_status == "confirmed"

    # The same transaction also wrote the log and the outbox event.
    assert len(
        query(select(OperationLog).where(OperationLog.target_id == str(order_id)))
    ) == 1
    assert len(
        query(select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order_id)))
    ) == 1


def test_partial_failure_counts_and_records(api_as, make_order, query):
    ok = make_order()
    bad = make_order(status="confirmed")  # created->confirmed is illegal now
    response = _run_batch(api_as("admin"), [ok, bad], key="b3a-part")
    assert response.status_code == 200, response.text

    operation = query(select(BatchOperation))[0]
    assert operation.status == "completed"
    assert operation.succeeded == 1
    assert operation.failed == 1
    assert operation.processed == 2

    by_order = {item.order_id: item for item in query(select(BatchOperationItem))}
    assert by_order[ok].outcome == "succeeded"
    assert by_order[bad].outcome == "failed"
    assert by_order[bad].error_code is not None
    # A business failure is not auto-retryable in this phase.
    assert by_order[bad].retryable is False


# --------------------------------------------------------------------------- #
# Idempotency and conflict semantics stay B2's
# --------------------------------------------------------------------------- #


def test_same_key_same_request_does_not_execute_twice(api_as, make_order, query):
    order_id = make_order()
    client = api_as("admin")
    first = _run_batch(client, [order_id], key="b3a-same")
    second = _run_batch(client, [order_id], key="b3a-same")

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["items"][0]["replayed"] is True

    # One operation row, and still one audit row.
    assert len(query(select(BatchOperation))) == 1
    assert len(query(select(OrderStatusHistory))) == 1


def test_same_key_different_body_is_refused_before_execution(
    api_as, make_order, query
):
    """B3-A R1: the batch id is an identity, not a per-order hint.

    A reused key with different content must be refused as a whole. Letting the
    stored operation replay would execute an order the key never described
    while its siblings report a per-order conflict.
    """
    order_id = make_order()
    client = api_as("admin")
    _run_batch(client, [order_id], key="b3a-diff")
    response = _run_batch(client, [order_id], key="b3a-diff", target_status="cancelled")

    assert response.status_code == 409, response.text
    assert (
        response.json()["detail"]["code"]
        == "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST"
    )

    # Nothing new was written: no second operation, no new audit row, and the
    # original item still describes the transition that really happened.
    assert len(query(select(BatchOperation))) == 1
    assert len(query(select(OrderStatusHistory))) == 1
    assert len(query(select(BatchOperationItem))) == 1


# --------------------------------------------------------------------------- #
# Query endpoints
# --------------------------------------------------------------------------- #


def test_list_operations_returns_the_batch(api_as, make_order):
    ids = [make_order() for _ in range(2)]
    _run_batch(api_as("admin"), ids, key="b3a-list")

    response = api_as("admin").get(OPS_URL)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert body["page"] == 1
    operation = body["items"][0]
    assert operation["status"] == "completed"
    assert operation["succeeded"] == 2
    assert operation["operation_id"]
    assert operation["batch_id"]


def test_list_operations_filters_by_status(api_as, make_order):
    _run_batch(api_as("admin"), [make_order()], key="b3a-filter")

    completed = api_as("admin").get(OPS_URL, params={"status": "completed"})
    assert completed.json()["total"] == 1

    aborted = api_as("admin").get(OPS_URL, params={"status": "aborted"})
    assert aborted.json()["total"] == 0


def test_operation_detail_and_items(api_as, make_order):
    order_id = make_order()
    _run_batch(api_as("admin"), [order_id], key="b3a-detail")
    operation_id = api_as("admin").get(OPS_URL).json()["items"][0]["operation_id"]

    detail = api_as("admin").get(f"{OPS_URL}/{operation_id}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["total"] == 1
    assert body["succeeded"] == 1
    assert body["children"] == []
    assert body["retryable_count"] == 0

    items = api_as("admin").get(f"{OPS_URL}/{operation_id}/items")
    assert items.status_code == 200, items.text
    payload = items.json()
    assert payload["total"] == 1
    assert payload["items"][0]["order_id"] == str(order_id)
    assert payload["items"][0]["outcome"] == "succeeded"


def test_items_filter_by_outcome(api_as, make_order):
    ok = make_order()
    bad = make_order(status="confirmed")
    _run_batch(api_as("admin"), [ok, bad], key="b3a-items-filter")
    operation_id = api_as("admin").get(OPS_URL).json()["items"][0]["operation_id"]

    failed = api_as("admin").get(
        f"{OPS_URL}/{operation_id}/items", params={"outcome": "failed"}
    ).json()
    assert failed["total"] == 1
    assert failed["items"][0]["order_id"] == str(bad)

    succeeded = api_as("admin").get(
        f"{OPS_URL}/{operation_id}/items", params={"outcome": "succeeded"}
    ).json()
    assert succeeded["total"] == 1
    assert succeeded["items"][0]["order_id"] == str(ok)


# --------------------------------------------------------------------------- #
# Tenant isolation and permissions
# --------------------------------------------------------------------------- #


def test_other_workspace_cannot_read_the_operation(api_as, make_order):
    _run_batch(api_as("admin"), [make_order()], key="b3a-isolate")
    operation_id = api_as("admin").get(OPS_URL).json()["items"][0]["operation_id"]

    foreign = api_as("admin", workspace_id=OTHER_WORKSPACE)
    assert foreign.get(OPS_URL).json()["total"] == 0
    assert foreign.get(f"{OPS_URL}/{operation_id}").status_code == 404
    assert foreign.get(f"{OPS_URL}/{operation_id}/items").status_code == 404


def test_viewer_cannot_query_operations(api_as, make_order):
    _run_batch(api_as("admin"), [make_order()], key="b3a-perm")
    operation_id = api_as("admin").get(OPS_URL).json()["items"][0]["operation_id"]

    viewer = api_as("viewer")
    assert viewer.get(OPS_URL).status_code == 403
    assert viewer.get(f"{OPS_URL}/{operation_id}").status_code == 403
    assert viewer.get(f"{OPS_URL}/{operation_id}/items").status_code == 403


def test_unknown_operation_id_returns_404(api_as):
    response = api_as("admin").get(f"{OPS_URL}/{uuid4()}")
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# Detail redaction
# --------------------------------------------------------------------------- #


def test_item_detail_carries_no_raw_exception_text(api_as, make_order, query):
    """``detail`` must stay a class-name summary, never a message or payload."""
    bad = make_order(status="confirmed")
    _run_batch(api_as("admin"), [bad], key="b3a-detail-redact")

    items = query(select(BatchOperationItem))
    assert len(items) == 1
    detail = items[0].detail
    assert detail is not None
    # Exception class names only: no SQL, no connection strings, no ids.
    assert " " not in detail
    assert detail.isidentifier() or detail.replace("_", "").isalnum()
    assert "SELECT" not in detail
    assert "postgres" not in detail.lower()
