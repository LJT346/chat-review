"""PostgreSQL 初始业务与知识库结构。

Revision ID: 20260724_0001
Revises:
Create Date: 2026-07-24

这是 SQLite 迁移到 PostgreSQL 的一次性基线。基线只复制本版本发布时已有的
表结构；后续新增的表和约束必须由后续 Alembic revision 显式创建。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app import models  # noqa: F401
from app.db import Base

revision: str = "20260724_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BASELINE_TABLES = (
    "dialogue",
    "message",
    "asset",
    "corpus_doc",
    "kb_document",
    "kb_ingest_job",
    "kb_chunk",
    "kb_cleaning_run",
    "kb_index_outbox",
    "export_record",
)


def _baseline_metadata() -> sa.MetaData:
    """构建 0001 发布时的固定表集合、字段与素材约束。

    Returns:
        sa.MetaData: 不包含后续快捷回复表和 sticker 类型的历史元数据。
    """
    metadata = sa.MetaData()
    for table_name in _BASELINE_TABLES:
        Base.metadata.tables[table_name].to_metadata(metadata)

    asset = metadata.tables["asset"]
    current_constraint = next(
        constraint
        for constraint in asset.constraints
        if constraint.name == "ck_asset_kind"
    )
    asset.constraints.remove(current_constraint)
    asset.append_constraint(
        sa.CheckConstraint(
            "kind IN ('avatar', 'message_image', 'card_image', 'logo')",
            name="ck_asset_kind",
        )
    )

    # message_font_size 由 0003 引入；chat_background / message_font_family
    # 分别由 0007 / 0008 引入。从动态复制的当前 ORM 表中移除，保证全新
    # 数据库按历史顺序升级时不会在后续 revision 重复创建字段。
    dialogue = metadata.tables["dialogue"]
    font_size_constraint = next(
        constraint
        for constraint in dialogue.constraints
        if constraint.name == "ck_dialogue_message_font_size"
    )
    dialogue.constraints.remove(font_size_constraint)
    dialogue._columns.remove(dialogue.c.message_font_size)

    font_family_constraint = next(
        constraint
        for constraint in dialogue.constraints
        if constraint.name == "ck_dialogue_message_font_family"
    )
    dialogue.constraints.remove(font_family_constraint)
    dialogue._columns.remove(dialogue.c.message_font_family)
    dialogue._columns.remove(dialogue.c.chat_background)

    # owner_key 与用户表由 0005 引入。动态复制当前 ORM 时主动还原历史结构，
    # 以保证全新数据库也能按 revision 顺序升级。
    for table_name in (
        "dialogue",
        "asset",
        "corpus_doc",
        "kb_document",
        "export_record",
    ):
        table = metadata.tables[table_name]
        for index in list(table.indexes):
            if any(column.name == "owner_key" for column in index.columns):
                table.indexes.remove(index)
        table._columns.remove(table.c.owner_key)

    kb_document = metadata.tables["kb_document"]
    kb_document.append_constraint(
        sa.Index(
            "ux_kb_document_sha256_active",
            kb_document.c.sha256,
            unique=True,
            postgresql_where=kb_document.c.deleted_at.is_(None),
        )
    )
    return metadata


def upgrade() -> None:
    """创建项目全部业务表、索引、约束和字段注释。"""
    _baseline_metadata().create_all(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """删除基线创建的全部项目表。"""
    _baseline_metadata().drop_all(bind=op.get_bind(), checkfirst=True)
