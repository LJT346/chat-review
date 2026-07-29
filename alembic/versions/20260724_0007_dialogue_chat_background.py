"""为对话增加个微聊天背景图字段。

Revision ID: 20260724_0007
Revises: 20260724_0006
Create Date: 2026-07-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260724_0007"
down_revision: str | None = "20260724_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """新增 dialogue.chat_background 列。"""
    op.add_column(
        "dialogue",
        sa.Column(
            "chat_background",
            sa.String(length=300),
            nullable=True,
            comment="个微聊天区背景图素材相对路径；空则使用默认纯色背景",
        ),
    )


def downgrade() -> None:
    """移除 dialogue.chat_background 列。"""
    op.drop_column("dialogue", "chat_background")
