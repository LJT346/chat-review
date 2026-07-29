"""普通文本和微信/企微聊天文本解析器。"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from app.knowledge.domain import ParsedDocument, ParsedUnit
from app.knowledge.parsers.base import read_text

_CHAT_LINE_RE = re.compile(
    r"^(?:(?P<time>\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}(?::\d{2})?)\s+)?"
    r"(?P<speaker>[^:：\n]{1,80})[:：]\s*(?P<content>.+)$"
)
_TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M")


def _parse_time(value: str | None) -> datetime | None:
    """解析聊天导出时间。"""
    if not value:
        return None
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _parse_chat(text: str) -> list[ParsedUnit]:
    """尝试将文本解析为逐条聊天消息。"""
    units: list[ParsedUnit] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        match = _CHAT_LINE_RE.match(line)
        if match:
            units.append(
                ParsedUnit(
                    text=match.group("content"),
                    unit_type="chat_message",
                    source_locator={"line_no": line_no, "message_no": len(units) + 1},
                    speaker=match.group("speaker").strip(),
                    sent_at=_parse_time(match.group("time")),
                )
            )
        elif units:
            units[-1].text = f"{units[-1].text}\n{line}"
    return units


def parse_text(path: Path) -> ParsedDocument:
    """解析聊天导出或普通 TXT。

    Args:
        path: TXT 文件路径。

    Returns:
        ParsedDocument: 聊天消息或普通段落单元。
    """
    text = read_text(path)
    chat_units = _parse_chat(text)
    # 至少两条带角色消息才判定为聊天，避免普通正文中的冒号误判。
    if len(chat_units) >= 2:
        return ParsedDocument(units=chat_units)

    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", text)
        if paragraph.strip()
    ]
    units = [
        ParsedUnit(
            text=paragraph,
            unit_type="paragraph",
            source_locator={"paragraph_no": index},
        )
        for index, paragraph in enumerate(paragraphs, start=1)
    ]
    return ParsedDocument(units=units)
