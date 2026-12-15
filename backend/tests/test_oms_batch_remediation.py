"""Phase 1-B2 acceptance remediation (R1).

Covers the two findings: the derived idempotency key must stay inside the
``String(128)`` column, and the abnormal-abort paths need direct evidence,
including proof that an already-committed item survives a later failure.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, OperationalError

from app.api.v1.endpoints.auth import get_current_user, get_current_workspace_id
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.main import app
from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.outbox import OutboxEvent
from app.schemas.user import UserResponse
from app.services import order_batch_service, order_status_service

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

WORKSPACE = DEFAULT_WORKSPACE_ID
BASE = "/api/v1/oms/orders/batch/status"
MAX_KEY_LEN = 128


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


def _counts(query, order_id) -> tuple[int, int, int]:
    history = len(
        query(
            select(OrderStatusHistory).where(
                OrderStatusHistory.order_id == order_id
            )
        )
    )
    logs = len(
        query(select(OperationLog).where(OperationLog.target_id == str(order_id)))
    )
    events = len(
        query(select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order_id)))
    )
    return history, logs, events


# --------------------------------------------------------------------------- #
# P1 — derived key length
# --------------------------------------------------------------------------- #


def test_derived_key_fits_the_column():
    """The derived key must never exceed String(128)."""
    long_key = "k" * MAX_KEY_LEN
    derived = order_batch_service.derive_item_key(long_key, uuid4())
    assert len(derived) <= MAX_KEY_LEN
    assert derived.startswith("b2_")


def test_derived_key_is_stable_and_unique():
    batch_key = "k" * MAX_KEY_LEN
    a = UUID("00000000-0000-0000-0000-000000000001")
    b = UUID("00000000-0000-0000-0000-000000000002")
    assert order_batch_service.derive_item_key(batch_key, a) == (
        order_batch_service.derive_item_key(batch_key, a)
    )
    assert order_batch_service.derive_item_key(batch_key, a) != (
        order_batch_service.derive_item_key(batch_key, b)
    )


def test_explicit_item_key_wins_over_the_derived_one():
    order_id = uuid4()
    resolved = order_batch_service.resolve_item_key(
        batch_key="bk", item_key="explicit-key", order_id=order_id
    )
    assert resolved == "explicit-key"


def test_long_batch_key_without_item_keys_succeeds(api_as, make_order, query):
    """A 128-character batch key must not overflow the column."""
    order_id = make_order()
    response = api_as("admin").post(
        BASE,
        json=_body([order_id]),
        headers={"Idempotency-Key": "k" * MAX_KEY_LEN},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["succeeded"] == 1
    assert body["aborted"] is False
    assert _counts(query, order_id) == (1, 1, 1)


def test_long_batch_key_replays_on_retry(api_as, make_order):
    order_id = make_order()
    client = api_as("admin")
    headers = {"Idempotency-Key": "k" * MAX_KEY_LEN}
    first = client.post(BASE, json=_body([order_id]), headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["items"][0]["replayed"] is False

    second = client.post(BASE, json=_body([order_id]), headers=headers)
    assert second.status_code == 200, second.text
    item = second.json()["items"][0]
    assert item["replayed"] is True
    assert item["history_id"] == first.json()["items"][0]["history_id"]


# --------------------------------------------------------------------------- #
# P2 — abnormal abort paths
# --------------------------------------------------------------------------- #


class _FakeOutcome:
    from_status = "created"
    to_status = "confirmed"
    history_id = None
    replayed = False


def _patch_transition(monkeypatch, behaviour):
    """Replace ``transition`` with a scripted stand-in.

    ``behaviour(index, order_id)`` returns an exception to raise or ``None`` to
    succeed.
    """
    calls: list[UUID] = []

    async def fake(session, **kwargs):
        order_id = kwargs["order_id"]
        calls.append(order_id)
        exc = behaviour(len(calls) - 1, order_id)
        if exc is not None:
            raise exc
        return _FakeOutcome()

    monkeypatch.setattr(order_status_service, "transition", fake)
    return calls


def test_unknown_integrity_error_aborts(api_as, make_order, monkeypatch):
    ids = [make_order() for _ in range(3)]
    _patch_transition(
        monkeypatch,
        lambda i, _oid: __import__("sqlalchemy").exc.IntegrityError(
            "INSERT", {}, Exception("duplicate key violates unknown_constraint")
        )
        if i == 0
        else None,
    )
    body = api_as("admin").post(
        BASE, json=_body(ids), headers={"Idempotency-Key": "ab-int"}
    ).json()
    assert body["aborted"] is True
    assert body["abort_reason"] == "UNKNOWN_INTEGRITY_ERROR"
    assert body["items"][0]["outcome"] == "uncertain"
    assert body["processed"] == 1
    assert body["succeeded"] == 0


def test_operational_error_aborts(api_as, make_order, monkeypatch):
    ids = [make_order() for _ in range(3)]
    _patch_transition(
        monkeypatch,
        lambda i, _oid: OperationalError("SELECT", {}, Exception("connection lost"))
        if i == 0
        else None,
    )
    body = api_as("admin").post(
        BASE, json=_body(ids), headers={"Idempotency-Key": "ab-op"}
    ).json()
    assert body["aborted"] is True
    assert body["abort_reason"] == "INFRASTRUCTURE_ERROR"
    item = body["items"][0]
    assert item["outcome"] == "failed"
    assert item["error_code"] == "INFRASTRUCTURE_ERROR"
    assert item["retryable"] is True
    assert body["processed"] == 1


def test_dbapi_error_aborts(api_as, make_order, monkeypatch):
    ids = [make_order() for _ in range(2)]
    _patch_transition(
        monkeypatch,
        lambda i, _oid: DBAPIError("stmt", {}, Exception("driver exploded"))
        if i == 0
        else None,
    )
    body = api_as("admin").post(
        BASE, json=_body(ids), headers={"Idempotency-Key": "ab-dbapi"}
    ).json()
    assert body["aborted"] is True
    assert body["abort_reason"] == "INFRASTRUCTURE_ERROR"
    assert body["processed"] == 1


def test_unexpected_exception_aborts(api_as, make_order, monkeypatch):
    ids = [make_order() for _ in range(2)]
    _patch_transition(
        monkeypatch,
        lambda i, _oid: RuntimeError("boom") if i == 0 else None,
    )
    body = api_as("admin").post(
        BASE, json=_body(ids), headers={"Idempotency-Key": "ab-unexp"}
    ).json()
    assert body["aborted"] is True
    assert body["abort_reason"] == "UNEXPECTED_ERROR"
    item = body["items"][0]
    assert item["outcome"] == "uncertain"
    assert item["error_code"] == "UNEXPECTED_ERROR"
    assert item["retryable"] is True


def test_commit_failure_is_uncertain_and_aborts(api_as, make_order, monkeypatch):
    """A failed commit must never be reported as a definite failure."""
    ids = [make_order() for _ in range(2)]

    async def fake(session, **kwargs):
        return _FakeOutcome()

    commit_calls = {"n": 0}

    async def exploding_commit(self):
        # The first commit belongs to the operation row that B3-A writes before
        # execution; only the per-item commit is meant to fail here.
        commit_calls["n"] += 1
        if commit_calls["n"] <= 1:
            return None
        raise RuntimeError("commit lost the connection")

    monkeypatch.setattr(order_status_service, "transition", fake)
    monkeypatch.setattr(
        "sqlalchemy.ext.asyncio.AsyncSession.commit", exploding_commit
    )
    body = api_as("admin").post(
        BASE, json=_body(ids), headers={"Idempotency-Key": "ab-commit"}
    ).json()
    assert body["aborted"] is True
    assert body["abort_reason"] == "COMMIT_OUTCOME_UNKNOWN"
    item = body["items"][0]
    assert item["outcome"] == "uncertain"
    assert item["error_code"] == "COMMIT_OUTCOME_UNKNOWN"
    assert item["retryable"] is True
    assert body["processed"] == 1


def test_committed_items_survive_a_later_failure(
    api_as, make_order, query, monkeypatch, db_session
):
    """R3-6 — real persistence, not a scripted success.

    The first two orders go through the real ``transition()`` so their history,
    operation log and outbox rows are genuinely written and committed; the third
    order raises ``OperationalError`` before touching the database; the fourth
    order must never be executed. Afterwards the first two rows must still be
    readable, which is the evidence that each item really owns its transaction.
    """
    # Printed so the run itself records which backend the assertions ran on;
    # set TEST_DATABASE_URL to exercise this case against PostgreSQL.
    print(f"[R3-6] db dialect = {db_session.bind.dialect.name}")

    ids = [make_order() for _ in range(4)]

    original_transition = order_status_service.transition
    calls: list[UUID] = []

    async def wrapped_transition(session, **kwargs):
        index = len(calls)
        calls.append(kwargs["order_id"])
        if index == 2:
            raise OperationalError(
                "SELECT", {}, Exception("connection lost during transition")
            )
        return await original_transition(session, **kwargs)

    monkeypatch.setattr(order_status_service, "transition", wrapped_transition)

    body = api_as("admin").post(
        BASE, json=_body(ids), headers={"Idempotency-Key": "r36-real"}
    ).json()

    # Batch-level accounting.
    assert body["succeeded"] == 2
    assert body["processed"] == 3
    assert body["total"] == 4
    assert body["aborted"] is True
    assert body["abort_reason"] == "INFRASTRUCTURE_ERROR"
    assert len(calls) == 3, "the fourth order must never be executed"
    assert calls == ids[:3]

    # The third order failed before touching the database.
    assert body["items"][2]["outcome"] == "failed"
    assert body["items"][2]["error_code"] == "INFRASTRUCTURE_ERROR"
    assert body["items"][2]["retryable"] is True

    # The first two orders really committed: rows exist and the status moved.
    for order_id in ids[:2]:
        assert _counts(query, order_id) == (1, 1, 1)
        history = query(
            select(OrderStatusHistory).where(
                OrderStatusHistory.order_id == order_id
            )
        )
        assert len(history) == 1
        assert history[0].to_status == "confirmed"
        orders = query(select(Order).where(Order.id == order_id))
        assert len(orders) == 1
        assert orders[0].status == "confirmed"

    # The aborted and the unexecuted orders wrote nothing.
    for order_id in ids[2:]:
        assert _counts(query, order_id) == (0, 0, 0)
        orders = query(select(Order).where(Order.id == order_id))
        assert len(orders) == 1
        assert orders[0].status == "created"


def test_unknown_status_without_override_permission_is_denied(
    api_as, make_order, query
):
    """An unknown status still needs manual_override; the batch gate cannot grant it."""
    order_id = make_order(status="unknown")
    body = api_as("operator").post(
        BASE,
        json=_body([order_id]),
        headers={"Idempotency-Key": "ab-unknown"},
    ).json()
    assert body["aborted"] is False
    item = body["items"][0]
    assert item["outcome"] == "failed"
    assert item["error_code"] == "PERMISSION_DENIED"
    assert item["http_status"] == 403
    assert _counts(query, order_id) == (0, 0, 0)
