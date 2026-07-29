"""知识库文件解析器注册与分发。"""

from __future__ import annotations

from pathlib import Path

from app.knowledge.domain import ParsedDocument
from app.knowledge.parsers.csv_parser import parse_csv
from app.knowledge.parsers.docx import parse_docx
from app.knowledge.parsers.text import parse_text
from app.knowledge.parsers.xls import parse_xls
from app.knowledge.parsers.xlsx import parse_xlsx


def parse_document(path: Path, fmt: str) -> ParsedDocument:
    """按文件格式解析为统一内容单元。

    Args:
        path: 原始文件路径。
        fmt: 文件格式，支持 txt/csv/docx/xls/xlsx。

    Returns:
        ParsedDocument: 解析后的内容单元和告警。

    Raises:
        ValueError: 文件格式不支持或没有有效内容。
    """
    if fmt == "txt":
        result = parse_text(path)
    elif fmt == "csv":
        result = parse_csv(path)
    elif fmt == "docx":
        result = parse_docx(path)
    elif fmt == "xls":
        result = parse_xls(path)
    elif fmt == "xlsx":
        result = parse_xlsx(path)
    else:
        raise ValueError(f"不支持的知识库格式：{fmt}")
    if not result.units:
        raise ValueError("文件内容为空或无法解析")
    return result


__all__ = ["parse_document"]
