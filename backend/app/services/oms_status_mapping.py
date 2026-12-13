"""OMS canonical status mapping (R2-C Phase 1-A/B remediation).

Read-only translation between source order systems and the canonical OMS view.

Design rules (R2-C B1 remediation R1-R3):
- The three dimensions are **independent**: ``order_status`` (lifecycle),
  ``payment_status`` (money) and ``fulfillment_status`` (delivery) are never
  inferred from one another.
- **Payment is never inferred from lifecycle.** A WooCommerce ``processing`` /
  ``completed`` status does NOT prove the money was captured; without a trusted
  ``orders.payment_status`` value the canonical payment state is ``unknown``
  (raw lifecycle value preserved, ``derived=True``, warning emitted).
- **``completed`` is not proof of delivery.** The mirror carries no delivery
  confirmation, so it maps to ``unknown`` rather than ``delivered``.
- **B2B fulfilment needs an independent source.** The only trusted signal is a
  tracking number; without one the state is ``unknown`` instead of being
  derived from the order status.
- B2B payment statuses keep their distinct meaning: ``overdue`` stays
  ``overdue``, ``partial`` becomes ``partially_paid``, ``written_off`` stays
  ``written_off``.
- Unknown values are never guessed: they map to ``unknown`` and the raw value is
  preserved.
"""

from __future__ import annotations

from dataclasses import dataclass, field

MAPPING_VERSION = "r2c-oms-v2"

CANONICAL_ORDER_STATUSES = (
    "created",
    "confirmed",
    "fulfilling",
    "shipped",
    "delivered",
    "cancelled",
    "refunded",
    "failed",
    "unknown",
)

CANONICAL_PAYMENT_STATUSES = (
    "unpaid",
    "partially_paid",
    "paid",
    "overdue",
    "written_off",
    "refunded",
    "failed",
    "unknown",
)

CANONICAL_FULFILLMENT_STATUSES = (
    "unfulfilled",
    "partial",
    "fulfilled",
    "unknown",
)


@dataclass(frozen=True)
class MappedStatus:
    """One canonical status value plus provenance for auditability."""

    value: str
    raw: str | None
    derived: bool = False
    warnings: list[str] = field(default_factory=list)


# --- B2C (WooCommerce) -------------------------------------------------------
# Lifecycle only. ``completed`` is deliberately absent: the mirror has no
# delivery confirmation, so it must not become ``delivered`` (R2).
_B2C_ORDER_STATUS = {
    "pending": "created",
    "on-hold": "created",
    "processing": "fulfilling",
    "cancelled": "cancelled",
    "refunded": "refunded",
    "failed": "failed",
    "trash": "cancelled",
}

# Statuses that exist in WooCommerce but carry no trustworthy canonical meaning
# on our side; they are reported as unknown with an explicit warning.
_B2C_ORDER_STATUS_NO_EVIDENCE = {"completed"}

# A trusted payment field only (R1). Lifecycle values are intentionally NOT in
# this table: ``processing``/``completed`` do not prove a captured payment.
_B2C_PAYMENT_STATUS = {
    "paid": "paid",
    "refunded": "refunded",
    "failed": "failed",
    "pending": "unpaid",
    "on-hold": "unpaid",
    "cancelled": "unpaid",
}

_B2C_FULFILLMENT_STATUS = {
    "unfulfilled": "unfulfilled",
    "processing": "partial",
    "completed": "fulfilled",
    "shipped": "fulfilled",
    "delivered": "fulfilled",
    "cancelled": "unfulfilled",
    "refunded": "unfulfilled",
}

# --- B2B ---------------------------------------------------------------------
# ``confirmed`` means the buyer and seller agreed the deal; it is NOT payment.
_B2B_ORDER_STATUS = {
    "pending": "created",
    "confirmed": "confirmed",
    "processing": "fulfilling",
    "shipped": "shipped",
    "delivered": "delivered",
    "cancelled": "cancelled",
    "refunded": "refunded",
}

_B2B_PAYMENT_STATUS = {
    "unpaid": "unpaid",
    "partial": "partially_paid",
    "paid": "paid",
    "overdue": "overdue",
    "written_off": "written_off",
    "refunded": "refunded",
    "failed": "failed",
}


def _lookup(table: dict[str, str], raw: str | None, dimension: str) -> MappedStatus:
    if raw is None:
        return MappedStatus("unknown", None, True, [f"{dimension}:missing_source_value"])
    key = raw.strip().lower()
    value = table.get(key)
    if value is None:
        return MappedStatus("unknown", raw, False, [f"{dimension}:unmapped_value:{raw}"])
    return MappedStatus(value, raw)


def map_b2c_order_status(raw: str | None) -> MappedStatus:
    if raw is not None and raw.strip().lower() in _B2C_ORDER_STATUS_NO_EVIDENCE:
        return MappedStatus(
            "unknown",
            raw,
            False,
            ["order_status:completed_without_delivery_evidence"],
        )
    return _lookup(_B2C_ORDER_STATUS, raw, "order_status")


def map_b2c_payment_status(*, raw_payment: str | None, raw_order: str | None) -> MappedStatus:
    """Only a trusted payment field may produce a canonical payment state.

    ``raw_order`` is accepted so callers can keep the lifecycle value separate;
    it is **never** copied into the payment raw value and never used to derive
    ``paid`` (R1). When no trusted payment field exists the result is
    ``unknown`` with ``raw=None``.
    """
    if raw_payment is not None and raw_payment.strip():
        return _lookup(_B2C_PAYMENT_STATUS, raw_payment, "payment_status")
    return MappedStatus(
        "unknown",
        None,
        True,
        ["payment_status:no_trusted_source_value"],
    )


def map_b2c_fulfillment_status(raw: str | None) -> MappedStatus:
    if raw:
        return _lookup(_B2C_FULFILLMENT_STATUS, raw, "fulfillment_status")
    return MappedStatus("unknown", None, True, ["fulfillment_status:missing_source_value"])


def map_b2b_order_status(raw: str | None) -> MappedStatus:
    return _lookup(_B2B_ORDER_STATUS, raw, "order_status")


def map_b2b_payment_status(raw: str | None) -> MappedStatus:
    return _lookup(_B2B_PAYMENT_STATUS, raw, "payment_status")


def map_b2b_fulfillment_status(*, tracking_number: str | None = None) -> MappedStatus:
    """B2B has no fulfilment column and no trusted carrier-event source.

    A tracking number is an independent order field, **not** proof of a
    fulfilment state: it is exposed separately on the order and never promotes
    the fulfilment dimension (R3). Without a trusted source the value stays
    ``unknown`` with ``raw=None``.
    """
    return MappedStatus(
        "unknown",
        None,
        True,
        ["fulfillment_status:no_trusted_source_value"],
    )


# --- canonical -> source values (for filtering) ------------------------------


def b2c_payment_source_values(canonical: str) -> set[str]:
    """Source ``orders.payment_status`` values that map to ``canonical``."""
    return {raw for raw, mapped in _B2C_PAYMENT_STATUS.items() if mapped == canonical}


def b2b_payment_source_values(canonical: str) -> set[str]:
    """Source ``b2b_orders.payment_status`` values that map to ``canonical``."""
    return {raw for raw, mapped in _B2B_PAYMENT_STATUS.items() if mapped == canonical}
