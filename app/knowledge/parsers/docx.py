"""Word DOCX 段落与表格解析器。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterator

from app.knowledge.domain import ParsedDocument, ParsedUnit
from app.knowledge.parsers.spreadsheet import build_structured_row, normalize_headers
from app.knowledge.parsers.text import _CHAT_LINE_RE, _parse_time

_WECHAT_META_RE = re.compile(
    r"^(?P<speaker>.+?)(?:\s*)(?P<date>(?:\d{4}/)?\d{1,2}/\d{1,2})"
    r"\s+(?P<time>\d{1,2}:\d{2}:\d{2})$"
)
_WECHAT_CONTACT_SUFFIX = "@微信@微信联系人"


def _iter_body_blocks(document: Any) -> Iterator[tuple[str, Any]]:
    """按正文顺序遍历顶层段落和表格。

    Args:
        document: ``python-docx`` 文档对象。

    Yields:
        tuple[str, Any]: 块类型（paragraph/table）与对应对象。
    """
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P

    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield "paragraph", Paragraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield "table", Table(child, document)


def _wechat_meta(line: str) -> tuple[str, str, str] | None:
    """解析 Word 聊天导出中的昵称、日期和时间元数据行。

    Args:
        line: 单行 Word 正文。

    Returns:
        tuple[str, str, str] | None: 昵称、日期、时间；非元数据行返回空。
    """
    match = _WECHAT_META_RE.match(line.strip())
    if match is None:
        return None
    speaker = match.group("speaker").strip()
    if speaker.endswith(_WECHAT_CONTACT_SUFFIX):
        speaker = speaker[: -len(_WECHAT_CONTACT_SUFFIX)].strip()
    if not speaker:
        return None
    return speaker, match.group("date"), match.group("time")


def _parse_wechat_paragraphs(
    records: list[tuple[int, str]],
) -> tuple[list[ParsedUnit], int] | None:
    """拆分 Word 中一个段落包含多条消息的微信聊天导出。

    Args:
        records: ``(正文段落号, 段落文本)`` 列表。

    Returns:
        tuple[list[ParsedUnit], int] | None: 内容单元和无文字消息数；未识别为
        微信导出时返回 ``None``。
    """
    metadata_count = sum(
        1
        for _paragraph_no, text in records
        for line in text.splitlines()
        if _wechat_meta(line) is not None
    )
    if metadata_count < 2:
        return None

    units: list[ParsedUnit] = []
    message_no = 0
    empty_message_count = 0
    for paragraph_no, text in records:
        leading_lines: list[str] = []
        paragraph_message_units: list[ParsedUnit] = []
        current_meta: tuple[str, str, str] | None = None
        content_lines: list[str] = []

        def flush_message() -> None:
            """将当前聊天消息写入本段解析结果。"""
            nonlocal current_meta, content_lines, message_no, empty_message_count
            if current_meta is None:
                return
            content = "\n".join(content_lines).strip()
            if not content:
                empty_message_count += 1
                current_meta = None
                content_lines = []
                return
            speaker, date_value, time_value = current_meta
            message_no += 1
            full_time = (
                f"{date_value} {time_value}"
                if date_value.count("/") == 2
                else None
            )
            paragraph_message_units.append(
                ParsedUnit(
                    text=content,
                    unit_type="chat_message",
                    source_locator={
                        "paragraph_no": paragraph_no,
                        "message_no": message_no,
                        "source_time": f"{date_value} {time_value}",
                    },
                    speaker=speaker,
                    sent_at=_parse_time(full_time),
                )
            )
            current_meta = None
            content_lines = []

        for raw_line in text.splitlines():
            line = raw_line.strip()
            meta = _wechat_meta(line)
            if meta is not None:
                flush_message()
                current_meta = meta
                continue
            if current_meta is None:
                if line:
                    leading_lines.append(line)
            else:
                content_lines.append(raw_line.strip())
        flush_message()

        leading_text = "\n".join(leading_lines).strip()
        if leading_text:
            units.append(
                ParsedUnit(
                    text=leading_text,
                    unit_type="paragraph",
                    source_locator={"paragraph_no": paragraph_no},
                )
            )
        units.extend(paragraph_message_units)
    return units, empty_message_count


def parse_docx(path: Path) -> ParsedDocument:
    """解析 DOCX 的正文段落和表格文字。

    图片不执行 OCR；若文档包含内嵌图片，会在清洗报告中记录跳过提示。

    Args:
        path: DOCX 文件路径。

    Returns:
        ParsedDocument: 保留段落号、表格号和行号的内容单元。
    """
    from docx import Document

    document = Document(path)
    paragraph_records: list[tuple[int, str]] = []
    table_units: list[ParsedUnit] = []
    paragraph_no = 0
    table_no = 0
    for block_type, block in _iter_body_blocks(document):
        if block_type == "paragraph":
            paragraph_no += 1
            text = str(block.text or "").strip()
            if text:
                paragraph_records.append((paragraph_no, text))
            continue

        table_no += 1
        headers: list[str] | None = None
        for row_no, row in enumerate(block.rows, start=1):
            values = [str(cell.text or "").strip() for cell in row.cells]
            if not any(values):
                continue
            if headers is None:
                headers = normalize_headers(values)
                continue
            unit = build_structured_row(
                headers,
                values,
                {"table_no": table_no, "row_no": row_no},
            )
            if unit is not None:
                table_units.append(unit)

    wechat_result = _parse_wechat_paragraphs(paragraph_records)
    empty_message_count = 0
    if wechat_result is not None:
        paragraph_units, empty_message_count = wechat_result
    else:
        matched_chat_count = sum(
            1 for _number, text in paragraph_records if _CHAT_LINE_RE.match(text)
        )
        paragraph_units = []
        message_no = 0
        for number, text in paragraph_records:
            match = _CHAT_LINE_RE.match(text) if matched_chat_count >= 2 else None
            if match is None:
                paragraph_units.append(
                    ParsedUnit(
                        text=text,
                        unit_type="paragraph",
                        source_locator={"paragraph_no": number},
                    )
                )
                continue
            message_no += 1
            paragraph_units.append(
                ParsedUnit(
                    text=match.group("content"),
                    unit_type="chat_message",
                    source_locator={"paragraph_no": number, "message_no": message_no},
                    speaker=match.group("speaker").strip(),
                    sent_at=_parse_time(match.group("time")),
                )
            )

    warnings: list[str] = []
    image_count = len(document.inline_shapes)
    if image_count:
        warnings.append(
            f"文档包含 {image_count} 张内嵌图片，当前仅提取文字，未执行 OCR"
        )
    if empty_message_count:
        warnings.append(
            f"已跳过 {empty_message_count} 条无文字聊天记录（可能为图片消息）"
        )
    return ParsedDocument(units=[*paragraph_units, *table_units], warnings=warnings)
