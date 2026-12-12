"""0096: R2-A Transactional Outbox tables.

Creates the two tables backing the transactional-outbox event pipeline:

- ``outbox_events``: business events enqueued in the business transaction and
  published later by the dispatcher (at-least-once, Redis Streams).
- ``outbox_consumer_inbox``: per-(consumer, event_id) idempotency registry so a
  redelivered event never applies its side effect twice.

Both tables are new and additive: no existing table, column, key or index is
modified, so existing business data is untouched. The ``outbox_events`` unique
key is on ``event_id`` (producer-generated uuid4); the dispatch index is a
partial index on PostgreSQL (pending/publishing only) and a plain index on other
dialects so the migration is portable to the SQLite test database.

Revision: 0096
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0096"
down_revision = "0095"
branch_labels = None
depends_on = None


def _dialect_name() -> str:
    return op.get_bind().dialect.name


def upgrade() -> None:
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column("aggregate_type", sa.String(length=64), nullable=False),
        sa.Column("aggregate_id", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("event_id", name="uq_outbox_events_event_id"),
    )
    op.create_index("ix_outbox_events_event_type", "outbox_events", ["event_type"])
    op.create_index("ix_outbox_events_status", "outbox_events", ["status"])
    op.create_index("ix_outbox_events_workspace_id", "outbox_events", ["workspace_id"])
    op.create_index("ix_outbox_events_aggregate", "outbox_events", ["aggregate_type", "aggregate_id"])
    op.create_index("ix_outbox_events_correlation", "outbox_events", ["correlation_id"])
    op.create_index(
        "ix_outbox_events_workspace_created",
        "outbox_events",
        ["workspace_id", sa.text("created_at DESC")],
    )
    if _dialect_name() == "postgresql":
        op.create_index(
            "ix_outbox_events_dispatch",
            "outbox_events",
            ["status", "available_at", "id"],
            postgresql_where=sa.text("status IN ('pending', 'publishing')"),
        )
    else:
        op.create_index("ix_outbox_events_dispatch", "outbox_events", ["status", "available_at", "id"])

    op.create_table(
        "outbox_consumer_inbox",
        sa.Column("consumer_name", sa.String(length=64), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'processed'")),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("consumer_name", "event_id", name="pk_outbox_consumer_inbox"),
    )
    op.create_index("ix_outbox_consumer_inbox_event", "outbox_consumer_inbox", ["event_id"])


def downgrade() -> None:
    op.drop_index("ix_outbox_consumer_inbox_event", table_name="outbox_consumer_inbox")
    op.drop_table("outbox_consumer_inbox")
    op.drop_index("ix_outbox_events_dispatch", table_name="outbox_events")
    op.drop_index("ix_outbox_events_workspace_created", table_name="outbox_events")
    op.drop_index("ix_outbox_events_correlation", table_name="outbox_events")
    op.drop_index("ix_outbox_events_aggregate", table_name="outbox_events")
    op.drop_index("ix_outbox_events_workspace_id", table_name="outbox_events")
    op.drop_index("ix_outbox_events_status", table_name="outbox_events")
    op.drop_index("ix_outbox_events_event_type", table_name="outbox_events")
    op.drop_table("outbox_events")
