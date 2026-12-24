"""0091a: bootstrap ``product_mappings`` into the Alembic chain (R2 migration recovery).

Background
----------
``product_mappings`` is referenced by 0095 (``ADD CONSTRAINT uq_pm_workspace_id
UNIQUE (workspace_id, id)`` and a composite FK from ``order_items``) but **no
Alembic revision ever created it**. Historically the table was created out of
band by ``backend/create_tables.py``, so:

- SQLite unit tests pass, because ``Base.metadata.create_all()`` builds the
  table from the ORM model;
- a clean PostgreSQL upgrade fails at 0095 with
  ``relation "product_mappings" does not exist``.

This migration closes that gap forward-only: it creates the table from the 0091
baseline when absent, and otherwise verifies the existing table is compatible.
It is deliberately NOT a copy of the historical 0092-0094 chain (which lives on
separate integration branches and carries unrelated identity/inventory/price
changes); the R2 directive explicitly forbids reusing conflicting revision IDs.

Behaviour
---------
* Table missing  -> create the 0091 baseline (id, workspace_id,
  nuotao_product_id FK products, woocommerce_id, woocommerce_slug, sync_status,
  last_synced_at, created_at, updated_at + the two workspace-scoped unique
  constraints).
* Table present  -> verify every baseline column exists; extra columns are
  tolerated (the table may already carry extensions from other branches). If a
  required column is missing the migration **fails closed** without modifying
  data - an incompatible schema must be resolved by an operator, never silently
  patched here.
* ``downgrade()`` -> no-op. This table is not owned by Alembic history, and
  dropping it would destroy live mapping data. Forward recovery is the only
  supported rollback direction.

Revision: 0091a
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0091a"
down_revision = "0091"
branch_labels = None
depends_on = None

# Columns required for the table to be considered "0091 baseline compatible".
# Types are intentionally NOT compared (legacy tables may use equivalent types
# on different dialects); presence is what 0095 actually needs.
_BASELINE_COLUMNS = (
    "id",
    "workspace_id",
    "nuotao_product_id",
    "woocommerce_id",
    "woocommerce_slug",
    "sync_status",
    "last_synced_at",
    "created_at",
    "updated_at",
)


def _create_baseline() -> None:
    """Create product_mappings exactly as the 0091 baseline describes it."""
    op.create_table(
        "product_mappings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column(
            "nuotao_product_id",
            sa.Uuid(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("woocommerce_id", sa.Integer(), nullable=False),
        sa.Column("woocommerce_slug", sa.String(255), nullable=True),
        sa.Column("sync_status", sa.String(32), nullable=True, server_default=sa.text("'synced'")),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "workspace_id",
            "nuotao_product_id",
            name="uq_product_mappings_workspace_nuotao",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "woocommerce_id",
            name="uq_product_mappings_workspace_woo",
        ),
    )


def upgrade() -> None:
    # offline 模式（``alembic upgrade --sql``，staging dry-run 用的就是它）下
    # ``op.get_bind()`` 返回 ``MockConnection``，``sa.inspect()`` 会抛
    # ``NoInspectionAvailable``。offline 只生成 SQL 不执行，无法探测实际 schema，
    # 因此直接返回：真实 schema 由 online upgrade 负责创建/校验。
    # ★ 不输出任何 DDL，避免在表已存在的环境里生成重复 CREATE TABLE。
    if op.get_context().as_sql:
        return
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("product_mappings"):
        _create_baseline()
        return
    # Table already present (the common case for existing environments): keep
    # its data untouched and only verify compatibility.
    existing = {col["name"] for col in inspector.get_columns("product_mappings")}
    missing = [name for name in _BASELINE_COLUMNS if name not in existing]
    if missing:
        raise RuntimeError(
            "product_mappings already exists but is missing required column(s) "
            f"{missing}; refusing to modify an incompatible table. Resolve the "
            "schema divergence manually, then re-run the upgrade."
        )


def downgrade() -> None:
    """Intentionally a no-op (see module docstring).

    Dropping ``product_mappings`` would destroy live product-to-WooCommerce
    mappings that predate Alembic management. Rollback for this migration is
    forward-only: restore from a database backup if a real reversal is needed.
    """
    return None
