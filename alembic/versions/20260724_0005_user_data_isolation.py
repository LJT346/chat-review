"""增加轻量用户空间并隔离全部顶层业务数据。

Revision ID: 20260724_0005
Revises: 20260724_0004
Create Date: 2026-07-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260724_0005"
down_revision: str | None = "20260724_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OWNED_TABLES = (
    "dialogue",
    "asset",
    "quick_reply",
    "corpus_doc",
    "kb_document",
    "export_record",
)


def upgrade() -> None:
    """创建用户表、归属列以及用户空间内的唯一约束。"""
    op.create_table(
        "app_user",
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    for table_name in _OWNED_TABLES:
        op.add_column(
            table_name,
            sa.Column(
                "owner_key",
                sa.String(length=80),
                nullable=False,
                server_default="__legacy__",
            ),
        )
        op.create_index(
            f"ix_{table_name}_owner_key",
            table_name,
            ["owner_key"],
        )
        op.alter_column(table_name, "owner_key", server_default=None)

    op.drop_constraint("quick_reply_content_key", "quick_reply", type_="unique")
    op.create_unique_constraint(
        "uq_quick_reply_owner_content",
        "quick_reply",
        ["owner_key", "content"],
    )
    op.drop_index("ux_kb_document_sha256_active", table_name="kb_document")
    op.create_index(
        "ux_kb_document_sha256_active",
        "kb_document",
        ["owner_key", "sha256"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    """恢复全局数据与全局去重规则。"""
    op.drop_index("ux_kb_document_sha256_active", table_name="kb_document")
    op.create_index(
        "ux_kb_document_sha256_active",
        "kb_document",
        ["sha256"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_constraint(
        "uq_quick_reply_owner_content", "quick_reply", type_="unique"
    )
    op.create_unique_constraint(None, "quick_reply", ["content"])

    for table_name in reversed(_OWNED_TABLES):
        op.drop_index(f"ix_{table_name}_owner_key", table_name=table_name)
        op.drop_column(table_name, "owner_key")
    op.drop_table("app_user")
