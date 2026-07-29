"""CSV 结构化解析器。"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from app.knowledge.domain import ParsedDocument, ParsedUnit
from app.knowledge.parsers.base import read_text

_QUESTION_HEADERS = {"问题", "客户问题", "question", "咨询"}
_ANSWER_HEADERS = {"回答", "应答", "应答话术", "answer", "回复"}
_PRODUCT_HEADERS = {"产品", "产品名称", "product"}
_SPEAKER_HEADERS = {"昵称", "说话人", "角色", "speaker", "name"}
_CONTENT_HEADERS = {"内容", "消息", "正文", "content", "message"}


def _find_value(row: dict[str, str], candidates: set[str]) -> str | None:
    """按候选表头查找第一个非空值。"""
    for key, value in row.items():
        if key.strip().lower() in candidates and value.strip():
            return value.strip()
    return None


def parse_csv(path: Path) -> ParsedDocument:
    """按表头和行号解析 CSV。

    Args:
        path: CSV 文件路径。

    Returns:
        ParsedDocument: 结构化行或聊天消息单元。
    """
    text = read_text(path)
    sample = text[:8192]
    warnings: list[str] = []
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel
        warnings.append("未识别 CSV 分隔符，已按逗号处理")

    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise ValueError("CSV 缺少表头")

    units: list[ParsedUnit] = []
    for row_no, raw_row in enumerate(reader, start=2):
        fields = {
            str(key).strip(): str(value or "").strip()
            for key, value in raw_row.items()
            if key is not None and str(value or "").strip()
        }
        if not fields:
            continue
        question = _find_value(fields, _QUESTION_HEADERS)
        answer = _find_value(fields, _ANSWER_HEADERS)
        product = _find_value(fields, _PRODUCT_HEADERS)
        speaker = _find_value(fields, _SPEAKER_HEADERS)
        content = _find_value(fields, _CONTENT_HEADERS)

        if speaker and content:
            unit_type = "chat_message"
            text_value = content
        elif question or answer:
            unit_type = "qa_row"
            text_value = " | ".join(f"{key}:{value}" for key, value in fields.items())
        else:
            unit_type = "product" if product else "paragraph"
            text_value = " | ".join(f"{key}:{value}" for key, value in fields.items())
        units.append(
            ParsedUnit(
                text=text_value,
                unit_type=unit_type,
                source_locator={"row_no": row_no},
                speaker=speaker,
                fields=fields,
            )
        )
    return ParsedDocument(units=units, warnings=warnings)
