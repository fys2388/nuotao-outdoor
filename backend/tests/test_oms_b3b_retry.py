"""Phase 1-B3-B — retrying the failed items of a batch operation.

The retry endpoint has to answer one question correctly: *may this item be run
again?* The review fixed the answer per outcome, and the risk is that a second
path (a fresh batch key, an explicit item list, a double click) answers it
differently. These tests therefore pin each outcome individually and then check
the properties the review asked for: a new child operation, an unmodified
parent, workspace isolation, and the same batch-level idempotency the first
execution already has.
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
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.schemas.user import UserResponse
from app.services import batch_operation_service

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

WORKSPACE = DEFAULT_WORKSPACE_ID
OTHER_WORKSPACE = UUID("00000000-0000-0000-0000-0000000000ff")
BATCH_URL = "/api/v1/oms/orders/batch/status"


def _retry_url(operation_id) -> str:
    return f"/api/v1/oms/batch-operations/{operation_id}/retry-failed"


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

    def _switch(role: str, *, workspace_id: UUID = WORKSPACE) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: _user(role)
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
    def _make(*, status: str = "created", workspace_id: UUID = WORKSPACE) -> UUID:
        order_id = uuid4()
        order = Order(
            id=order_id,
            workspace_id=workspace_id,
            external_order_id=f"B3BR-{uuid4().hex[:10]}",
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


@pytest.fixture()
def seed_operation(db_session):
    """Insert a finished operation with one item per outcome requested.

    The retry endpoint only reads the parent, so the parent is built directly
    here: this isolates *which outcomes are retryable* from *how an outcome was
    produced*, which the B3-A suites already cover.
    """

    def _seed(
        *,
        items: list[dict],
        workspace_id: UUID = WORKSPACE,
        dimension: str = "order",
        target_status: str = "confirmed",
        expected_current_status: str | None = None,
        batch_id: str | None = None,
    ):
        operation_id = uuid4()
        batch_id = batch_id or f"b_{uuid4().hex[:24]}"

        async def _go():
            # The counters must satisfy
            # processed = succeeded + failed + uncertain + skipped + not_executed,
            # so they are derived from the seeded outcomes rather than assumed.
            counts = dict.fromkeys(
                ("succeeded", "failed", "uncertain", "skipped", "not_executed"), 0
            )
            for spec in items:
                outcome = spec.get("outcome", "failed")
                if outcome in counts:
                    counts[outcome] += 1

            session_operation = BatchOperation(
                id=operation_id,
                workspace_id=workspace_id,
                batch_id=batch_id,
                request_fingerprint=uuid4().hex,
                operation_type="order_status_transition",
                dimension=dimension,
                target_status=target_status,
                expected_current_status=expected_current_status,
                actor_id="u-1",
                actor_type="user",
                source="api",
                status="completed",
                total=len(items),
                processed=sum(counts.values()),
                **counts,
            )
            db_session.add(session_operation)
            await db_session.flush()

            item_ids = []
            for spec in items:
                row = BatchOperationItem(
                    workspace_id=workspace_id,
                    operation_id=operation_id,
                    order_id=spec["order_id"],
                    outcome=spec.get("outcome", "failed"),
                    error_code=spec.get("error_code"),
                    retryable=spec.get("retryable", False),
                )
                db_session.add(row)
                await db_session.flush()
                item_ids.append(row.id)
            await db_session.commit()
            return operation_id, batch_id, item_ids

        return asyncio.run(_go())

    return _seed


# --------------------------------------------------------------------------- #
# Retryability, one outcome at a time
# --------------------------------------------------------------------------- #


def test_retry_runs_the_failed_item_and_creates_a_child_operation(
    api_as, make_order, seed_operation, query
):
    """The happy path: one retryable failure becomes one new operation."""
    order_id = make_order()
    parent_id, parent_batch_id, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}]
    )

    response = api_as("admin").post(_retry_url(parent_id), json={"new_batch_key": "retry-test"})
    assert response.status_code == 200, response.text
    body = response.json()

    # A new operation, linked to the parent.
    assert body["parent_operation_id"] == str(parent_id)
    assert body["retried_from"] == parent_batch_id
    assert body["batch_id"] != parent_batch_id
    assert body["operation_id"] != str(parent_id)
    assert body["new_batch_key"] == "retry-test"
    assert body["succeeded"] == 1
    assert body["items"][0]["outcome"] == "success"
    assert body["items"][0]["to_status"] == "confirmed"

    # The order really moved.
    assert query(select(Order).where(Order.id == order_id))[0].status == "confirmed"
    assert len(query(select(OrderStatusHistory))) == 1

    # Both operations exist, and the child points at the parent.
    operations = {op.id: op for op in query(select(BatchOperation))}
    assert set(operations) == {parent_id, UUID(body["operation_id"])}
    child = operations[UUID(body["operation_id"])]
    assert child.parent_operation_id == parent_id
    assert child.status == "completed"


def test_retry_refuses_a_failed_item_that_is_not_retryable(
    api_as, make_order, seed_operation, query
):
    """``failed`` with ``retryable`` false is a permanent refusal."""
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": False}]
    )

    response = api_as("admin").post(_retry_url(parent_id), json={"new_batch_key": "retry-test"})
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "NOTHING_TO_RETRY"

    assert query(select(Order).where(Order.id == order_id))[0].status == "created"
    assert query(select(OrderStatusHistory)) == []


def test_retry_refuses_an_uncertain_item_even_when_flagged_retryable(
    api_as, make_order, seed_operation, query
):
    """An unknown commit outcome must be verified, never silently re-run.

    ``retryable`` is deliberately set to true here: the refusal has to come from
    the outcome itself, not from the flag, so no future writer can widen the rule
    by setting the flag.
    """
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "uncertain", "retryable": True}]
    )

    response = api_as("admin").post(_retry_url(parent_id), json={"new_batch_key": "retry-test"})
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "NOTHING_TO_RETRY"
    assert query(select(Order).where(Order.id == order_id))[0].status == "created"


def test_retry_refuses_an_uncertain_commit_code(
    api_as, make_order, seed_operation, query
):
    """``COMMIT_OUTCOME_UNKNOWN`` cannot be laundered into a retry."""
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[
            {
                "order_id": order_id,
                "outcome": "failed",
                "error_code": "COMMIT_OUTCOME_UNKNOWN",
                "retryable": True,
            }
        ]
    )

    response = api_as("admin").post(_retry_url(parent_id), json={"new_batch_key": "retry-test"})
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "NOTHING_TO_RETRY"
    assert query(select(Order).where(Order.id == order_id))[0].status == "created"


@pytest.mark.parametrize(
    ("outcome", "retryable"),
    [("succeeded", False), ("skipped", False), ("not_executed", False), ("pending", False)],
)
def test_retry_refuses_every_other_outcome(
    api_as, make_order, seed_operation, query, outcome, retryable
):
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": outcome, "retryable": retryable}]
    )

    response = api_as("admin").post(_retry_url(parent_id), json={"new_batch_key": "retry-test"})
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "NOTHING_TO_RETRY"


def test_retry_mixed_operation_only_runs_the_retryable_items(
    api_as, make_order, seed_operation, query
):
    """A full retry picks the eligible items and leaves the rest alone."""
    good = make_order()
    bad_permanent = make_order(status="confirmed")
    parent_id, _, _ = seed_operation(
        items=[
            {"order_id": good, "outcome": "failed", "retryable": True},
            {"order_id": bad_permanent, "outcome": "failed", "retryable": False},
            {"order_id": uuid4(), "outcome": "succeeded", "retryable": False},
        ]
    )

    response = api_as("admin").post(_retry_url(parent_id), json={"new_batch_key": "retry-test"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert [item["order_id"] for item in body["items"]] == [str(good)]
    assert query(select(Order).where(Order.id == good))[0].status == "confirmed"


def test_retry_accepts_an_explicit_item_subset(
    api_as, make_order, seed_operation, query
):
    """Only the named items run, even when others are eligible."""
    first = make_order()
    second = make_order()
    parent_id, _, item_ids = seed_operation(
        items=[
            {"order_id": first, "outcome": "failed", "retryable": True},
            {"order_id": second, "outcome": "failed", "retryable": True},
        ]
    )

    response = api_as("admin").post(
        _retry_url(parent_id), json={"new_batch_key": "retry-subset", "item_ids": [str(item_ids[1])]}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert [item["order_id"] for item in body["items"]] == [str(second)]

    assert query(select(Order).where(Order.id == first))[0].status == "created"
    assert query(select(Order).where(Order.id == second))[0].status == "confirmed"


def test_retry_refuses_a_subset_containing_a_succeeded_item(
    api_as, make_order, seed_operation, query
):
    """An explicit list is exact: a non-retryable member refuses the call."""
    retryable = make_order()
    done = make_order()
    parent_id, _, item_ids = seed_operation(
        items=[
            {"order_id": retryable, "outcome": "failed", "retryable": True},
            {"order_id": done, "outcome": "succeeded", "retryable": False},
        ]
    )

    response = api_as("admin").post(
        _retry_url(parent_id),
        json={"new_batch_key": "retry-subset", "item_ids": [str(item_ids[0]), str(item_ids[1])]},
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "ITEM_NOT_RETRYABLE"

    assert query(select(Order).where(Order.id == retryable))[0].status == "created"


def test_retry_refuses_an_item_from_another_operation(
    api_as, make_order, seed_operation, query
):
    """Item ids cannot be used to reach across operations."""
    mine = make_order()
    other = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": mine, "outcome": "failed", "retryable": True}]
    )
    _, _, foreign_item_ids = seed_operation(
        items=[{"order_id": other, "outcome": "failed", "retryable": True}]
    )

    response = api_as("admin").post(
        _retry_url(parent_id), json={"new_batch_key": "retry-subset", "item_ids": [str(foreign_item_ids[0])]}
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "ITEM_NOT_IN_OPERATION"
    assert query(select(Order).where(Order.id == mine))[0].status == "created"


# --------------------------------------------------------------------------- #
# Isolation and identity
# --------------------------------------------------------------------------- #


def test_retry_returns_404_for_another_workspace(api_as, make_order, seed_operation):
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}],
        workspace_id=OTHER_WORKSPACE,
    )

    response = api_as("admin").post(_retry_url(parent_id), json={"new_batch_key": "retry-test"})
    assert response.status_code == 404, response.text


def test_retry_returns_404_for_an_unknown_operation(api_as):
    response = api_as("admin").post(_retry_url(uuid4()), json={"new_batch_key": "retry-test"})
    assert response.status_code == 404, response.text


def test_retry_requires_the_batch_permission(api_as, make_order, seed_operation):
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}]
    )

    response = api_as("viewer").post(_retry_url(parent_id), json={"new_batch_key": "retry-test"})
    assert response.status_code == 403, response.text


def test_retry_refuses_the_parent_batch_key(api_as, make_order, seed_operation, query):
    """Reusing the parent's key would merge two audit identities.

    The raw key is not stored, so the endpoint compares the *derived* batch id.
    Seeding the parent with a known derivation is what makes that comparison
    testable at all.
    """
    from app.services.order_batch_service import derive_batch_id

    order_id = make_order()
    parent_key = "parent-original-key"
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}],
        batch_id=derive_batch_id(WORKSPACE, parent_key),
    )

    response = api_as("admin").post(
        _retry_url(parent_id), json={"new_batch_key": parent_key}
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "RETRY_REQUIRES_NEW_BATCH_KEY"

    # Nothing ran.
    assert query(select(Order).where(Order.id == order_id))[0].status == "created"
    assert len(query(select(BatchOperation))) == 1
    assert len(query(select(OrderStatusHistory))) == 0


def test_retry_keeps_the_parent_untouched(api_as, make_order, seed_operation, query):
    """The parent operation and its item results are read-only."""
    order_id = make_order()
    parent_id, _, item_ids = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}]
    )

    before_op = query(select(BatchOperation).where(BatchOperation.id == parent_id))[0]
    snapshot = (
        before_op.status,
        before_op.total,
        before_op.processed,
        before_op.succeeded,
        before_op.failed,
    )
    before_item = query(
        select(BatchOperationItem).where(BatchOperationItem.id == item_ids[0])
    )[0]
    item_snapshot = (
        before_item.outcome,
        before_item.retryable,
        before_item.history_id,
        before_item.to_status,
    )

    assert api_as("admin").post(_retry_url(parent_id), json={"new_batch_key": "retry-test"}).status_code == 200

    after_op = query(select(BatchOperation).where(BatchOperation.id == parent_id))[0]
    assert (
        after_op.status,
        after_op.total,
        after_op.processed,
        after_op.succeeded,
        after_op.failed,
    ) == snapshot

    after_item = query(
        select(BatchOperationItem).where(BatchOperationItem.id == item_ids[0])
    )[0]
    assert (
        after_item.outcome,
        after_item.retryable,
        after_item.history_id,
        after_item.to_status,
    ) == item_snapshot


# --------------------------------------------------------------------------- #
# Idempotency of the retry request itself
# --------------------------------------------------------------------------- #


def test_retry_with_the_same_key_replays(
    api_as, make_order, seed_operation, query
):
    """A repeated retry must not execute the order twice."""
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}]
    )

    first = api_as("admin").post(
        _retry_url(parent_id), json={"new_batch_key": "retry-once"}
    )
    second = api_as("admin").post(
        _retry_url(parent_id), json={"new_batch_key": "retry-once"}
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json()["items"][0]["replayed"] is True
    assert second.json()["operation_id"] == first.json()["operation_id"]

    assert len(query(select(OrderStatusHistory))) == 1
    # parent + one child
    assert len(query(select(BatchOperation))) == 2


def test_retry_reusing_a_key_for_a_different_parent_is_refused(
    api_as, make_order, seed_operation, query
):
    """One retry key cannot describe two different parents."""
    first_order = make_order()
    second_order = make_order()
    parent_a, _, _ = seed_operation(
        items=[{"order_id": first_order, "outcome": "failed", "retryable": True}]
    )
    parent_b, _, _ = seed_operation(
        items=[{"order_id": second_order, "outcome": "failed", "retryable": True}]
    )

    first = api_as("admin").post(
        _retry_url(parent_a), json={"new_batch_key": "retry-shared"}
    )
    assert first.status_code == 200, first.text

    second = api_as("admin").post(
        _retry_url(parent_b), json={"new_batch_key": "retry-shared"}
    )
    assert second.status_code == 409, second.text
    assert (
        second.json()["detail"]["code"]
        == "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST"
    )
    assert query(select(Order).where(Order.id == second_order))[0].status == "created"


def test_retry_aborts_when_the_item_cannot_be_recorded(
    api_as, make_order, seed_operation, query, monkeypatch
):
    """A retry is a normal batch, so its atomicity guarantee still applies."""
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}]
    )

    async def _explode(*args, **kwargs):
        raise RuntimeError("item write failed on purpose")

    monkeypatch.setattr(batch_operation_service, "mark_item_in_session", _explode)

    response = api_as("admin").post(
        _retry_url(parent_id), json={"new_batch_key": "retry-fault"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["aborted"] is True
    assert body["abort_reason"] == "UNEXPECTED_ERROR"

    child = query(
        select(BatchOperation).where(BatchOperation.id == UUID(body["operation_id"]))
    )[0]
    assert child.status == "aborted"
    assert child.succeeded == 0

    child_items = query(
        select(BatchOperationItem).where(
            BatchOperationItem.operation_id == UUID(body["operation_id"])
        )
    )
    assert child_items[0].outcome == "failed"


# --------------------------------------------------------------------------- #
# B3-B R1 — the retry request carries its own identity
#
# The server must never invent the key. If it did, a response lost in transit
# would be resubmitted under a fresh identity and the same order would execute
# twice; that is the one hole the review found in the first delivery.
# --------------------------------------------------------------------------- #


def test_retry_requires_a_batch_key(api_as, make_order, seed_operation, query):
    """No key, no retry: nothing is created and nothing executes."""
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}]
    )

    response = api_as("admin").post(_retry_url(parent_id), json={})
    assert response.status_code == 422, response.text

    assert query(select(Order).where(Order.id == order_id))[0].status == "created"
    assert len(query(select(OrderStatusHistory))) == 0
    assert len(query(select(BatchOperation))) == 1  # the parent only


def test_retry_rejects_a_blank_batch_key(api_as, make_order, seed_operation, query):
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}]
    )

    response = api_as("admin").post(
        _retry_url(parent_id), json={"new_batch_key": ""}
    )
    assert response.status_code == 422, response.text
    assert query(select(Order).where(Order.id == order_id))[0].status == "created"


def test_retry_same_key_same_subset_replays_the_same_operation(
    api_as, make_order, seed_operation, query
):
    """The whole point of the required key: same request, same operation."""
    first_order = make_order()
    second_order = make_order()
    parent_id, _, item_ids = seed_operation(
        items=[
            {"order_id": first_order, "outcome": "failed", "retryable": True},
            {"order_id": second_order, "outcome": "failed", "retryable": True},
        ]
    )
    body = {"new_batch_key": "retry-stable", "item_ids": [str(item_ids[0])]}

    first = api_as("admin").post(_retry_url(parent_id), json=body)
    second = api_as("admin").post(_retry_url(parent_id), json=body)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json()["operation_id"] == first.json()["operation_id"]
    assert second.json()["items"][0]["replayed"] is True
    # parent + one child, and one audit row for the one order that ran.
    assert len(query(select(BatchOperation))) == 2
    assert len(query(select(OrderStatusHistory))) == 1


def test_retry_same_key_different_subset_conflicts(
    api_as, make_order, seed_operation, query
):
    """Same key, different content is a conflict, not a silent replay."""
    first_order = make_order()
    second_order = make_order()
    parent_id, _, item_ids = seed_operation(
        items=[
            {"order_id": first_order, "outcome": "failed", "retryable": True},
            {"order_id": second_order, "outcome": "failed", "retryable": True},
        ]
    )

    first = api_as("admin").post(
        _retry_url(parent_id),
        json={"new_batch_key": "retry-shift", "item_ids": [str(item_ids[0])]},
    )
    assert first.status_code == 200, first.text

    second = api_as("admin").post(
        _retry_url(parent_id),
        json={"new_batch_key": "retry-shift", "item_ids": [str(item_ids[1])]},
    )
    assert second.status_code == 409, second.text
    assert (
        second.json()["detail"]["code"]
        == "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST"
    )

    # The refused request executed nothing: the second order never moved.
    assert query(select(Order).where(Order.id == second_order))[0].status == "created"
    assert len(query(select(OrderStatusHistory))) == 1
    assert len(query(select(BatchOperation))) == 2


def test_retry_survives_a_lost_response(api_as, make_order, seed_operation, query):
    """A timeout followed by a resubmission must not run the order twice.

    The first call is assumed to have succeeded while its response never reached
    the client, so the client sends the identical request again. Because the key
    is the caller's, the second call lands on the operation the first one
    created instead of opening a new one.
    """
    order_id = make_order()
    parent_id, _, _ = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}]
    )
    body = {"new_batch_key": "retry-lost-response"}

    first = api_as("admin").post(_retry_url(parent_id), json=body)
    assert first.status_code == 200, first.text
    history_after_first = len(query(select(OrderStatusHistory)))
    operations_after_first = len(query(select(BatchOperation)))

    # The client "retries" because it never saw the first response.
    second = api_as("admin").post(_retry_url(parent_id), json=body)
    assert second.status_code == 200, second.text

    assert second.json()["operation_id"] == first.json()["operation_id"]
    assert second.json()["items"][0]["replayed"] is True
    # No second transition, no second audit row, no second child operation.
    assert len(query(select(OrderStatusHistory))) == history_after_first == 1
    assert len(query(select(BatchOperation))) == operations_after_first == 2
    assert query(select(Order).where(Order.id == order_id))[0].status == "confirmed"


def test_retry_replay_leaves_the_parent_untouched(
    api_as, make_order, seed_operation, query
):
    """Replaying a retry rewrites neither the parent nor its items."""
    order_id = make_order()
    parent_id, _, item_ids = seed_operation(
        items=[{"order_id": order_id, "outcome": "failed", "retryable": True}]
    )
    body = {"new_batch_key": "retry-parent-safe"}

    assert api_as("admin").post(_retry_url(parent_id), json=body).status_code == 200

    parent_before = query(
        select(BatchOperation).where(BatchOperation.id == parent_id)
    )[0]
    item_before = query(
        select(BatchOperationItem).where(BatchOperationItem.id == item_ids[0])
    )[0]
    snapshot = (
        parent_before.status,
        parent_before.processed,
        parent_before.succeeded,
        parent_before.failed,
        item_before.outcome,
        item_before.retryable,
        item_before.history_id,
    )

    assert api_as("admin").post(_retry_url(parent_id), json=body).status_code == 200

    parent_after = query(
        select(BatchOperation).where(BatchOperation.id == parent_id)
    )[0]
    item_after = query(
        select(BatchOperationItem).where(BatchOperationItem.id == item_ids[0])
    )[0]
    assert (
        parent_after.status,
        parent_after.processed,
        parent_after.succeeded,
        parent_after.failed,
        item_after.outcome,
        item_after.retryable,
        item_after.history_id,
    ) == snapshot
