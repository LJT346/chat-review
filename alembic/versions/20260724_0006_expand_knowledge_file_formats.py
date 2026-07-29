"""增加 DOCX 与 XLS 知识库文件格式。

Revision ID: 20260724_0006
Revises: 20260724_0005
Create Date: 2026-07-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "20260724_0006"
down_revision: str | None = "20260724_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EXPANDED_FORMATS = "fmt IN ('txt', 'csv', 'docx', 'xls', 'xlsx')"
_LEGACY_FORMATS = "fmt IN ('txt', 'csv', 'xlsx')"


def _replace_format_constraint(
    table_name: str,
    constraint_name: str,
    expression: str,
) -> None:
    """替换指定知识库表的文件格式检查约束。

    Args:
        table_name: 数据库表名。
        constraint_name: 检查约束名称。
        expression: 新的 SQL 检查表达式。

    Returns:
        None
    """
    op.drop_constraint(constraint_name, table_name, type_="check")
    op.create_check_constraint(constraint_name, table_name, expression)


def upgrade() -> None:
    """允许知识库文档保存 DOCX 与 XLS 格式。"""
    _replace_format_constraint("corpus_doc", "ck_corpus_fmt", _EXPANDED_FORMATS)
    _replace_format_constraint(
        "kb_document",
        "ck_kb_document_fmt",
        _EXPANDED_FORMATS,
    )


def downgrade() -> None:
    """恢复仅允许 TXT、CSV 与 XLSX 的格式约束。"""
    _replace_format_constraint("corpus_doc", "ck_corpus_fmt", _LEGACY_FORMATS)
    _replace_format_constraint(
        "kb_document",
        "ck_kb_document_fmt",
        _LEGACY_FORMATS,
    )
