"""0098: OMS Lifecycle Phase 1-A — order status audit.

Additive except for one new composite unique constraint on ``orders`` that is
required to anchor the audit table's tenant-consistent foreign key.

- ``orders``                 gains ``UNIQUE (workspace_id, id)`` so that
                             ``order_status_history`` can reference the pair
                             ``(workspace_id, order_id)``. The primary key is
                             still ``id``; this constraint is redundant on its
                             own but is the only way PostgreSQL can guarantee
                             that an audit row never points at an order in a
                             different workspace.
- ``order_status_history``   append-only audit of the three independent status
                             dimensions (order / payment / fulfillment).
                             Two triggers reject mutation: a row-level guard for
                             UPDATE/DELETE and a statement-level guard for
                             TRUNCATE (row triggers never fire for TRUNCATE, so
                             one trigger alone would leave a bypass).

No existing column, index, key or row is modified.

Revision: 0098
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0098"
down_revision = "0097"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1) Composite unique key on orders, required by the audit table's
    #    tenant-consistent foreign key.
    op.create_unique_constraint(
        "uq_orders_workspace_id_id",
        "orders",
        ["workspace_id", "id"],
    )

    # 2) Append-only audit table.
    op.create_table(
        "order_status_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("dimension", sa.String(length=16), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=False),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "metadata",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "dimension IN ('order', 'payment', 'fulfillment')",
            name="ck_osh_dimension",
        ),
        sa.CheckConstraint(
            "actor_type IN ('user', 'system', 'agent', 'integration')",
            name="ck_osh_actor_type",
        ),
        sa.CheckConstraint(
            "source IN ('admin', 'api', 'webhook', 'batch', 'system', 'manual_override')",
            name="ck_osh_source",
        ),
        # Tenant-consistent reference: the audit row's workspace and order must
        # belong to the same workspace. ON DELETE RESTRICT keeps audit rows from
        # outliving their order silently.
        sa.ForeignKeyConstraint(
            ["workspace_id", "order_id"],
            ["orders.workspace_id", "orders.id"],
            name="fk_osh_order_workspace",
            ondelete="RESTRICT",
        ),
    )

    # 3) Indexes. The workspace prefix matters for every tenant-scoped query.
    op.create_index(
        "ix_osh_workspace_order_created",
        "order_status_history",
        ["workspace_id", "order_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )
    op.create_index(
        "ix_osh_request_id",
        "order_status_history",
        ["request_id"],
        postgresql_where=sa.text("request_id IS NOT NULL"),
    )
    # Idempotency: one audit row per (workspace, order, dimension, key).
    op.create_index(
        "uq_osh_idempotency",
        "order_status_history",
        ["workspace_id", "order_id", "dimension", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    # 4) Enforce append-only at the database level. A trigger works regardless
    #    of which role the application connects as, unlike REVOKE.
    #
    #    Two triggers are required: row-level UPDATE/DELETE, and a
    #    statement-level TRUNCATE guard. PostgreSQL does not fire row triggers
    #    for TRUNCATE, so a row trigger alone leaves a bypass that would let
    #    someone wipe the audit trail in one statement.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION osh_reject_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION
                'order_status_history is append-only: % is not allowed', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_osh_no_update_delete
        BEFORE UPDATE OR DELETE ON order_status_history
        FOR EACH ROW EXECUTE FUNCTION osh_reject_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_osh_no_truncate
        BEFORE TRUNCATE ON order_status_history
        FOR EACH STATEMENT EXECUTE FUNCTION osh_reject_mutation();
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT count(*) FROM order_status_history")
    ).scalar_one()
    if rows:
        # Audit data must never be destroyed by a routine downgrade. A forward
        # fix migration is the supported remedy.
        raise RuntimeError(
            "Refusing to drop order_status_history: "
            f"{rows} audit row(s) exist. Audit data is append-only and must "
            "not be removed by downgrade; write a forward-fix migration instead."
        )

    op.execute("DROP TRIGGER IF EXISTS trg_osh_no_truncate ON order_status_history")
    op.execute("DROP TRIGGER IF EXISTS trg_osh_no_update_delete ON order_status_history")
    op.execute("DROP FUNCTION IF EXISTS osh_reject_mutation()")

    op.drop_index("uq_osh_idempotency", table_name="order_status_history")
    op.drop_index("ix_osh_request_id", table_name="order_status_history")
    op.drop_index("ix_osh_workspace_order_created", table_name="order_status_history")
    op.drop_table("order_status_history")

    op.drop_constraint(
        "uq_orders_workspace_id_id",
        "orders",
        type_="unique",
    )
