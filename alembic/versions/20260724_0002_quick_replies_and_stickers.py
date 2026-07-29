"""新增快捷回复库和图片表情包素材类型。

Revision ID: 20260724_0002
Revises: 20260724_0001
Create Date: 2026-07-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260724_0002"
down_revision: str | None = "20260724_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """创建快捷回复表，并允许 sticker 素材类型。"""
    op.create_table(
        "quick_reply",
        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False,
            comment="主键，自增 ID",
        ),
        sa.Column(
            "content",
            sa.Text(),
            nullable=False,
            comment="快捷回复正文，全局去重",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            comment="创建时间（UTC）",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("content"),
    )
    op.drop_constraint("ck_asset_kind", "asset", type_="check")
    op.create_check_constraint(
        "ck_asset_kind",
        "asset",
        "kind IN ('avatar', 'message_image', 'card_image', 'logo', 'sticker')",
    )


def downgrade() -> None:
    """移除快捷回复表并恢复旧素材类型约束。"""
    op.drop_constraint("ck_asset_kind", "asset", type_="check")
    op.create_check_constraint(
        "ck_asset_kind",
        "asset",
        "kind IN ('avatar', 'message_image', 'card_image', 'logo')",
    )
    op.drop_table("quick_reply")
