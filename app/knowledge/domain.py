"""知识库清洗流水线使用的领域数据结构。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

UnitType = Literal["paragraph", "chat_message", "qa_row", "product"]
CorpusType = Literal["style", "product", "case", "snippet"]


@dataclass(slots=True)
class ParsedUnit:
    """格式解析后的最小内容单元。

    Attributes:
        text: 尚未执行业务清洗的文本。
        unit_type: 内容结构类型。
        source_locator: 工作表、行号、段落号或消息序号。
        speaker: 聊天消息说话人。
        sent_at: 原始消息时间；无法解析时为空。
        fields: CSV、Excel 或 Word 表格的结构化字段。
    """

    text: str
    unit_type: UnitType
    source_locator: dict[str, Any]
    speaker: str | None = None
    sent_at: datetime | None = None
    fields: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class ParsedDocument:
    """单个文件的解析结果。"""

    units: list[ParsedUnit]
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CleanUnit:
    """完成规范化、脱敏和质量过滤后的内容单元。"""

    text: str
    unit_type: UnitType
    source_locator: dict[str, Any]
    speaker: str | None = None
    sent_at: datetime | None = None
    fields: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class CleaningStats:
    """一次清洗运行的统计信息。"""

    input_units: int = 0
    output_units: int = 0
    filtered_count: int = 0
    duplicate_count: int = 0
    redaction_stats: dict[str, int] = field(default_factory=dict)
    filter_stats: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def increment_redaction(self, kind: str, count: int) -> None:
        """累加指定隐私类型的命中数量。

        Args:
            kind: 隐私类型。
            count: 本次命中数量。

        Returns:
            None
        """
        if count:
            self.redaction_stats[kind] = self.redaction_stats.get(kind, 0) + count

    def increment_filter(self, reason: str) -> None:
        """累加指定过滤原因的数量。"""
        self.filtered_count += 1
        self.filter_stats[reason] = self.filter_stats.get(reason, 0) + 1


@dataclass(slots=True)
class KnowledgeChunkData:
    """持久化前的知识库切片。"""

    corpus_type: CorpusType
    content: str
    embedding_text: str
    token_count: int
    content_hash: str
    source_locator: dict[str, Any]
    metadata: dict[str, Any]
    is_canonical: bool = True
    duplicate_of_index: int | None = None
