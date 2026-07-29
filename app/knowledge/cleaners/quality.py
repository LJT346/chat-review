"""低质量内容识别和合规措辞规范化。"""

from __future__ import annotations

import re

_MEANINGFUL_RE = re.compile(r"[A-Za-z0-9\u3400-\u9fff]")
_IMAGE_PLACEHOLDERS = {"[图片]", "图片", "[表情]", "表情", "[文件]"}
_COMPLIANCE_REPLACEMENTS = {
    "一定怀上": "按节奏把条件准备充分",
    "保证怀上": "尽量把备孕条件准备充分",
    "九成以上": "尽量把概率往高了做",
    "百分百": "尽量提高可能性",
}


def normalize_compliance(value: str) -> str:
    """替换明确的绝对化承诺措辞。"""
    text = value
    for source, target in _COMPLIANCE_REPLACEMENTS.items():
        text = text.replace(source, target)
    return text


def quality_rejection_reason(value: str) -> str | None:
    """判断文本是否应被过滤。

    Args:
        value: 已规范化和脱敏的文本。

    Returns:
        str | None: 过滤原因；可保留时返回 None。
    """
    stripped = value.strip()
    if not stripped:
        return "empty"
    if stripped in _IMAGE_PLACEHOLDERS:
        return "placeholder_only"
    if not _MEANINGFUL_RE.search(stripped):
        return "symbol_only"
    if stripped in {"[手机号]", "[身份证号]", "[银行卡号]", "[订单号]"}:
        return "privacy_only"
    replacement_char_ratio = stripped.count("�") / max(len(stripped), 1)
    if replacement_char_ratio > 0.05:
        return "garbled"
    return None
