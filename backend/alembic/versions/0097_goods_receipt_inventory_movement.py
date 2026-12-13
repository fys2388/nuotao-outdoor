"""0097: R2-B Goods Receipt + Inventory Movement.

Additive only: three new tables, no existing table/column/key/index is touched.

- ``goods_receipts``        confirmed physical receipts against a purchase order
                            (workspace-scoped idempotency + receipt number)
- ``goods_receipt_items``   per-line received quantity; the fact source for the
                            purchase order's cumulative received quantity
- ``inventory_movements``   append-only stock ledger; ``receipt`` increases
                            stock, ``reverse_receipt`` compensates errors

Supplies the data model the R2-B goods-receipt service writes inside a single
PostgreSQL transaction together with the purchase-order status change, the
EventLog row and the transactional-outbox row.

Revision: 0097
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0097"
down_revision = "0096"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "goods_receipts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column(
            "purchase_order_id",
            sa.Uuid(),
            sa.ForeignKey("purchase_orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("receipt_number", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "status", sa.String(length=16), nullable=False, server_default=sa.text("'confirmed'")
        ),
        sa.Column("received_by", sa.String(length=64), nullable=True),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("workspace_id", "idempotency_key", name="uq_goods_receipts_ws_idem"),
        sa.UniqueConstraint("workspace_id", "receipt_number", name="uq_goods_receipts_ws_number"),
    )
    op.create_index("ix_goods_receipts_purchase_order_id", "goods_receipts", ["purchase_order_id"])
    op.create_index("ix_goods_receipts_workspace_id", "goods_receipts", ["workspace_id"])
    op.create_index("ix_goods_receipts_ws_po", "goods_receipts", ["workspace_id", "purchase_order_id"])

    op.create_table(
        "goods_receipt_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column(
            "goods_receipt_id",
            sa.Uuid(),
            sa.ForeignKey("goods_receipts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "purchase_order_item_id",
            sa.Uuid(),
            sa.ForeignKey("purchase_order_items.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("products.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("quantity_received", sa.Integer(), nullable=False),
        sa.Column(
            "location", sa.String(length=32), nullable=False, server_default=sa.text("'cn'")
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_goods_receipt_items_goods_receipt_id", "goods_receipt_items", ["goods_receipt_id"])
    op.create_index(
        "ix_goods_receipt_items_purchase_order_item_id",
        "goods_receipt_items",
        ["purchase_order_item_id"],
    )
    op.create_index("ix_goods_receipt_items_ws_sku", "goods_receipt_items", ["workspace_id", "sku"])
    op.create_index("ix_goods_receipt_items_workspace_id", "goods_receipt_items", ["workspace_id"])

    op.create_table(
        "inventory_movements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("products.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("variation_id", sa.Uuid(), nullable=True),
        sa.Column(
            "location", sa.String(length=32), nullable=False, server_default=sa.text("'cn'")
        ),
        sa.Column("movement_type", sa.String(length=24), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False),
        sa.Column(
            "reference_type",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'goods_receipt'"),
        ),
        sa.Column("reference_id", sa.Uuid(), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_inventory_movements_product_id", "inventory_movements", ["product_id"])
    op.create_index("ix_inventory_movements_reference_id", "inventory_movements", ["reference_id"])
    op.create_index("ix_inventory_movements_workspace_id", "inventory_movements", ["workspace_id"])
    op.create_index(
        "ix_inventory_movements_ws_product",
        "inventory_movements",
        ["workspace_id", "product_id", "location"],
    )
    op.create_index(
        "ix_inventory_movements_ref",
        "inventory_movements",
        ["reference_type", "reference_id"],
    )


def downgrade() -> None:
    """Drop the three tables, but never while they hold business history.

    A goods receipt and its inventory movements are the audit trail of physical
    stock. Dropping them silently would destroy that history, so the downgrade
    **fails closed** as soon as any row exists.

    Concurrency: a plain ``SELECT count(*)`` takes only ACCESS SHARE, which is
    compatible with the ROW EXCLUSIVE lock of an in-flight receipt insert. That
    would leave a window where the check sees an empty table, a concurrent
    receipt commits, and the following DROP deletes it. To close the window the
    downgrade first takes ``ACCESS EXCLUSIVE`` on all three tables: in-flight
    writers finish before the lock is granted and later writers wait, so the
    row count is read from committed state with no writer able to slip in
    between the check and the DROP.
    """
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Conflict with every writer; SQLite has a single writer and no
        # equivalent lock statement, so it is skipped there.
        bind.execute(
            sa.text(
                "LOCK TABLE goods_receipts, goods_receipt_items, inventory_movements "
                "IN ACCESS EXCLUSIVE MODE"
            )
        )

    for table in ("goods_receipts", "goods_receipt_items", "inventory_movements"):
        count = bind.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()
        if int(count) > 0:
            raise RuntimeError(
                f"refusing to downgrade 0097: table {table!r} contains {count} row(s). "
                "Goods-receipt and inventory history must not be deleted by a migration; "
                "resolve this through an authorized data procedure first."
            )

    op.drop_index("ix_inventory_movements_ref", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_ws_product", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_workspace_id", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_reference_id", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_product_id", table_name="inventory_movements")
    op.drop_table("inventory_movements")

    op.drop_index("ix_goods_receipt_items_workspace_id", table_name="goods_receipt_items")
    op.drop_index("ix_goods_receipt_items_ws_sku", table_name="goods_receipt_items")
    op.drop_index(
        "ix_goods_receipt_items_purchase_order_item_id", table_name="goods_receipt_items"
    )
    op.drop_index("ix_goods_receipt_items_goods_receipt_id", table_name="goods_receipt_items")
    op.drop_table("goods_receipt_items")

    op.drop_index("ix_goods_receipts_ws_po", table_name="goods_receipts")
    op.drop_index("ix_goods_receipts_workspace_id", table_name="goods_receipts")
    op.drop_index("ix_goods_receipts_purchase_order_id", table_name="goods_receipts")
    op.drop_table("goods_receipts")
