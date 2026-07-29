"""文本、角色和结构字段规范化规则。"""

from __future__ import annotations

import re
import unicodedata

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_HORIZONTAL_SPACE_RE = re.compile(r"[ \t\u3000]+")
_EXCESSIVE_NEWLINES_RE = re.compile(r"\n{3,}")
_BROKEN_WORDS = {
    "精 子": "精子",
    "卵 子": "卵子",
    "调 理": "调理",
    "备 孕": "备孕",
}


def normalize_text(value: str) -> str:
    """执行不改变业务语义的文本规范化。

    Args:
        value: 原始文本。

    Returns:
        str: 完成 Unicode、空白、换行和明确断词修复的文本。
    """
    text = unicodedata.normalize("NFC", value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_RE.sub("", text)
    text = _ZERO_WIDTH_RE.sub("", text)
    lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = _EXCESSIVE_NEWLINES_RE.sub("\n\n", text).strip()
    for broken, fixed in _BROKEN_WORDS.items():
        text = text.replace(broken, fixed)
    return text


def normalize_speaker(value: str | None) -> str | None:
    """规范化聊天角色显示名。

    Args:
        value: 原始说话人名称。

    Returns:
        str | None: 清理导出标记后的名称。
    """
    if not value:
        return None
    speaker = normalize_text(value)
    speaker = re.sub(r"@微信@微信联系人$", "", speaker).strip()
    speaker = re.sub(r"^H1\((.*?)\)$", r"\1", speaker).strip()
    return speaker[:80] or None
