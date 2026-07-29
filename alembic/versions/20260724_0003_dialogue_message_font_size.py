"""新增对话消息正文字号设置。

Revision ID: 20260724_0003
Revises: 20260724_0002
Create Date: 2026-07-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260724_0003"
down_revision: str | None = "20260724_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """为对话表增加可空的消息正文字号及合法范围约束。"""
    op.add_column(
        "dialogue",
        sa.Column(
            "message_font_size",
            sa.Integer(),
            nullable=True,
            comment=(
                "聊天消息正文字号（px），范围 12-24；"
                "空值使用界面默认字号：个微 17、企微 16"
            ),
        ),
    )
    op.create_check_constraint(
        "ck_dialogue_message_font_size",
        "dialogue",
        "message_font_size IS NULL OR message_font_size BETWEEN 12 AND 24",
    )


def downgrade() -> None:
    """移除对话消息正文字号设置。"""
    op.drop_constraint(
        "ck_dialogue_message_font_size", "dialogue", type_="check"
    )
    op.drop_column("dialogue", "message_font_size")
