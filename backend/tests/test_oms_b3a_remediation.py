"""Phase 1-B3-A remediation — R1, R2 and R3.

The B3-A review accepted the implementation and held the phase open on three
points. Each one is verified here, next to the behaviour it constrains:

* **R1** — a reused batch id with different content must be refused as a whole,
  before any order is touched. Replaying the stored operation was not enough:
  an order new to the key would execute while its siblings reported a per-order
  conflict.
* **R2** — the guard verifies one database and Alembic migrates whatever
  ``DATABASE_URL`` says. Those must be the same resolved target, or the run is
  refused before a connection is opened. (Covered in ``test_db_guard.py``; the
  behaviour that matters here is that a refused guard never reaches Alembic.)
* **R3** — a failed item write must discard the whole transaction. A committed
  order change without the item row that explains it is worse than a failed
  batch.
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
from app.core.principal import principal_from_user
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.main import app
from app.models.batch_operation import BatchOperation, BatchOperationItem
from app.models.operation_log import OperationLog
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.outbox import OutboxEvent
from app.schemas.user import UserResponse
from app.services import batch_operation_service

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

WORKSPACE = DEFAULT_WORKSPACE_ID
BATCH_URL = "/api/v1/oms/orders/batch/status"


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

    def _switch(role: str) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: _user(role)
        app.dependency_overrides[get_current_workspace_id] = lambda: WORKSPACE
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
    def _make(*, status: str = "created") -> UUID:
        order_id = uuid4()
        order = Order(
            id=order_id,
            workspace_id=WORKSPACE,
            external_order_id=f"B3AR-{uuid4().hex[:10]}",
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


def _post(client, ids, *, key, **overrides):
    payload = {
        "items": [{"order_id": str(oid)} for oid in ids],
        "dimension": "order",
        "target_status": "confirmed",
    }
    payload.update(overrides)
    return client.post(BATCH_URL, json=payload, headers={"Idempotency-Key": key})


# --------------------------------------------------------------------------- #
# R1 — batch identity is checked before anything executes
# --------------------------------------------------------------------------- #


def _state(query, order_ids):
    """Order statuses plus the number of audit rows, for before/after checks."""
    statuses = {
        order_id: query(select(Order).where(Order.id == order_id))[0].status
        for order_id in order_ids
    }
    return statuses, len(query(select(OrderStatusHistory)))


def _assert_refused(response, query, *, before, order_ids):
    """A refused reuse writes nothing and executes nothing."""
    assert response.status_code == 409, response.text
    assert (
        response.json()["detail"]["code"]
        == "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST"
    )
    assert _state(query, order_ids) == before, "the refused request changed state"


def test_r1_growing_the_order_set_is_refused(api_as, make_order, query):
    """The case the review named: A,B already ran; A,B,C must not run C."""
    first, second = make_order(), make_order()
    extra = make_order()
    client = api_as("admin")

    assert _post(client, [first, second], key="r1-grow").status_code == 200
    before = _state(query, [first, second, extra])
    response = _post(client, [first, second, extra], key="r1-grow")

    _assert_refused(
        response, query, before=before, order_ids=[first, second, extra]
    )
    # The new order never ran, and nothing else was written either.
    assert before[0][extra] == "created"
    assert len(query(select(BatchOperation))) == 1
    assert len(query(select(BatchOperationItem))) == 2


def test_r1_shrinking_the_order_set_is_refused(api_as, make_order, query):
    first, second = make_order(), make_order()
    client = api_as("admin")

    assert _post(client, [first, second], key="r1-shrink").status_code == 200
    before = _state(query, [first, second])
    response = _post(client, [first], key="r1-shrink")

    _assert_refused(response, query, before=before, order_ids=[first, second])


def test_r1_reordering_the_order_set_is_refused(api_as, make_order, query):
    """Order ids keep their position in the fingerprint, so B,A != A,B."""
    first, second = make_order(), make_order()
    client = api_as("admin")

    assert _post(client, [first, second], key="r1-order").status_code == 200
    before = _state(query, [first, second])
    response = _post(client, [second, first], key="r1-order")

    _assert_refused(response, query, before=before, order_ids=[first, second])


def test_r1_changing_the_target_status_is_refused(api_as, make_order, query):
    order_id = make_order()
    client = api_as("admin")

    assert _post(client, [order_id], key="r1-target").status_code == 200
    before = _state(query, [order_id])
    response = _post(client, [order_id], key="r1-target", target_status="cancelled")

    _assert_refused(response, query, before=before, order_ids=[order_id])


def test_r1_changing_the_expected_status_is_refused(api_as, make_order, query):
    order_id = make_order()
    client = api_as("admin")

    assert _post(client, [order_id], key="r1-expected").status_code == 200
    before = _state(query, [order_id])
    response = _post(
        client, [order_id], key="r1-expected", expected_current_status="paid"
    )

    _assert_refused(response, query, before=before, order_ids=[order_id])


def test_r1_identical_replay_still_replays(api_as, make_order, query):
    """Same key and same content keeps the B2 replay contract."""
    order_id = make_order()
    client = api_as("admin")

    first = _post(client, [order_id], key="r1-replay")
    second = _post(client, [order_id], key="r1-replay")

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["items"][0]["replayed"] is True
    assert len(query(select(OrderStatusHistory))) == 1
    assert len(query(select(BatchOperation))) == 1


def test_r1_concurrent_claim_resolves_to_one_operation(
    db_session, monkeypatch, query
):
    """The unique index settles a race; the loser adopts the winner's row.

    The first read is forced to miss, which is exactly what the losing writer
    sees when it arrives before the winner's commit. The insert then hits the
    unique index and the code must fall back to the stored row instead of
    raising or creating a second operation.
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker

    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    principal = principal_from_user(
        user_id="r1", role="admin", workspace_id=WORKSPACE
    )
    order_id = uuid4()

    async def _open():
        return await batch_operation_service.open_operation(
            factory,
            principal=principal,
            batch_id="b_r1_race",
            items=[(order_id, None)],
            dimension="order",
            target_status="confirmed",
            expected_current_status=None,
            trace_id=None,
        )

    first_id, _ = asyncio.run(_open())

    real_loader = batch_operation_service._load_by_batch_id
    calls = {"n": 0}

    async def _miss_once(session, workspace_id, batch_id):
        calls["n"] += 1
        if calls["n"] == 1:
            return None
        return await real_loader(session, workspace_id, batch_id)

    monkeypatch.setattr(batch_operation_service, "_load_by_batch_id", _miss_once)

    second_id, _ = asyncio.run(_open())

    assert calls["n"] >= 2, "the race path must re-read the winner"
    assert second_id == first_id
    assert len(query(select(BatchOperation))) == 1


