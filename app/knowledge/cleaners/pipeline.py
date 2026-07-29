"""知识库可审计清洗流水线。"""

from __future__ import annotations

import hashlib

from app.knowledge.cleaners.normalize import normalize_speaker, normalize_text
from app.knowledge.cleaners.privacy import redact_text
from app.knowledge.cleaners.quality import (
    normalize_compliance,
    quality_rejection_reason,
)
from app.knowledge.domain import CleanUnit, CleaningStats, ParsedDocument


def _clean_value(value: str, stats: CleaningStats) -> str:
    """清洗单个文本值并累计脱敏统计。"""
    normalized = normalize_compliance(normalize_text(value))
    redacted, redaction_stats = redact_text(normalized)
    for kind, count in redaction_stats.items():
        stats.increment_redaction(kind, count)
    return redacted


def clean_document(document: ParsedDocument) -> tuple[list[CleanUnit], CleaningStats]:
    """清洗解析结果并输出统计。

    Args:
        document: 格式解析结果。

    Returns:
        tuple[list[CleanUnit], CleaningStats]: 有效内容单元和清洗统计。
    """
    stats = CleaningStats(
        input_units=len(document.units),
        warnings=list(document.warnings),
    )
    cleaned: list[CleanUnit] = []
    seen_non_chat: set[str] = set()
    for unit in document.units:
        text = _clean_value(unit.text, stats)
        fields = {
            normalize_text(key): _clean_value(value, stats)
            for key, value in unit.fields.items()
            if normalize_text(key) and normalize_text(value)
        }
        reason = quality_rejection_reason(text)
        if reason:
            stats.increment_filter(reason)
            continue

        # 重复聊天短句可能是正常对话节奏，只对资料和话术行做单元级精确去重。
        if unit.unit_type != "chat_message":
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if digest in seen_non_chat:
                stats.duplicate_count += 1
                continue
            seen_non_chat.add(digest)

        cleaned.append(
            CleanUnit(
                text=text,
                unit_type=unit.unit_type,
                source_locator=dict(unit.source_locator),
                speaker=normalize_speaker(unit.speaker),
                sent_at=unit.sent_at,
                fields=fields,
            )
        )
    stats.output_units = len(cleaned)
    if not cleaned:
        raise ValueError("清洗后没有可入库内容")
    return cleaned, stats
