"""为对话增加聊天预览字体选择字段。

Revision ID: 20260724_0008
Revises: 20260724_0007
Create Date: 2026-07-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260724_0008"
down_revision: str | None = "20260724_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """新增 dialogue.message_font_family 列与检查约束。"""
    op.add_column(
        "dialogue",
        sa.Column(
            "message_font_family",
            sa.String(length=40),
            nullable=True,
            comment=(
                "聊天消息字体键：system/pingfang/yahei/heiti/songti/kaiti；"
                "空值使用系统默认字体栈"
            ),
        ),
    )
    op.create_check_constraint(
        "ck_dialogue_message_font_family",
        "dialogue",
        "message_font_family IS NULL OR message_font_family IN "
        "('system', 'pingfang', 'yahei', 'heiti', 'songti', 'kaiti')",
    )


def downgrade() -> None:
    """移除字体字段。"""
    op.drop_constraint(
        "ck_dialogue_message_font_family", "dialogue", type_="check"
    )
    op.drop_column("dialogue", "message_font_family")