def test_r1_concurrent_claim_still_refuses_a_different_request(
    db_session, monkeypatch
):
    """Losing the race must not weaken the identity check."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    principal = principal_from_user(
        user_id="r1", role="admin", workspace_id=WORKSPACE
    )
    order_id = uuid4()

    async def _open(target_status: str):
        return await batch_operation_service.open_operation(
            factory,
            principal=principal,
            batch_id="b_r1_race_diff",
            items=[(order_id, None)],
            dimension="order",
            target_status=target_status,
            expected_current_status=None,
            trace_id=None,
        )

    asyncio.run(_open("confirmed"))

    real_loader = batch_operation_service._load_by_batch_id
    calls = {"n": 0}

    async def _miss_once(session, workspace_id, batch_id):
        calls["n"] += 1
        if calls["n"] == 1:
            return None
        return await real_loader(session, workspace_id, batch_id)

    monkeypatch.setattr(batch_operation_service, "_load_by_batch_id", _miss_once)

    with pytest.raises(batch_operation_service.OperationRecordError, match="REUSED"):
        asyncio.run(_open("cancelled"))


# --------------------------------------------------------------------------- #
# R3 — a failed item write must discard the transaction
# --------------------------------------------------------------------------- #


def _fault_in_item_write(monkeypatch):
    async def _explode(*args, **kwargs):
        raise RuntimeError("item write failed on purpose")

    monkeypatch.setattr(batch_operation_service, "mark_item_in_session", _explode)


def _postgres_only() -> bool:
    """Whether the suite is running against a transactional backend.

    ``order_status_service`` writes the transition inside a SAVEPOINT. pysqlite
    commits at ``RELEASE SAVEPOINT``, so on SQLite the transition is durable
    before the caller's commit and no outer rollback can discard it. The
    all-or-nothing guarantee therefore has to be demonstrated on PostgreSQL,
    which is the backend the claim is about.
    """
    import os

    return bool(os.environ.get("TEST_DATABASE_URL"))


def test_r3_item_write_failure_aborts_the_batch(api_as, make_order, query, monkeypatch):
    """The batch is reported as broken, never as quietly completed."""
    order_id = make_order()
    _fault_in_item_write(monkeypatch)

    response = _post(api_as("admin"), [order_id], key="r3-fault")
    assert response.status_code == 200, response.text

    # The item never claims success, and the operation is not quietly complete.
    items = query(select(BatchOperationItem))
    assert len(items) == 1
    assert items[0].outcome == "failed"
    assert items[0].retryable is True

    operation = query(select(BatchOperation))[0]
    assert operation.status == "aborted"
    assert operation.abort_reason == "UNEXPECTED_ERROR"
    assert operation.succeeded == 0
    assert operation.failed == 1
    assert operation.processed == (
        operation.succeeded
        + operation.failed
        + operation.uncertain
        + operation.skipped
        + operation.not_executed
    )


@pytest.mark.skipif(
    not _postgres_only(),
    reason="SAVEPOINT is committed at RELEASE by pysqlite, so SQLite cannot "
    "demonstrate that an outer rollback discards the transition",
)
def test_r3_item_write_failure_discards_the_transition(
    api_as, make_order, query, monkeypatch
):
    """Nothing commits when the item row cannot be written.

    The order change, its History row, its OperationLog entry, its Outbox event
    and the item result are one transaction. If the last of those fails, the
    first four must not survive: a committed transition that no batch query can
    explain is worse than a failed batch.
    """
    order_id = make_order()
    _fault_in_item_write(monkeypatch)

    response = _post(api_as("admin"), [order_id], key="r3-fault-pg")
    assert response.status_code == 200, response.text

    # The order did not move.
    assert query(select(Order).where(Order.id == order_id))[0].status == "created"
    # None of the sibling writes survived the rollback.
    assert (
        query(
            select(OrderStatusHistory).where(
                OrderStatusHistory.order_id == order_id
            )
        )
        == []
    )
    assert query(select(OperationLog).where(OperationLog.target_id == str(order_id))) == []
    assert (
        query(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == str(order_id))
        )
        == []
    )


def test_r3_unrecorded_item_is_not_retried_when_rollback_fails():
    """An unconfirmed rollback is an unknown outcome, so it is not retryable.

    Tested on the helper directly: patching ``AsyncSession.rollback`` globally
    would also break the fixtures that clean up around this test.
    """

    class _CleanRollback:
        async def rollback(self) -> None:
            return None

    class _FailingRollback:
        async def rollback(self) -> None:
            raise RuntimeError("rollback failed too")

    from app.services import order_batch_service

    clean = asyncio.run(order_batch_service._discard_unrecorded_item(_CleanRollback()))
    unknown = asyncio.run(
        order_batch_service._discard_unrecorded_item(_FailingRollback())
    )

    assert clean == ("ITEM_PERSISTENCE_FAILED", True)
    assert unknown == ("ITEM_PERSISTENCE_UNKNOWN", False)
