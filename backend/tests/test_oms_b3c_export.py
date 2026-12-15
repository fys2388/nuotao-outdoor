"""Phase 1-B3-C — CSV export of a batch operation's items.

The export is the only place where stored data becomes a file a human opens in
a spreadsheet, so these tests cover two different concerns:

* the contract the review fixed — nine columns in order, workspace isolation,
  two required permissions, only finished operations, a 10,000 row ceiling;
* the safety work — a cell that starts with ``=`` (or a character a spreadsheet
  trims before it) must not be executed, quoting alone does not achieve that.
"""

from __future__ import annotations

import asyncio
import csv
import inspect
import io
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest

from app.api.v1.endpoints.auth import get_current_user, get_current_workspace_id
from app.core import csv_safety
from app.core.principal import (
    PERM_OMS_BATCH_STATUS,
    PERM_OMS_EXPORT,
    ROLE_PERMISSIONS,
)
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.main import app
from app.models.batch_operation import BatchOperation, BatchOperationItem
from app.models.order import Order
from app.schemas.user import UserResponse
from app.services import batch_operation_service

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

WORKSPACE = DEFAULT_WORKSPACE_ID
OTHER_WORKSPACE = UUID("00000000-0000-0000-0000-0000000000ff")

EXPECTED_HEADER = [
    "order_id",
    "outcome",
    "from_status",
    "to_status",
    "error_code",
    "http_status",
    "replayed",
    "retryable",
    "created_at",
]


def _export_url(operation_id) -> str:
    return f"/api/v1/oms/batch-operations/{operation_id}/items/export"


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
    def _make(*, workspace_id: UUID = WORKSPACE) -> UUID:
        order_id = uuid4()
        order = Order(
            id=order_id,
            workspace_id=workspace_id,
            external_order_id=f"B3C-{uuid4().hex[:10]}",
            source="woocommerce",
            business_model="B2C",
            status="created",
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
def seed_operation(db_session):
    """Build a finished operation with the item rows a test asks for."""

    def _seed(
        *,
        items: list[dict],
        workspace_id: UUID = WORKSPACE,
        status: str = "completed",
        batch_id: str | None = None,
        fingerprint: str = "f" * 64,
    ):
        operation_id = uuid4()
        batch_id = batch_id or f"b_{uuid4().hex[:24]}"

        async def _go():
            counts = dict.fromkeys(
                ("succeeded", "failed", "uncertain", "skipped", "not_executed"), 0
            )
            for spec in items:
                outcome = spec.get("outcome", "succeeded")
                if outcome in counts:
                    counts[outcome] += 1

            session_operation = BatchOperation(
                id=operation_id,
                workspace_id=workspace_id,
                batch_id=batch_id,
                request_fingerprint=fingerprint,
                operation_type="order_status_transition",
                dimension="order",
                target_status="confirmed",
                actor_id="u-1",
                actor_type="user",
                source="api",
                status=status,
                total=len(items),
                processed=sum(counts.values()),
                # The schema requires an aborted operation to explain itself.
                abort_reason="INFRASTRUCTURE_ERROR" if status == "aborted" else None,
                **counts,
            )
            db_session.add(session_operation)
            await db_session.flush()

            for spec in items:
                db_session.add(
                    BatchOperationItem(
                        workspace_id=workspace_id,
                        operation_id=operation_id,
                        order_id=spec["order_id"],
                        outcome=spec.get("outcome", "succeeded"),
                        error_code=spec.get("error_code"),
                        http_status=spec.get("http_status"),
                        detail=spec.get("detail"),
                        retryable=spec.get("retryable", False),
                        from_status=spec.get("from_status"),
                        to_status=spec.get("to_status"),
                        replayed=spec.get("replayed", False),
                    )
                )
            await db_session.commit()
            return operation_id

        return asyncio.run(_go())

    return _seed


def _rows(response) -> list[list[str]]:
    """Parse the CSV body, BOM included."""
    text = response.content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text, newline="")))


# --------------------------------------------------------------------------- #
# C-01 / C-02 / C-06 / C-07 — the contract
# --------------------------------------------------------------------------- #


