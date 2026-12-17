"""0099: OMS Lifecycle Phase 1-B3 — batch operation records.

Purely additive: two new tables, no existing column, index, key or row is
touched.

- ``batch_operations``      one row per batch request. Stores the deterministic
                            ``batch_id`` (the audit identity) and a
                            ``request_fingerprint`` of the normalised request,
                            which is what catches the same batch id being reused
                            with different content. The raw client ``batch_key``
                            is deliberately **not** stored: it is an idempotency
                            token, not a queryable attribute.
- ``batch_operation_items`` one row per order in the batch. ``pending`` exists
                            so the row can be created inside the same
                            transaction as the order change; it must not survive
                            as a final state.

The batch is not atomic: each item still owns its transaction. The counters on
the parent are constrained so that
``processed = succeeded + failed + uncertain + skipped + not_executed`` and
``processed <= total``.

There is no backfill: B2 never persisted batch history, so there is nothing to
reconstruct.

Revision: 0099
Revises: 0098
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0099"
down_revision = "0098"
branch_labels = None
depends_on = None

_ITEM_OUTCOMES = ("pending", "succeeded", "failed", "uncertain", "skipped", "not_executed")
_STATUSES = ("running", "completed", "aborted")
_OPERATION_TYPES = ("order_status_transition",)
_ACTOR_TYPES = ("user", "system", "integration")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


def upgrade() -> None:
    op.create_table(
        "batch_operations",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.String(length=64), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("operation_type", sa.String(length=32), nullable=False),
        sa.Column("dimension", sa.String(length=16), nullable=False),
        sa.Column("target_status", sa.String(length=24), nullable=False),
        sa.Column("expected_current_status", sa.String(length=24), nullable=True),
        sa.Column("actor_id", sa.String(length=64), nullable=False),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("succeeded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("uncertain", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("not_executed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("abort_reason", sa.String(length=48), nullable=True),
        sa.Column("parent_operation_id", sa.Uuid(), nullable=True),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["parent_operation_id"],
            ["batch_operations.id"],
            name="fk_batch_operations_parent",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            _in_list("status", _STATUSES), name="ck_batch_operations_status"
        ),
        sa.CheckConstraint(
            _in_list("operation_type", _OPERATION_TYPES),
            name="ck_batch_operations_operation_type",
        ),
        sa.CheckConstraint(
            _in_list("actor_type", _ACTOR_TYPES),
            name="ck_batch_operations_actor_type",
        ),
        sa.CheckConstraint(
            "(status <> 'aborted') OR (abort_reason IS NOT NULL)",
            name="ck_batch_operations_aborted_has_reason",
        ),
        sa.CheckConstraint(
            "succeeded >= 0 AND failed >= 0 AND uncertain >= 0 "
            "AND skipped >= 0 AND not_executed >= 0 AND processed >= 0 "
            "AND total >= 0",
            name="ck_batch_operations_counts_non_negative",
        ),
        sa.CheckConstraint(
            "processed <= total", name="ck_batch_operations_processed_within_total"
        ),
        sa.CheckConstraint(
            "processed = succeeded + failed + uncertain + skipped + not_executed",
            name="ck_batch_operations_processed_splits",
        ),
    )

    op.create_index(
        "uq_batch_operations_workspace_batch_id",
        "batch_operations",
        ["workspace_id", "batch_id"],
        unique=True,
    )
    op.create_index(
        "ix_batch_operations_workspace_created",
        "batch_operations",
        ["workspace_id", "created_at"],
    )
    op.create_index(
        "ix_batch_operations_workspace_status",
        "batch_operations",
        ["workspace_id", "status"],
    )
    op.create_index(
        "ix_batch_operations_workspace_parent",
        "batch_operations",
        ["workspace_id", "parent_operation_id"],
    )

    op.create_table(
        "batch_operation_items",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("error_code", sa.String(length=48), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("retryable", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=True),
        sa.Column("history_id", sa.Uuid(), nullable=True),
        sa.Column("replayed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["operation_id"],
            ["batch_operations.id"],
            name="fk_batch_operation_items_operation",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            _in_list("outcome", _ITEM_OUTCOMES),
            name="ck_batch_operation_items_outcome",
        ),
    )

    op.create_index(
        "uq_batch_operation_items_operation_order",
        "batch_operation_items",
        ["workspace_id", "operation_id", "order_id"],
        unique=True,
    )
    op.create_index(
        "ix_batch_operation_items_operation_outcome",
        "batch_operation_items",
        ["workspace_id", "operation_id", "outcome"],
    )
    op.create_index(
        "ix_batch_operation_items_workspace_order",
        "batch_operation_items",
        ["workspace_id", "order_id"],
    )
    op.create_index(
        "ix_batch_operation_items_history",
        "batch_operation_items",
        ["history_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_batch_operation_items_history", table_name="batch_operation_items")
    op.drop_index(
        "ix_batch_operation_items_workspace_order", table_name="batch_operation_items"
    )
    op.drop_index(
        "ix_batch_operation_items_operation_outcome",
        table_name="batch_operation_items",
    )
    op.drop_index(
        "uq_batch_operation_items_operation_order",
        table_name="batch_operation_items",
    )
    op.drop_table("batch_operation_items")

    op.drop_index(
        "ix_batch_operations_workspace_parent", table_name="batch_operations"
    )
    op.drop_index(
        "ix_batch_operations_workspace_status", table_name="batch_operations"
    )
    op.drop_index(
        "ix_batch_operations_workspace_created", table_name="batch_operations"
    )
    op.drop_index(
        "uq_batch_operations_workspace_batch_id", table_name="batch_operations"
    )
    op.drop_table("batch_operations")
