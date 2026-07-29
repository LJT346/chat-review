"""知识库查询向量化、Qdrant 召回与 PostgreSQL 正文读取。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select

from app import config
from app.db import SessionLocal
from app.knowledge.cleaners.normalize import normalize_text
from app.knowledge.cleaners.privacy import redact_text
from app.knowledge.embeddings import embed_query
from app.knowledge.vectorstores import get_vector_store
from app.models import KnowledgeChunk, KnowledgeDocument

_STYLE_QUERY = "沟通风格 回复特点 话术风格 语气 先安抚再建议"


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """最终提供给案例生成服务的检索结果。"""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    content: str
    score: float
    corpus_type: str
    metadata: dict


@dataclass(slots=True)
class GenerationEvidence:
    """按类型分组的生成检索证据，对应 Prompt 各参考区。"""

    style: list[RetrievalResult] = field(default_factory=list)
    product: list[RetrievalResult] = field(default_factory=list)
    case: list[RetrievalResult] = field(default_factory=list)
    snippet: list[RetrievalResult] = field(default_factory=list)

    def has_any(self) -> bool:
        """是否至少命中一类语料。"""
        return bool(self.style or self.product or self.case or self.snippet)

    def all_results(self) -> list[RetrievalResult]:
        """按风格 → 产品 → 案例 → 片段顺序展开全部命中。"""
        return [*self.style, *self.product, *self.case, *self.snippet]


def _looks_like_style(text: str) -> bool:
    """判断正文是否更像沟通风格 / 回复特点说明。"""
    markers = ("沟通风格", "回复特点", "话术风格", "角色风格", "语气风格")
    hints = ("温柔", "共情", "安抚", "口语", "耐心", "陪伴", "先安抚", "不像客服")
    if any(marker in text for marker in markers):
        return True
    return ("风格" in text or "语气" in text) and any(hint in text for hint in hints)


def search_results(
    query: str,
    owner_key: str,
    top_k: int | None = None,
    corpus_types: list[str] | None = None,
    per_document_limit: int | None = None,
) -> list[RetrievalResult]:
    """检索、去重并读取当前已发布切片正文。

    Args:
        query: 运营提交的对话方向。
        owner_key: 用户空间标识。
        top_k: 最终返回条数。
        corpus_types: 可选语料类型过滤。
        per_document_limit: 单文档最多保留条数；默认读全局配置。

    Returns:
        list[RetrievalResult]: 按向量相似度排序的有效结果。
    """
    normalized, _stats = redact_text(normalize_text(query))
    if not normalized:
        return []
    vector = embed_query(normalized)
    doc_limit = (
        config.RAG_PER_DOCUMENT_LIMIT
        if per_document_limit is None
        else per_document_limit
    )
    hits = get_vector_store().search(
        vector,
        owner_key=owner_key,
        index_version=config.RAG_INDEX_VERSION,
        limit=max(config.RAG_CANDIDATE_TOP_K, top_k or config.RAG_TOP_K),
        corpus_types=corpus_types,
    )
    if not hits:
        return []

    ids = [hit.chunk_id for hit in hits]
    db = SessionLocal()
    try:
        rows = db.execute(
            select(KnowledgeChunk, KnowledgeDocument)
            .join(
                KnowledgeDocument,
                KnowledgeDocument.id == KnowledgeChunk.document_id,
            )
            .where(
                KnowledgeChunk.id.in_(ids),
                KnowledgeDocument.owner_key == owner_key,
                KnowledgeChunk.is_canonical.is_(True),
                KnowledgeDocument.status.in_(("ready", "reindexing")),
                KnowledgeChunk.index_version == KnowledgeDocument.index_version,
            )
        ).all()
        by_id = {chunk.id: (chunk, document) for chunk, document in rows}
    finally:
        db.close()

    desired = top_k or config.RAG_TOP_K
    accepted: list[RetrievalResult] = []
    seen_hashes: set[str] = set()
    per_document: dict[uuid.UUID, int] = {}
    for hit in hits:
        row = by_id.get(hit.chunk_id)
        if row is None:
            continue
        chunk, document = row
        if chunk.content_hash in seen_hashes:
            continue
        count = per_document.get(document.id, 0)
        if count >= doc_limit:
            continue
        seen_hashes.add(chunk.content_hash)
        per_document[document.id] = count + 1
        accepted.append(
            RetrievalResult(
                chunk_id=chunk.id,
                document_id=document.id,
                content=chunk.content,
                score=hit.score,
                corpus_type=chunk.corpus_type,
                metadata=dict(chunk.chunk_metadata or {}),
            )
        )
        if len(accepted) >= desired:
            break
    return accepted


def search(query: str, owner_key: str, top_k: int | None = None) -> list[str]:
    """返回与现有生成服务兼容的纯文本检索结果。

    Args:
        query: 对话方向。
        owner_key: 用户空间标识。
        top_k: 最终返回数量。

    Returns:
        list[str]: 清洗后的语料正文。
    """
    return [
        result.content
        for result in search_results(query, owner_key=owner_key, top_k=top_k)
    ]


def search_for_generation(query: str, owner_key: str) -> GenerationEvidence:
    """按风格 / 产品 / 案例 / 片段分桶检索，供 AI 生成对话注入。

    Args:
        query: 运营填写的对话方向。
        owner_key: 用户空间标识。

    Returns:
        GenerationEvidence: 分类后的检索证据。
    """
    style = search_results(
        query=f"{query}\n{_STYLE_QUERY}",
        owner_key=owner_key,
        top_k=config.RAG_STYLE_TOP_K,
        corpus_types=["style"],
        per_document_limit=config.RAG_STYLE_TOP_K,
    )
    if len(style) < config.RAG_STYLE_TOP_K:
        fallback = search_results(
            query=_STYLE_QUERY,
            owner_key=owner_key,
            top_k=config.RAG_STYLE_TOP_K * 2,
            corpus_types=["style", "snippet"],
            per_document_limit=config.RAG_STYLE_TOP_K,
        )
        seen = {item.chunk_id for item in style}
        for item in fallback:
            if item.chunk_id in seen:
                continue
            if item.corpus_type == "style" or _looks_like_style(item.content):
                style.append(item)
                seen.add(item.chunk_id)
            if len(style) >= config.RAG_STYLE_TOP_K:
                break

    product = search_results(
        query=query,
        owner_key=owner_key,
        top_k=config.RAG_PRODUCT_TOP_K,
        corpus_types=["product"],
        per_document_limit=config.RAG_PRODUCT_TOP_K,
    )
    case = search_results(
        query=query,
        owner_key=owner_key,
        top_k=config.RAG_CASE_TOP_K,
        corpus_types=["case"],
        per_document_limit=config.RAG_CASE_TOP_K,
    )
    snippet = search_results(
        query=query,
        owner_key=owner_key,
        top_k=config.RAG_SNIPPET_TOP_K,
        corpus_types=["snippet"],
        per_document_limit=config.RAG_SNIPPET_TOP_K,
    )
    used_ids = {item.chunk_id for item in [*style, *product, *case]}
    snippet = [
        item
        for item in snippet
        if item.chunk_id not in used_ids and not _looks_like_style(item.content)
    ][: config.RAG_SNIPPET_TOP_K]

    return GenerationEvidence(
        style=style,
        product=product,
        case=case,
        snippet=snippet,
    )
