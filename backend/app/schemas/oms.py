"""OMS canonical read-model schemas (R2-C Phase 1-A).

These models describe a **read-only projection** over the existing B2C and B2B
order tables. Nothing here is persisted; there is no ORM mapping and no table.

Statuses are exposed as three independent dimensions, each carrying its raw
source value, whether the value was derived, and any mapping warnings so a
consumer never mistakes ``unknown`` for a real state.
"""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 - Pydantic resolves field annotations at runtime
from decimal import Decimal  # noqa: TC003 - Pydantic resolves field annotations at runtime
from typing import Literal
from uuid import UUID  # noqa: TC003 - Pydantic resolves field annotations at runtime

from pydantic import BaseModel, ConfigDict, Field

OrderSourceType = Literal["b2c_order", "b2b_order"]


class UnifiedOrderItemOut(BaseModel):
    """Canonical order line."""

    model_config = ConfigDict(extra="forbid")

    source_item_id: UUID
    product_id: UUID | None = None
    sku: str | None = None
    name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    currency: str
    unit_cost: Decimal | None = None
    price_version_ref: UUID | None = None


class UnifiedOrderOut(BaseModel):
    """Canonical order (read-only projection)."""

    model_config = ConfigDict(extra="forbid")

    order_key: str = Field(description="<source_type>:<source_id>")
    workspace_id: UUID
    source_type: OrderSourceType
    source_id: UUID
    business_model: str
    order_number: str
    channel: str
    country: str | None = None
    currency: str

    subtotal: Decimal
    shipping_total: Decimal
    discount_total: Decimal
    total: Decimal
    tax_total: Decimal | None = None
    refunded_amount: Decimal | None = None
    payment_fee: Decimal | None = None

    # Three independent dimensions; never inferred from one another.
    order_status: str
    order_status_raw: str | None = None
    order_status_derived: bool = False
    payment_status: str
    payment_status_raw: str | None = None
    payment_status_derived: bool = False
    fulfillment_status: str
    fulfillment_status_raw: str | None = None
    fulfillment_status_derived: bool = False

    mapping_version: str
    mapping_warnings: list[str] = Field(default_factory=list)

    customer_ref: str | None = None
    agent_id: UUID | None = None
    quote_id: UUID | None = None
    contract_id: UUID | None = None
    tracking_number: str | None = None
    tracking_carrier: str | None = None
    trace_id: str | None = None

    items_count: int = 0
    first_item_name: str | None = None
    items: list[UnifiedOrderItemOut] | None = None

    created_at: datetime
    updated_at: datetime


class UnifiedOrderListOut(BaseModel):
    """Paged canonical order list with per-source availability."""

    model_config = ConfigDict(extra="forbid")

    items: list[UnifiedOrderOut]
    total: int
    limit: int
    offset: int
    mapping_version: str
    sources: dict[str, int] = Field(
        default_factory=dict,
        description="Row counts actually returned per source_type",
    )
    source_errors: dict[str, str] = Field(
        default_factory=dict,
        description="Source type -> error message when a source was unavailable",
    )
    partial: bool = Field(
        default=False,
        description="True when at least one source failed; totals then exclude it",
    )


# --------------------------------------------------------------------------- #
# Phase 1-B1: order status operations (write side)
# --------------------------------------------------------------------------- #

StatusDimension = Literal["order", "payment", "fulfillment"]


class StatusTransitionIn(BaseModel):
    """Request body for one status transition.

    ``extra="forbid"`` is deliberate: ``actor_id``, ``actor_type``,
    ``workspace_id``, ``roles``, ``permissions``, ``source`` and
    ``operator_verified`` are **not** accepted here, so a caller cannot try to
    smuggle an identity claim. Identity and the audit source come from the
    verified :class:`~app.core.principal.Principal` only.
    """

    model_config = ConfigDict(extra="forbid")

    dimension: StatusDimension
    target_status: str = Field(..., max_length=24)
    expected_current_status: str | None = Field(
        default=None,
        max_length=24,
        description=(
            "Optimistic guard: the status the caller believes is current. "
            "A mismatch returns 409 so a stale screen cannot overwrite a "
            "concurrent change."
        ),
    )
    reason: str | None = Field(
        default=None,
        max_length=2000,
        description="Human-readable reason; mandatory for a manual override.",
    )
    metadata: dict[str, str | int | float | bool | None] | None = Field(
        default=None,
        description=(
            "Business context only (for example tracking_number). Never used "
            "to identify the caller."
        ),
    )


