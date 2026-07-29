"""聊天预览可选字体定义。

仅允许白名单中的字体键写入数据库，渲染时展开为安全的 CSS font-family 栈。
"""

from __future__ import annotations

#: 预览字体选项：键存入数据库，值为 CSS font-family。
MESSAGE_FONT_FAMILIES: dict[str, str] = {
    "system": (
        '-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", '
        '"Microsoft YaHei", sans-serif'
    ),
    "pingfang": '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
    "yahei": '"Microsoft YaHei", "PingFang SC", "Hiragino Sans GB", sans-serif',
    "heiti": '"Heiti SC", "STHeiti", SimHei, "Microsoft YaHei", sans-serif',
    "songti": '"Songti SC", "STSong", SimSun, serif',
    "kaiti": '"Kaiti SC", "STKaiti", KaiTi, serif',
    # 小米兰亭 Pro 为 MIUI 系统字体；新机多为 MiSans（同族继承）
    "milanting": (
        '"MiSans", "小米兰亭 Pro", "MI LanTing Pro", "小米兰亭", '
        '"PingFang SC", "Microsoft YaHei", sans-serif'
    ),
}

#: 前端下拉展示名
MESSAGE_FONT_FAMILY_LABELS: dict[str, str] = {
    "system": "系统默认",
    "pingfang": "苹方",
    "yahei": "微软雅黑",
    "heiti": "黑体",
    "songti": "宋体",
    "kaiti": "楷体",
    "milanting": "小米兰亭 Pro",
}

DEFAULT_MESSAGE_FONT_FAMILY = "milanting"

#: 表情字体始终接在正文字体后，避免 Emoji 回落到正文字形
EMOJI_FONT_FALLBACK = (
    '"Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", sans-serif'
)


def normalize_message_font_family(value: str | None) -> str | None:
    """校验并规范化字体键；空值表示使用默认字体。

    Args:
        value: 前端或数据库中的字体键。

    Returns:
        str | None: 合法字体键；空输入返回 None。

    Raises:
        ValueError: 字体键不在白名单内。
    """
    if value is None:
        return None
    key = value.strip()
    if not key:
        return None
    if key not in MESSAGE_FONT_FAMILIES:
        allowed = "、".join(MESSAGE_FONT_FAMILIES)
        raise ValueError(f"不支持的字体：{key}，可选：{allowed}")
    return key


def css_font_family(value: str | None) -> str:
    """把字体键展开为完整 CSS font-family。

    Args:
        value: 数据库字体键；空则使用系统默认。

    Returns:
        str: 可直接写入 CSS 的 font-family 值。
    """
    key = value if value in MESSAGE_FONT_FAMILIES else DEFAULT_MESSAGE_FONT_FAMILY
    return f"{MESSAGE_FONT_FAMILIES[key]}, {EMOJI_FONT_FALLBACK}"