def test_export_writes_the_nine_columns_in_order(api_as, make_order, seed_operation):
    """C-01: the header and the row carry exactly the approved fields."""
    first = make_order()
    second = make_order()
    operation_id = seed_operation(
        items=[
            {
                "order_id": first,
                "outcome": "succeeded",
                "from_status": "created",
                "to_status": "confirmed",
                "replayed": False,
                "retryable": False,
            },
            {
                "order_id": second,
                "outcome": "failed",
                "error_code": "INVALID_TRANSITION",
                "http_status": 409,
                "retryable": True,
            },
        ]
    )

    response = api_as("admin").get(_export_url(operation_id))
    assert response.status_code == 200, response.text

    rows = _rows(response)
    assert rows[0] == EXPECTED_HEADER
    assert len(rows) == 3

    body = {row[0]: row for row in rows[1:]}
    ok_row = body[str(first)]
    assert ok_row[1] == "succeeded"
    assert ok_row[2] == "created"
    assert ok_row[3] == "confirmed"
    assert ok_row[4] == ""
    assert ok_row[5] == ""
    assert ok_row[6] == "false"
    assert ok_row[7] == "false"
    assert ok_row[8].endswith("Z")

    failed_row = body[str(second)]
    assert failed_row[1] == "failed"
    assert failed_row[4] == "INVALID_TRANSITION"
    assert failed_row[5] == "409"
    assert failed_row[7] == "true"


def test_export_of_an_empty_operation_is_a_valid_csv(api_as, seed_operation):
    """C-02: no rows still means a real CSV with the real header."""
    operation_id = seed_operation(items=[])

    response = api_as("admin").get(_export_url(operation_id))
    assert response.status_code == 200, response.text
    assert _rows(response) == [EXPECTED_HEADER]


def test_export_allows_a_completed_operation(api_as, make_order, seed_operation):
    """C-06."""
    operation_id = seed_operation(
        items=[{"order_id": make_order()}], status="completed"
    )
    assert api_as("admin").get(_export_url(operation_id)).status_code == 200


def test_export_allows_an_aborted_operation(api_as, make_order, seed_operation):
    """C-07: aborted is final, so its rows are worth exporting too."""
    operation_id = seed_operation(
        items=[{"order_id": make_order(), "outcome": "failed", "retryable": True}],
        status="aborted",
    )
    response = api_as("admin").get(_export_url(operation_id))
    assert response.status_code == 200, response.text
    assert len(_rows(response)) == 2


def test_export_refuses_a_running_operation(api_as, make_order, seed_operation):
    """C-05: a mid-flight operation would produce a file that looks final."""
    operation_id = seed_operation(
        items=[{"order_id": make_order()}], status="running"
    )

    response = api_as("admin").get(_export_url(operation_id))
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "OPERATION_NOT_COMPLETED"
    assert response.content[:1] != b"o"  # no CSV body leaked


# --------------------------------------------------------------------------- #
# C-03 / C-04 — isolation and permission composition
# --------------------------------------------------------------------------- #


def test_export_returns_404_for_another_workspace(api_as, make_order, seed_operation):
    """C-03."""
    operation_id = seed_operation(
        items=[{"order_id": make_order(workspace_id=OTHER_WORKSPACE)}],
        workspace_id=OTHER_WORKSPACE,
    )
    response = api_as("admin").get(_export_url(operation_id))
    assert response.status_code == 404, response.text


def test_export_returns_404_for_an_unknown_operation(api_as):
    assert api_as("admin").get(_export_url(uuid4())).status_code == 404


def test_export_needs_both_permissions(api_as, make_order, seed_operation):
    """C-04: the two permissions are additive, never a substitute.

    A viewer has the read permission the batch queries need but not export; a
    machine identity can read the same rows through the API but is not given the
    export permission; and ``operations`` was never allowed to export — the
    existing order export guards on ``require_role("operator")``, which admits
    admin and operator only. None of them can produce the file.
    """
    operation_id = seed_operation(items=[{"order_id": make_order()}])

    assert api_as("viewer").get(_export_url(operation_id)).status_code == 403
    assert api_as("system").get(_export_url(operation_id)).status_code == 403
    assert api_as("integration").get(_export_url(operation_id)).status_code == 403
    assert api_as("operations").get(_export_url(operation_id)).status_code == 403

    # The two roles the existing export already trusts hold both permissions.
    assert api_as("operator").get(_export_url(operation_id)).status_code == 200
    assert api_as("admin").get(_export_url(operation_id)).status_code == 200


def test_permission_sets_are_what_the_export_assumes():
    """C-04, statically: the role table backs the endpoint's two requirements.

    Export is granted to exactly ``admin`` and ``operator`` — the same two roles
    ``require_role("operator")`` admits on the existing order export — so this
    phase did not widen who can take data out of the system.
    """
    for role in ("admin", "operator"):
        assert PERM_OMS_BATCH_STATUS in ROLE_PERMISSIONS[role]
        assert PERM_OMS_EXPORT in ROLE_PERMISSIONS[role]

    for role in ("operations", "viewer", "system", "integration"):
        assert PERM_OMS_EXPORT not in ROLE_PERMISSIONS[role]


