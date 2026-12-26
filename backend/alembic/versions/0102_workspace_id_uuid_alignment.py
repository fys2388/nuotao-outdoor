"""0102: agent_suggestions / growth_memories 的 workspace_id 从 varchar 改为 uuid.

Why this migration exists
-------------------------
``0026`` 用 ``sa.String(32)`` 创建了这两张表的 ``workspace_id``，而模型
``WorkspaceMixin``（``app/models/base.py``）定义的是 ``Mapped[Uuid]``。
SQLAlchemy 按**模型**生成绑定参数，于是 Postgres 收到：

    SELECT ... WHERE agent_suggestions.workspace_id = $1::UUID

而列是 ``character varying``，直接报：

    operator does not exist: character varying = uuid

后果不是「偶发失败」，而是 ``create_suggestion`` **每一次**都失败：

* ``agent_suggestions`` 长期为 0（生产实测：``ai_agent_runs`` 85 条、
  ``agent_suggestions`` 0 条）
* AI 每天分析、产出 ``action_items``，但建议永远进不了审批队列
* 运营在审批队列里什么都看不到 —— 「AI 智能化运营」的闭环断在这里

排障过程中这个错误还被 ``asyncpg`` 掩盖成
``current transaction is aborted``：第一次类型错误把事务打成 aborted，
后续 SQL 全部连带失败，看起来像事务问题。真正用干净 session 复现后
才暴露出 ``ProgrammingError``。

Why an in-place type change is safe
-----------------------------------
``agent_suggestions`` 与 ``growth_memories`` 在生产实测均为 **0 行**，
``USING workspace_id::uuid`` 没有需要转换的数据。若将来表里有非 UUID
文本，``::uuid`` 会显式报错而不是静默丢数据 —— 这是期望行为。

``IF EXISTS`` 保护：某些环境（例如只跑过部分迁移的 staging 库）
可能缺表，缺失时静默跳过，不让整个 deploy 卡死。
"""

from __future__ import annotations

from alembic import op

revision = "0102"
down_revision = "0101"
branch_labels = None
depends_on = None

_TABLES = ("agent_suggestions", "growth_memories")


def upgrade() -> None:
    for table in _TABLES:
        op.execute(
            f"ALTER TABLE IF EXISTS {table} "
            "ALTER COLUMN workspace_id TYPE uuid USING workspace_id::uuid"
        )


def downgrade() -> None:
    for table in _TABLES:
        op.execute(
            f"ALTER TABLE IF EXISTS {table} "
            "ALTER COLUMN workspace_id TYPE varchar(32) USING workspace_id::text"
        )
