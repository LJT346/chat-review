"""扩展对话预览字体白名单，增加小米兰亭 Pro。

Revision ID: 20260724_0009
Revises: 20260724_0008
Create Date: 2026-07-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "20260724_0009"
down_revision: str | None = "20260724_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """允许 message_font_family = milanting。"""
    op.drop_constraint(
        "ck_dialogue_message_font_family", "dialogue", type_="check"
    )
    op.create_check_constraint(
        "ck_dialogue_message_font_family",
        "dialogue",
        "message_font_family IS NULL OR message_font_family IN "
        "('system', 'pingfang', 'yahei', 'heiti', 'songti', 'kaiti', 'milanting')",
    )


def downgrade() -> None:
    """移除 milanting，并把已选该字体的对话回退为空（系统默认）。"""
    op.execute(
        "UPDATE dialogue SET message_font_family = NULL "
        "WHERE message_font_family = 'milanting'"
    )
    op.drop_constraint(
        "ck_dialogue_message_font_family", "dialogue", type_="check"
    )
    op.create_check_constraint(
        "ck_dialogue_message_font_family",
        "dialogue",
        "message_font_family IS NULL OR message_font_family IN "
        "('system', 'pingfang', 'yahei', 'heiti', 'songti', 'kaiti')",
    )