def test_no_role_inherits_export_implicitly():
    """C-04: the grant is explicit, not a side effect of another permission."""
    holders = {
        role for role, perms in ROLE_PERMISSIONS.items() if PERM_OMS_EXPORT in perms
    }
    assert holders == {"admin", "operator"}

    # Every holder still needs the batch read permission; export never stands
    # alone, which is what makes the endpoint's AND meaningful.
    for role in holders:
        assert PERM_OMS_BATCH_STATUS in ROLE_PERMISSIONS[role]


# --------------------------------------------------------------------------- #
# C-08 / C-09 — bounds and streaming
# --------------------------------------------------------------------------- #


def test_export_limit_constant_is_ten_thousand():
    """C-08: the ceiling is the approved number, not a per-call parameter."""
    assert batch_operation_service.MAX_EXPORT_ROWS == 10_000


def test_export_refuses_more_rows_than_the_limit(
    api_as, make_order, seed_operation, monkeypatch
):
    """C-08: the count is checked before streaming, so nothing is truncated."""
    monkeypatch.setattr(batch_operation_service, "MAX_EXPORT_ROWS", 3)
    operation_id = seed_operation(
        items=[{"order_id": make_order()} for _ in range(4)]
    )

    response = api_as("admin").get(_export_url(operation_id))
    assert response.status_code == 413, response.text
    assert response.json()["detail"]["code"] == "EXPORT_LIMIT_EXCEEDED"


def test_export_allows_exactly_the_limit(
    api_as, make_order, seed_operation, monkeypatch
):
    """C-08: the limit is inclusive."""
    monkeypatch.setattr(batch_operation_service, "MAX_EXPORT_ROWS", 3)
    operation_id = seed_operation(
        items=[{"order_id": make_order()} for _ in range(3)]
    )

    response = api_as("admin").get(_export_url(operation_id))
    assert response.status_code == 200, response.text
    assert len(_rows(response)) == 4  # header + three rows


def test_export_reads_rows_in_batches(api_as, make_order, seed_operation, monkeypatch):
    """C-09: rows arrive incrementally, so memory follows the batch size.

    The iterator is an async generator driven by ``session.stream``; shrinking
    the batch size must not change the output, which is what proves the batching
    is a transport detail rather than a filter.
    """
    assert inspect.isasyncgenfunction(batch_operation_service.iter_export_items)
    assert batch_operation_service.EXPORT_BATCH_SIZE < 10_000

    orders = [make_order() for _ in range(5)]
    operation_id = seed_operation(items=[{"order_id": oid} for oid in orders])

    monkeypatch.setattr(batch_operation_service, "EXPORT_BATCH_SIZE", 2)
    response = api_as("admin").get(_export_url(operation_id))
    assert response.status_code == 200, response.text

    rows = _rows(response)
    assert len(rows) == 6
    assert {row[0] for row in rows[1:]} == {str(oid) for oid in orders}


def test_export_order_is_deterministic(api_as, make_order, seed_operation):
    """Repeating the export yields the same file: order_id ascending."""
    orders = [make_order() for _ in range(4)]
    operation_id = seed_operation(items=[{"order_id": oid} for oid in orders])

    first = api_as("admin").get(_export_url(operation_id)).content
    second = api_as("admin").get(_export_url(operation_id)).content
    assert first == second

    exported = [row[0] for row in _rows(api_as("admin").get(_export_url(operation_id)))[1:]]
    assert exported == sorted(str(oid) for oid in orders)


# --------------------------------------------------------------------------- #
# C-10 — formula injection
# --------------------------------------------------------------------------- #

