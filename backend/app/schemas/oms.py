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
