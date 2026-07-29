"""聊天、问答和普通文本的语义切片实现。"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from app.knowledge.domain import CleanUnit, KnowledgeChunkData

_SENTENCE_RE = re.compile(r"(?<=[。！？!?；;\n])")
_PRODUCT_KEYS = {"产品", "产品名称", "product"}
_SCENE_KEYS = {"场景", "scene", "分类", "主题"}
_PERSONA_KEYS = {"人物", "角色风格", "persona", "顾问"}
_STYLE_MARKERS = ("沟通风格", "回复特点", "话术风格", "角色风格", "语气风格")
_STYLE_HINTS = ("温柔", "共情", "安抚", "口语", "耐心", "陪伴", "先安抚", "不像客服")


def _looks_like_style(text: str) -> bool:
    """判断文本是否为沟通风格 / 回复特点说明。"""
    if any(marker in text for marker in _STYLE_MARKERS):
        return True
    if ("风格" in text or "语气" in text) and any(hint in text for hint in _STYLE_HINTS):
        return True
    return False


def estimate_tokens(text: str) -> int:
    """估算中英文混合文本 token 数。

    中文按单字符近似一个 token，连续 ASCII 单词按一个 token 估算。该值用于
    稳定控制切片大小，不用于供应商计费。
    """
    chinese = len(re.findall(r"[\u3400-\u9fff]", text))
    ascii_words = len(re.findall(r"[A-Za-z0-9_]+", text))
    punctuation = len(re.findall(r"[^\sA-Za-z0-9_\u3400-\u9fff]", text))
    return max(1, chinese + ascii_words + punctuation // 3)


def _split_text(text: str, max_tokens: int = 512) -> list[str]:
    """按句子拆分超长文本并保持内容完整。"""
    if estimate_tokens(text) <= max_tokens:
        return [text]
    sentences = [sentence.strip() for sentence in _SENTENCE_RE.split(text) if sentence.strip()]
    pieces: list[str] = []
    buffer = ""
    for sentence in sentences:
        candidate = f"{buffer}{sentence}" if buffer else sentence
        if estimate_tokens(candidate) <= max_tokens:
            buffer = candidate
            continue
        if buffer:
            pieces.append(buffer)
            buffer = ""
        if estimate_tokens(sentence) <= max_tokens:
            buffer = sentence
            continue
        # 无标点的异常超长内容按字符窗口兜底，确保不静默丢失尾部。
        width = max(200, max_tokens)
        pieces.extend(sentence[index : index + width] for index in range(0, len(sentence), width))
    if buffer:
        pieces.append(buffer)
    return pieces


def _field_value(fields: dict[str, str], candidates: set[str]) -> str | None:
    """读取候选字段的第一个有效值。"""
    for key, value in fields.items():
        if key.strip().lower() in candidates and value.strip():
            return value.strip()
    return None


def _metadata(unit: CleanUnit) -> dict[str, Any]:
    """从结构化字段提取检索过滤 metadata。"""
    product = _field_value(unit.fields, _PRODUCT_KEYS)
    scene = _field_value(unit.fields, _SCENE_KEYS)
    persona = _field_value(unit.fields, _PERSONA_KEYS)
    metadata: dict[str, Any] = {}
    if product:
        metadata["products"] = [
            item.strip() for item in re.split(r"[,，、/]", product) if item.strip()
        ]
    if scene:
        metadata["scene"] = [scene]
    if persona:
        metadata["persona"] = persona
    return metadata


def _corpus_type(unit: CleanUnit) -> str:
    """根据结构和字段判断语料类型。"""
    combined = f"{unit.text} {' '.join(unit.fields.values())}"
    if _looks_like_style(combined):
        return "style"
    if unit.unit_type == "chat_message":
        return "case"
    if unit.unit_type in {"qa_row", "product"} or _field_value(unit.fields, _PRODUCT_KEYS):
        return "product"
    return "snippet"


def _make_chunk(
    content: str,
    corpus_type: str,
    source_locator: dict[str, Any],
    metadata: dict[str, Any],
) -> KnowledgeChunkData:
    """构造单个知识库切片。"""
    labels: list[str] = [f"类型:{corpus_type}"]
    if metadata.get("scene"):
        labels.append(f"场景:{','.join(metadata['scene'])}")
    if metadata.get("products"):
        labels.append(f"产品:{','.join(metadata['products'])}")
    if metadata.get("persona"):
        labels.append(f"人物:{metadata['persona']}")
    embedding_text = "\n".join([*labels, content])
    return KnowledgeChunkData(
        corpus_type=corpus_type,  # type: ignore[arg-type]
        content=content,
        embedding_text=embedding_text,
        token_count=estimate_tokens(embedding_text),
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        source_locator=source_locator,
        metadata=metadata,
    )


def _chunk_chat(units: list[CleanUnit]) -> list[KnowledgeChunkData]:
    """按六条一组、重叠一条切分连续聊天消息。"""
    chunks: list[KnowledgeChunkData] = []
    step = 5
    window = 6
    for start in range(0, len(units), step):
        group = units[start : start + window]
        if not group:
            continue
        content = "\n".join(
            f"{unit.speaker or '未知角色'}: {unit.text}" for unit in group
        )
        locator: dict[str, Any] = {
            "message_start": group[0].source_locator.get("message_no", start + 1),
            "message_end": group[-1].source_locator.get("message_no", start + len(group)),
        }
        roles = list(dict.fromkeys(unit.speaker for unit in group if unit.speaker))
        metadata: dict[str, Any] = {"roles": roles}
        if group[0].sent_at:
            metadata["started_at"] = group[0].sent_at.isoformat()
        if group[-1].sent_at:
            metadata["ended_at"] = group[-1].sent_at.isoformat()
        chunks.append(_make_chunk(content, "case", locator, metadata))
        if start + window >= len(units):
            break
    return chunks


def _chunk_structured(unit: CleanUnit) -> list[KnowledgeChunkData]:
    """切分产品、问答和单行结构化资料。"""
    metadata = _metadata(unit)
    corpus_type = _corpus_type(unit)
    # 使用清洗字段重建内容，避免原始拼接文本与字段脱敏结果不一致。
    content = (
        " | ".join(f"{key}:{value}" for key, value in unit.fields.items())
        if unit.fields
        else unit.text
    )
    pieces = _split_text(content)
    return [
        _make_chunk(piece, corpus_type, dict(unit.source_locator), dict(metadata))
        for piece in pieces
    ]


def _chunk_paragraphs(units: Iterable[CleanUnit]) -> list[KnowledgeChunkData]:
    """按段落组合普通资料切片。"""
    chunks: list[KnowledgeChunkData] = []
    buffer: list[str] = []
    locators: list[dict[str, Any]] = []

    def flush() -> None:
        nonlocal buffer, locators
        if not buffer:
            return
        content = "\n\n".join(buffer)
        chunks.append(
            _make_chunk(
                content,
                "style" if _looks_like_style(content) else "snippet",
                {"parts": list(locators)},
                {},
            )
        )
        buffer = []
        locators = []

    for unit in units:
        for piece in _split_text(unit.text):
            candidate = "\n\n".join([*buffer, piece])
            if buffer and estimate_tokens(candidate) > 512:
                flush()
            buffer.append(piece)
            locators.append(dict(unit.source_locator))
    flush()
    return chunks


def chunk_units(
    units: list[CleanUnit],
    source_path: Path | None = None,
) -> list[KnowledgeChunkData]:
    """根据内容结构生成可向量化切片。

    Args:
        units: 清洗后的内容单元。
        source_path: 原文件路径，仅用于补充文件名 metadata。

    Returns:
        list[KnowledgeChunkData]: 保留来源定位的语义切片。
    """
    chunks: list[KnowledgeChunkData] = []
    index = 0
    while index < len(units):
        unit = units[index]
        if unit.unit_type == "chat_message":
            end = index
            while end < len(units) and units[end].unit_type == "chat_message":
                end += 1
            chunks.extend(_chunk_chat(units[index:end]))
            index = end
            continue
        if unit.unit_type in {"qa_row", "product"} or unit.fields:
            chunks.extend(_chunk_structured(unit))
            index += 1
            continue
        end = index
        while (
            end < len(units)
            and units[end].unit_type == "paragraph"
            and not units[end].fields
        ):
            end += 1
        chunks.extend(_chunk_paragraphs(units[index:end]))
        index = end

    canonical_by_hash: dict[str, int] = {}
    for chunk_index, chunk in enumerate(chunks):
        if source_path:
            chunk.metadata["source_filename"] = source_path.name
        duplicate_index = canonical_by_hash.get(chunk.content_hash)
        if duplicate_index is None:
            canonical_by_hash[chunk.content_hash] = chunk_index
        else:
            chunk.is_canonical = False
            chunk.duplicate_of_index = duplicate_index
    if not chunks:
        raise ValueError("切片后没有可入库内容")
    return chunks
