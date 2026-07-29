"""知识库兼容门面。

新实现位于 app.knowledge 包。本模块保留生成服务和既有测试使用的函数名，
避免知识库模块化改造影响聊天生成业务。
"""

from __future__ import annotations

from pathlib import Path

from app.knowledge.chunkers import chunk_units
from app.knowledge.cleaners import clean_document
from app.knowledge.cleaners.normalize import normalize_text
from app.knowledge.cleaners.privacy import redact_text
from app.knowledge.parsers import parse_document
from app.knowledge.retrieval import (
    GenerationEvidence,
    search,
    search_for_generation,
    search_results,
)


def redact_personal_data(text: str) -> str:
    """规范化并脱敏常见个人信息。

    Args:
        text: 原始语料或查询文本。

    Returns:
        str: 脱敏后的文本。
    """
    redacted, _stats = redact_text(normalize_text(text))
    return redacted


def parse_and_chunk(path: Path, fmt: str) -> list[str]:
    """解析、清洗并按新策略切分文件。

    Args:
        path: 语料文件路径。
        fmt: txt/csv/docx/xls/xlsx。

    Returns:
        list[str]: 清洗后的切片正文。
    """
    parsed = parse_document(path, fmt)
    units, _stats = clean_document(parsed)
    return [chunk.content for chunk in chunk_units(units, path)]


__all__ = [
    "GenerationEvidence",
    "parse_and_chunk",
    "redact_personal_data",
    "search",
    "search_for_generation",
    "search_results",
]
