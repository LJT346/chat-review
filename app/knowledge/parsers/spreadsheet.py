"""Excel 与 Word 表格的结构化行转换工具。"""

from __future__ import annotations

from typing import Any

from app.knowledge.domain import ParsedUnit, UnitType

_QUESTION_MARKERS = {"问题", "客户问题", "question", "咨询"}
_ANSWER_MARKERS = {"回答", "应答", "应答话术", "answer", "回复"}
_PRODUCT_MARKERS = {"产品", "产品名称", "product"}
_SPEAKER_MARKERS = {"昵称", "说话人", "角色", "speaker", "name"}
_CONTENT_MARKERS = {"内容", "消息", "正文", "content", "message"}


def normalize_headers(values: list[str]) -> list[str]:
    """补齐空表头，生成稳定的结构化字段名。

    Args:
        values: 表头行的单元格文本。

    Returns:
        list[str]: 可用于构造字段字典的表头。
    """
    return [
        value.strip() if value.strip() else f"未命名列{index}"
        for index, value in enumerate(values, start=1)
    ]


def _find_value(fields: dict[str, str], candidates: set[str]) -> str | None:
    """按候选表头读取第一个非空字段值。"""
    for key, value in fields.items():
        if key.strip().lower() in candidates and value.strip():
            return value.strip()
    return None


def build_structured_row(
    headers: list[str],
    values: list[str],
    source_locator: dict[str, Any],
) -> ParsedUnit | None:
    """将电子表格或 Word 表格的一行转换为统一内容单元。

    Args:
        headers: 已规范化的字段名。
        values: 当前数据行的单元格文本。
        source_locator: 工作表、表格和原始行号等来源信息。

    Returns:
        ParsedUnit | None: 有有效字段时返回内容单元，否则返回 ``None``。
    """
    fields = {
        headers[index]: value.strip()
        for index, value in enumerate(values)
        if index < len(headers) and value.strip()
    }
    if not fields:
        return None

    question = _find_value(fields, _QUESTION_MARKERS)
    answer = _find_value(fields, _ANSWER_MARKERS)
    product = _find_value(fields, _PRODUCT_MARKERS)
    speaker = _find_value(fields, _SPEAKER_MARKERS)
    content = _find_value(fields, _CONTENT_MARKERS)
    unit_type: UnitType
    if speaker and content:
        unit_type = "chat_message"
        text = content
    elif question or answer:
        unit_type = "qa_row"
        text = " | ".join(f"{key}:{value}" for key, value in fields.items())
    else:
        unit_type = "product" if product else "paragraph"
        text = " | ".join(f"{key}:{value}" for key, value in fields.items())
    return ParsedUnit(
        text=text,
        unit_type=unit_type,
        source_locator=source_locator,
        speaker=speaker,
        fields=fields,
    )