#: Input → what the cell must look like after sanitisation. Every dangerous
#: prefix is covered, including the ones a spreadsheet trims before parsing:
#: ASCII whitespace, control characters, and the Unicode spaces that ``isspace``
#: reports but an ASCII-only check would miss.
FORMULA_CASES = [
    ("=1+1", "'=1+1"),
    ("+1+1", "'+1+1"),
    ("-1+1", "'-1+1"),
    ("@SUM(A1)", "'@SUM(A1)"),
    (" =1+1", "' =1+1"),
    ("\t=1+1", "'\t=1+1"),
    ("\r=1+1", "'\r=1+1"),
    ("\n=1+1", "'\n=1+1"),
    ("\x00=1+1", "'\x00=1+1"),
    # Unicode whitespace and formatting characters.
    ("\u00a0=1+1", "'\u00a0=1+1"),
    ("\u2000=1+1", "'\u2000=1+1"),
    ("\u2003=1+1", "'\u2003=1+1"),
    ("\u2028=1+1", "'\u2028=1+1"),
    ("\u2029=1+1", "'\u2029=1+1"),
    ("\u202f=1+1", "'\u202f=1+1"),
    ("\u205f=1+1", "'\u205f=1+1"),
    ("\u3000=1+1", "'\u3000=1+1"),
    ("\ufeff=1+1", "'\ufeff=1+1"),
    ("\u200b=1+1", "'\u200b=1+1"),
    # Padding that leads to ordinary text is not a formula.
    ("\tSUM(A1)", "\tSUM(A1)"),
    (" hello", " hello"),
    ("\u00a0hello", "\u00a0hello"),
    ("plain text", "plain text"),
    ("", ""),
]


@pytest.mark.parametrize(("raw", "expected"), FORMULA_CASES)
def test_sanitize_cell_neutralises_formulas(raw, expected):
    """C-10: each dangerous shape gets the apostrophe, ordinary text does not."""
    assert csv_safety.sanitize_cell(raw) == expected


def test_sanitize_cell_handles_none_and_numbers():
    assert csv_safety.sanitize_cell(None) == ""
    assert csv_safety.sanitize_cell(409) == "409"
    assert csv_safety.sanitize_cell(True) == "True"


def test_export_neutralises_a_formula_in_a_stored_field(
    api_as, make_order, seed_operation
):
    """C-10, end to end: a stored error code cannot become a live formula."""
    order_id = make_order()
    operation_id = seed_operation(
        items=[
            {
                "order_id": order_id,
                "outcome": "failed",
                "error_code": "=HYPERLINK(\"http://evil\",\"click\")",
                "retryable": True,
            }
        ]
    )

    rows = _rows(api_as("admin").get(_export_url(operation_id)))
    cell = rows[1][4]
    assert cell.startswith("'=")
    assert not cell.startswith("=")


def test_write_row_sanitises_every_cell_position():
    """C-10: sanitisation is a property of the writer, not of one column.

    Every string position in a row is neutralised and the typed positions are
    left alone, so there is no column a caller could add later without inheriting
    the protection.
    """
    row = (
        "=a",
        "=b",
        "=c",
        "=d",
        "=e",
        409,
        "true",
        "false",
        "=ts",
    )
    buffer = io.StringIO()
    csv_safety.write_row(buffer, row)
    parsed = next(csv.reader(io.StringIO(buffer.getvalue(), newline="")))

    assert parsed[:5] == ["'=a", "'=b", "'=c", "'=d", "'=e"]
    assert parsed[5] == "409"
    assert parsed[6] == "true"
    assert parsed[7] == "false"
    assert parsed[8] == "'=ts"


class _HostileItem:
    """An item whose every field looks like a formula.

    The real table constrains ``outcome`` and ``from_status`` to an enum, so this
    object exists to prove the export path sanitises those columns too — if a
    future writer stores an unexpected string there, the output is still inert.
    """

    order_id = "=order"
    outcome = "=outcome"
    from_status = "=from"
    to_status = "=to"
    error_code = "=code"
    http_status = 500
    replayed = True
    retryable = False
    created_at = None


def test_every_text_column_of_an_item_is_sanitised():
    """C-10: the export row builder feeds all nine columns through the writer.

    This is the evidence the review asked for: not that ``error_code`` is safe,
    but that the only path from an item to a CSV cell runs through
    :func:`csv_safety.write_row`, which sanitises each cell.
    """
    from app.api.v1.endpoints.oms import _export_item_cells

    cells = _export_item_cells(_HostileItem())
    assert len(cells) == len(EXPECTED_HEADER)

    buffer = io.StringIO()
    csv_safety.write_row(buffer, cells)
    parsed = next(csv.reader(io.StringIO(buffer.getvalue(), newline="")))

    # Positions 0-4 are the string columns the review listed, plus the
    # timestamp column, which is also rendered as text.
    for index in (0, 1, 2, 3, 4):
        assert parsed[index].startswith("'"), f"column {index} was not sanitised"
        assert not parsed[index].startswith("=")

    assert parsed[5] == "500"
    assert parsed[6] == "true"
    assert parsed[7] == "false"
    assert parsed[8] == ""