class StatusTransitionOut(BaseModel):
    """Result of an accepted (or replayed) transition."""

    model_config = ConfigDict(extra="forbid")

    order_id: UUID
    dimension: str
    from_status: str | None
    to_status: str
    history_id: UUID
    trace_id: str | None = None
    replayed: bool = Field(
        default=False,
        description="True when an idempotency key returned a stored result",
    )


class StatusHistoryItemOut(BaseModel):
    """One append-only audit row."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    dimension: str
    from_status: str | None
    to_status: str
    actor_type: str
    actor_id: str
    source: str
    reason: str | None = None
    request_id: str | None = None
    trace_id: str | None = None
    created_at: datetime


class StatusHistoryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: UUID
    items: list[StatusHistoryItemOut]
    limit: int


class AllowedTransitionsOut(BaseModel):
    """Advisory list for the UI. Never an authorization decision."""

    model_config = ConfigDict(extra="forbid")

    order_id: UUID
    dimension: str
    current_status: str | None
    allowed: list[str]


# --------------------------------------------------------------------------- #
# Phase 1-B2: batch status operations
# --------------------------------------------------------------------------- #

BatchItemOutcomeLiteral = Literal["success", "failed", "uncertain", "skipped"]


class BatchStatusItemIn(BaseModel):
    """One order in a batch request.

    ``extra="forbid"`` keeps identity fields (``actor_id``, ``workspace_id``,
    ``source``, ``operator_verified`` …) out of the payload, exactly as the
    single-order endpoint does.
    """

    model_config = ConfigDict(extra="forbid")

    order_id: UUID
    idempotency_key: str | None = Field(
        default=None,
        max_length=128,
        description=(
            "Per-order idempotency key. When omitted, it is derived from the "
            "batch key and the order id; when neither exists the request is "
            "reported as not retry-safe."
        ),
    )


class BatchStatusIn(BaseModel):
    """Request body for a batch transition.

    Every order receives the same dimension / target / reason; the per-order
    permission and business checks still run individually.
    """

    model_config = ConfigDict(extra="forbid")

    items: list[BatchStatusItemIn] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="At most 100 orders per request.",
    )
    dimension: StatusDimension
    target_status: str = Field(..., max_length=24)
    expected_current_status: str | None = Field(default=None, max_length=24)
    reason: str | None = Field(default=None, max_length=2000)
    metadata: dict[str, str | int | float | bool | None] | None = None


class BatchStatusItemOut(BaseModel):
    """Per-order outcome."""

    model_config = ConfigDict(extra="forbid")

    order_id: UUID
    outcome: BatchItemOutcomeLiteral
    from_status: str | None = None
    to_status: str | None = None
    history_id: UUID | None = None
    replayed: bool = False
    error_code: str | None = None
    http_status: int | None = None
    detail: str | None = None
    retryable: bool = False


class BatchIdempotencyOut(BaseModel):
    """What the batch actually guarantees.

    ``per_item`` is the only real guarantee this phase offers;
    ``batch_response_cache`` is always false and is stated explicitly so a
    consumer cannot assume batch-wide replay.
    """

    model_config = ConfigDict(extra="forbid")

    per_item: bool = True
    batch_response_cache: bool = False
    retry_safe: bool
    batch_id_stable: bool
    note: str = (
        "Per-order idempotency only; batch-level response caching is not "
        "implemented in this phase. retry_safe means order-level retry safety, "
        "not batch-wide atomicity."
    )


class BatchStatusOut(BaseModel):
    """Aggregate response."""

    model_config = ConfigDict(extra="forbid")

    batch_id: str
    batch_key: str | None = None
    batch_id_stable: bool
    retry_safe: bool
    total: int
    processed: int
    succeeded: int
    failed: int
    uncertain: int
    skipped: int
    aborted: bool = False
    abort_reason: str | None = None
    items: list[BatchStatusItemOut]
    idempotency: BatchIdempotencyOut
    warnings: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Phase 1-B3-A: batch operation queries
# --------------------------------------------------------------------------- #

BatchOperationStatusLiteral = Literal["running", "completed", "aborted"]
BatchOperationItemOutcomeLiteral = Literal[
    "pending", "succeeded", "failed", "uncertain", "skipped", "not_executed"
]


class BatchOperationChildOut(BaseModel):
    """One retry that points back at this operation."""

    model_config = ConfigDict(extra="forbid")

    operation_id: UUID
    status: BatchOperationStatusLiteral
    created_at: datetime


class BatchOperationOut(BaseModel):
    """Batch operation summary."""

    model_config = ConfigDict(extra="forbid")

    operation_id: UUID
    batch_id: str
    operation_type: str
    dimension: str
    target_status: str
    expected_current_status: str | None = None
    status: BatchOperationStatusLiteral
    total: int
    processed: int
    succeeded: int
    failed: int
    uncertain: int
    skipped: int
    not_executed: int
    abort_reason: str | None = None
    actor_id: str
    actor_type: str
    source: str
    parent_operation_id: UUID | None = None
    trace_id: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
    #: Retries of this operation, newest first and capped by the service.
    children: list[BatchOperationChildOut] = Field(default_factory=list)
    retryable_count: int = 0


class BatchOperationListOut(BaseModel):
    """Paginated list of batch operations."""

    model_config = ConfigDict(extra="forbid")

    total: int
    page: int
    page_size: int
    items: list[BatchOperationOut]


class BatchOperationItemOut(BaseModel):
    """One per-order outcome inside a batch operation.

    ``detail`` is a redacted, bounded summary produced by the service; it never
    carries raw exception text, payloads or customer data.
    """

    model_config = ConfigDict(extra="forbid")

    item_id: UUID
    order_id: UUID
    outcome: BatchOperationItemOutcomeLiteral
    error_code: str | None = None
    http_status: int | None = None
    detail: str | None = None
    retryable: bool = False
    from_status: str | None = None
    to_status: str | None = None
    history_id: UUID | None = None
    replayed: bool = False
    created_at: datetime
    updated_at: datetime


class BatchOperationItemListOut(BaseModel):
    """Paginated per-order results."""

    model_config = ConfigDict(extra="forbid")

    operation_id: UUID
    total: int
    page: int
    page_size: int
    items: list[BatchOperationItemOut]


# --------------------------------------------------------------------------- #
# Phase 1-B3-B: retrying failed items
# --------------------------------------------------------------------------- #


class BatchRetryIn(BaseModel):
    """Request body for retrying the failed items of one operation.

    ``parent_operation_id`` is deliberately absent: it is taken from the path and
    written by the server, so a client cannot graft a retry onto an operation it
    does not own.

    ``new_batch_key`` is **required**. The retry is only as idempotent as the
    request identity the caller supplies: if the server invented a key, a
    response lost in transit would be retried under a fresh identity, creating a
    second child operation and executing the order twice. Requiring the key makes
    "same key, same request" the only way to retry, so a timeout, a double click
    or a reloaded page all resolve to the operation that already exists.
    """

    model_config = ConfigDict(extra="forbid")

    new_batch_key: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description=(
            "Request identity of the retry. Must differ from the parent's key "
            "and be reused verbatim when the same retry is submitted again."
        ),
    )
    item_ids: list[UUID] | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Retry only these items; must all belong to the operation.",
    )


class BatchRetryOut(BatchStatusOut):
    """The retry result: a batch response plus the chain it belongs to.

    Extending ``BatchStatusOut`` keeps the per-item shape identical to B2, so a
    caller needs no second parser; ``operation_id`` and ``parent_operation_id``
    are additive optional fields.
    """

    operation_id: UUID | None = None
    parent_operation_id: UUID
    retried_from: str
    new_batch_key: str
