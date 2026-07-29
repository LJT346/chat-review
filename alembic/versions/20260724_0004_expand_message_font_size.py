"""扩大对话消息正文字号范围。

Revision ID: 20260724_0004
Revises: 20260724_0003
Create Date: 2026-07-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "20260724_0004"
down_revision: str | None = "20260724_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """将消息正文字号的最大值从 24px 扩展到 36px。"""
    op.drop_constraint(
        "ck_dialogue_message_font_size", "dialogue", type_="check"
    )
    op.create_check_constraint(
        "ck_dialogue_message_font_size",
        "dialogue",
        "message_font_size IS NULL OR message_font_size BETWEEN 12 AND 36",
    )
    op.alter_column(
        "dialogue",
        "message_font_size",
        comment=(
            "聊天消息正文字号（px），范围 12-36；"
            "空值使用界面默认字号：个微 17、企微 16"
        ),
    )


def downgrade() -> None:
    """将消息正文字号范围恢复为 12-24px。"""
    op.execute(
        "UPDATE dialogue SET message_font_size = 24 "
        "WHERE message_font_size > 24"
    )
    op.drop_constraint(
        "ck_dialogue_message_font_size", "dialogue", type_="check"
    )
    op.create_check_constraint(
        "ck_dialogue_message_font_size",
        "dialogue",
        "message_font_size IS NULL OR message_font_size BETWEEN 12 AND 24",
    )
    op.alter_column(
        "dialogue",
        "message_font_size",
        comment=(
            "聊天消息正文字号（px），范围 12-24；"
            "空值使用界面默认字号：个微 17、企微 16"
        ),
    )
