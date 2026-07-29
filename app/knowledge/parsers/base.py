"""知识库解析器公共协议与文本解码工具。"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.knowledge.domain import ParsedDocument


class DocumentParser(Protocol):
    """文件解析器协议。"""

    def __call__(self, path: Path) -> ParsedDocument:
        """解析文件并返回统一文档结构。"""


def read_text(path: Path) -> str:
    """自动使用 UTF-8 或 GB18030 解码文本文件。

    Args:
        path: 文本文件路径。

    Returns:
        str: 解码后的 Unicode 文本。

    Raises:
        ValueError: 文件无法使用支持的编码解码。
    """
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("文件编码不支持，仅支持 UTF-8 / GB18030")
