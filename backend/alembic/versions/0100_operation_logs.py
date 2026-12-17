"""0100: add the missing ``operation_logs`` table.

Why this migration exists
-------------------------
``OperationLog`` (``app/models/operation_log.py``) is registered on
``Base.metadata`` through ``app.services.order_status_service``, so anything that
creates tables from models gets it. Nothing creates it from migrations: none of
the 95 revisions before this one mentions the table. A database initialised only
by ``alembic upgrade head`` therefore has no ``operation_logs``, while
``order_status_service`` writes an ``OperationLog`` on every status transition —
so the transition fails on exactly those databases.

That was measured, not assumed: a fresh empty PostgreSQL database upgraded to
0099 had ``to_regclass('public.operation_logs')`` return ``NULL`` while the four
OMS tables that do have migrations were created (see
``docs/oms/phase1-ops/TD002-FRESH-PG-MIGRATION-VERIFY.md``).

What this migration does
------------------------
Creates the table and its five indexes, matching the model definition column for
column. No existing table, column, index, constraint or row is touched, and no
data is backfilled — there is nothing to backfill, because a database without
the table never recorded any operations.

Databases that already have the table
-------------------------------------
Some databases (test fixtures, and any environment initialised with
``Base.metadata.create_all()``) already have ``operation_logs``. The upgrade
checks for it first and does nothing in that case, so an existing database
upgrades cleanly rather than failing on "relation already exists". Such a table
was built from the same model this migration mirrors, so skipping is correct
rather than merely convenient; ``tests/test_oms_migration_parity.py`` asserts
the two definitions agree.

Revision: 0100
Revises: 0099
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0100"
down_revision = "0099"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("operation_logs"):
        # Already created from the model (create_all). Nothing to add, and
        # failing here would block upgrades of otherwise-valid databases.
        return

    op.create_table(
        "operation_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("operation_type", sa.String(length=50), nullable=False),
        sa.Column("module", sa.String(length=100), nullable=False),
        sa.Column("target_id", sa.String(length=100), nullable=True),
        sa.Column("operator", sa.String(length=100), nullable=False),
        sa.Column("operator_ip", sa.String(length=50), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("before_data", sa.JSON(), nullable=True),
        sa.Column("after_data", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    # One index per ``index=True`` on the model.
    op.create_index("ix_operation_logs_operation_type", "operation_logs", ["operation_type"])
    op.create_index("ix_operation_logs_module", "operation_logs", ["module"])
    op.create_index("ix_operation_logs_target_id", "operation_logs", ["target_id"])
    op.create_index("ix_operation_logs_status", "operation_logs", ["status"])
    op.create_index("ix_operation_logs_created_at", "operation_logs", ["created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("operation_logs"):
        return

    for index in (
        "ix_operation_logs_created_at",
        "ix_operation_logs_status",
        "ix_operation_logs_target_id",
        "ix_operation_logs_module",
        "ix_operation_logs_operation_type",
    ):
        op.drop_index(index, table_name="operation_logs")

    op.drop_table("operation_logs")