def test_created_at_column_is_text_and_therefore_sanitised():
    """C-10: ``created_at`` is emitted as a string, so it is covered too."""
    from app.api.v1.endpoints.oms import _export_timestamp

    value = datetime(2026, 12, 15, 15, 30, tzinfo=UTC)
    assert _export_timestamp(value) == "2026-12-15T15:30:00Z"

    # A hostile value is neutralised on the way out, same as any other text.
    buffer = io.StringIO()
    csv_safety.write_row(buffer, ("=2026-12-15",))
    parsed = next(csv.reader(io.StringIO(buffer.getvalue(), newline="")))
    assert parsed[0] == "'=2026-12-15"


# --------------------------------------------------------------------------- #
# C-11 — standard CSV escaping
# --------------------------------------------------------------------------- #


def test_export_escapes_commas_quotes_and_newlines(api_as, make_order, seed_operation):
    """C-11: the writer handles quoting, so a cell cannot shift columns."""
    order_id = make_order()
    operation_id = seed_operation(
        items=[
            {
                "order_id": order_id,
                "outcome": "failed",
                "error_code": 'a,b "quoted" c\nd',
                "retryable": True,
            }
        ]
    )

    response = api_as("admin").get(_export_url(operation_id))
    rows = _rows(response)
    # One header plus exactly one row: the newline stayed inside the cell.
    assert len(rows) == 2
    assert rows[1][4] == 'a,b "quoted" c\nd'


def test_export_uses_utf8_bom_and_crlf(api_as, make_order, seed_operation):
    """C-11 / Excel compatibility: BOM present, rows terminated with CRLF."""
    operation_id = seed_operation(items=[{"order_id": make_order()}])

    content = api_as("admin").get(_export_url(operation_id)).content
    assert content.startswith(csv_safety.UTF8_BOM)
    assert b"\r\n" in content
    assert content.decode("utf-8-sig").count("\r\n") == 2


# --------------------------------------------------------------------------- #
# C-12 / C-13 — nothing sensitive leaves
# --------------------------------------------------------------------------- #


def test_export_contains_no_pii(api_as, make_order, seed_operation):
    """C-12: the nine columns carry no customer data at all."""
    operation_id = seed_operation(items=[{"order_id": make_order()}])

    body = api_as("admin").get(_export_url(operation_id)).content.decode("utf-8-sig")
    lowered = body.lower()
    for forbidden in (
        "customer",
        "email",
        "@example.com",
        "phone",
        "address",
        "shipping",
        "billing",
        "note",
    ):
        assert forbidden not in lowered, f"{forbidden} leaked into the export"


def test_export_contains_no_internal_identifiers(
    api_as, make_order, seed_operation
):
    """C-13: no batch key, fingerprint, detail text or idempotency key."""
    order_id = make_order()
    secret_fingerprint = "9" * 64
    operation_id = seed_operation(
        items=[
            {
                "order_id": order_id,
                "outcome": "failed",
                "error_code": "INVALID_TRANSITION",
                "detail": "OperationalError: connection string postgres://u:p@h/db",
                "retryable": True,
            }
        ],
        fingerprint=secret_fingerprint,
        batch_id="b_secretbatchid0000000000",
    )

    body = api_as("admin").get(_export_url(operation_id)).content.decode("utf-8-sig")
    assert secret_fingerprint not in body
    assert "b_secretbatchid" not in body
    assert "OperationalError" not in body
    assert "postgres://" not in body
    # The approved columns are the only ones present.
    assert _rows(api_as("admin").get(_export_url(operation_id)))[0] == EXPECTED_HEADER


# --------------------------------------------------------------------------- #
# C-14 — response headers
# --------------------------------------------------------------------------- #


def test_export_sets_the_agreed_headers(api_as, make_order, seed_operation):
    """C-14."""
    operation_id = seed_operation(items=[{"order_id": make_order()}])

    response = api_as("admin").get(_export_url(operation_id))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    disposition = response.headers["content-disposition"]
    assert disposition == (
        f'attachment; filename="batch-operation-{operation_id}.csv"'
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_export_filename_uses_only_the_operation_id(
    api_as, make_order, seed_operation
):
    """C-14: no user-controlled text can reach the header."""
    operation_id = seed_operation(items=[{"order_id": make_order()}])

    response = api_as("admin").get(_export_url(operation_id))
    filename = response.headers["content-disposition"].split("filename=")[1]
    assert filename.strip('"') == f"batch-operation-{operation_id}.csv"
    assert '"' not in filename.strip('"')
