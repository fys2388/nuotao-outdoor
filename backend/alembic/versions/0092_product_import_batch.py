"""0092: product batch import orchestration layer (ChatGPT R1 P4 / PRODUCT-BATCH-IMPORT-MVP).

Creates three tables for the multi-product batch import orchestration:

- product_import_batches: one import run (batch-level idempotency by dedupe_key,
  per-batch progress counters, market, concurrency=1).
- product_import_batch_items: per-product import record (per-item state machine,
  idempotency, retry/last_error, WC backfill, payload snapshot).
- market_price_snapshots: US/DE independent pricing snapshots (Numeric money,
  unique per (product, market)).

Orchestration layer only — reuses existing ``push_product_to_woocommerce`` as the
single-product executor. No destructive change; all tables are new.

Revision: 0092
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0092"
down_revision = "0091"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_import_batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("dedupe_key", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("market", sa.String(length=8), nullable=False, server_default="US"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("total_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("succeeded_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("concurrency", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(length=128), nullable=False, server_default="dsh"),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name="fk_import_batches_workspace"),
        sa.UniqueConstraint("workspace_id", "dedupe_key", name="uq_import_batches_ws_dedupe"),
    )
    op.create_index("ix_product_import_batches_status", "product_import_batches", ["status"])
    op.create_index(
        "ix_import_batches_ws_status",
        "product_import_batches",
        ["workspace_id", "status"],
    )

    op.create_table(
        "product_import_batch_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("dedupe_key", sa.String(length=255), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("listing_job_id", sa.Uuid(), nullable=True),
        sa.Column("wc_product_id", sa.Integer(), nullable=True),
        sa.Column("wc_action", sa.String(length=16), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("payload_snapshot", JSONB(), nullable=False, server_default="{}"),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name="fk_import_batch_items_workspace"),
        sa.ForeignKeyConstraint(["batch_id"], ["product_import_batches.id"], name="fk_import_batch_items_batch"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name="fk_import_batch_items_product"),
        sa.ForeignKeyConstraint(["listing_job_id"], ["listing_jobs.id"], name="fk_import_batch_items_listing_job"),
        sa.UniqueConstraint("batch_id", "dedupe_key", name="uq_import_batch_items_batch_dedupe"),
    )
    op.create_index("ix_product_import_batch_items_batch_id", "product_import_batch_items", ["batch_id"])
    op.create_index("ix_product_import_batch_items_product_id", "product_import_batch_items", ["product_id"])
    op.create_index("ix_product_import_batch_items_status", "product_import_batch_items", ["status"])
    op.create_index(
        "ix_import_batch_items_batch_status",
        "product_import_batch_items",
        ["batch_id", "status"],
    )

    op.create_table(
        "market_price_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("market", sa.String(length=8), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD"),
        sa.Column("list_price", sa.Numeric(12, 2), nullable=True),
        sa.Column("sale_price", sa.Numeric(12, 2), nullable=True),
        sa.Column("cost_price", sa.Numeric(12, 2), nullable=True),
        sa.Column("meta", JSONB(), nullable=False, server_default="{}"),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="manual"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name="fk_market_price_workspace"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name="fk_market_price_product"),
        sa.UniqueConstraint("product_id", "market", name="uq_market_price_product_market"),
    )
    op.create_index("ix_market_price_snapshots_product_id", "market_price_snapshots", ["product_id"])
    op.create_index("ix_market_price_snapshots_market", "market_price_snapshots", ["market"])


def downgrade() -> None:
    op.drop_index("ix_market_price_snapshots_market", table_name="market_price_snapshots")
    op.drop_index("ix_market_price_snapshots_product_id", table_name="market_price_snapshots")
    op.drop_table("market_price_snapshots")

    op.drop_index("ix_import_batch_items_batch_status", table_name="product_import_batch_items")
    op.drop_index("ix_product_import_batch_items_status", table_name="product_import_batch_items")
    op.drop_index("ix_product_import_batch_items_product_id", table_name="product_import_batch_items")
    op.drop_index("ix_product_import_batch_items_batch_id", table_name="product_import_batch_items")
    op.drop_table("product_import_batch_items")

    op.drop_index("ix_import_batches_ws_status", table_name="product_import_batches")
    op.drop_index("ix_product_import_batches_status", table_name="product_import_batches")
    op.drop_table("product_import_batches")
