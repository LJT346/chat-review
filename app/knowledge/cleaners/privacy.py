"""知识库隐私信息脱敏规则。"""

from __future__ import annotations

import re

_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("phone", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[手机号]"),
    (
        "id_card",
        re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
        "[身份证号]",
    ),
    (
        "wechat",
        re.compile(r"(?:微信号|wxid)\s*[:：]?\s*[A-Za-z][-_A-Za-z0-9]{5,19}", re.I),
        "微信号:[已脱敏]",
    ),
    (
        "email",
        re.compile(r"(?<![\w.-])[\w.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w.-])"),
        "[邮箱]",
    ),
    (
        "bank_card",
        re.compile(r"(?<!\d)(?:\d[ -]?){16,19}(?!\d)"),
        "[银行卡号]",
    ),
    (
        "order_no",
        re.compile(r"(?:订单号|单号)\s*[:：]?\s*[A-Za-z0-9-]{8,40}", re.I),
        "订单号:[已脱敏]",
    ),
    (
        "address",
        re.compile(r"(?:收货地址|详细地址|地址)\s*[:：]\s*[^\n|]{6,120}"),
        "地址:[已脱敏]",
    ),
)


def redact_text(value: str) -> tuple[str, dict[str, int]]:
    """替换常见个人信息并返回分类统计。

    Args:
        value: 已完成基础规范化的文本。

    Returns:
        tuple[str, dict[str, int]]: 脱敏文本与各类型命中数。
    """
    text = value
    stats: dict[str, int] = {}
    for kind, pattern, replacement in _PATTERNS:
        text, count = pattern.subn(replacement, text)
        if count:
            stats[kind] = count
    return text, stats
