"""DashScope text-embedding-v4 与本地测试向量实现。"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence

from app import config
from app.knowledge.exceptions import RetryableKnowledgeError


def _provider() -> str:
    """解析实际 Embedding 提供方。"""
    provider = config.EMBEDDING_PROVIDER.lower()
    if provider == "auto":
        key = config.EMBEDDING_API_KEY or config.DASHSCOPE_API_KEY
        return "openai" if key else "hash"
    if provider not in {"openai", "hash"}:
        raise ValueError(f"不支持的 Embedding 提供方：{provider}")
    return provider


def _hash_embeddings(texts: Sequence[str]) -> list[list[float]]:
    """生成确定性哈希向量，仅用于离线开发和自动化测试。"""
    dimensions = config.EMBEDDING_DIMENSIONS
    vectors: list[list[float]] = []
    for text in texts:
        vector = [0.0] * dimensions
        normalized = text.strip()
        grams = [
            normalized[index : index + 3]
            for index in range(max(1, len(normalized) - 2))
        ]
        for gram in grams:
            digest = hashlib.sha256(gram.encode("utf-8")).digest()
            position = int.from_bytes(digest[:8], "big") % dimensions
            vector[position] += 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        vectors.append([value / norm for value in vector])
    return vectors


def _dashscope_embeddings(texts: Sequence[str]) -> list[list[float]]:
    """调用 DashScope OpenAI 兼容 Embedding 接口。"""
    from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError

    api_key = config.EMBEDDING_API_KEY or config.DASHSCOPE_API_KEY
    if not api_key:
        raise ValueError(
            "未配置 CHAT_EMBEDDING_API_KEY 或 CHAT_DASHSCOPE_API_KEY"
        )
    base_url = config.EMBEDDING_BASE_URL or config.DASHSCOPE_BASE_URL
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=config.LLM_TIMEOUT_SECONDS,
    )
    try:
        response = client.embeddings.create(
            model=config.EMBEDDING_MODEL,
            input=list(texts),
            dimensions=config.EMBEDDING_DIMENSIONS,
            encoding_format="float",
        )
    except (APIConnectionError, APITimeoutError, RateLimitError) as exc:
        raise RetryableKnowledgeError("DashScope Embedding 暂时不可用") from exc
    vectors = [
        item.embedding for item in sorted(response.data, key=lambda item: item.index)
    ]
    if len(vectors) != len(texts):
        raise RetryableKnowledgeError("DashScope Embedding 返回数量不一致")
    if any(len(vector) != config.EMBEDDING_DIMENSIONS for vector in vectors):
        raise ValueError("Embedding 响应维度与 CHAT_EMBEDDING_DIMENSIONS 不一致")
    return vectors


def embed_documents(texts: Sequence[str]) -> list[list[float]]:
    """批量生成知识库文档向量。

    Args:
        texts: 待向量化的非空文本序列。

    Returns:
        list[list[float]]: 与输入顺序一致的向量。
    """
    values = [text.strip() for text in texts]
    if not values:
        return []
    if any(not value for value in values):
        raise ValueError("Embedding 输入不能包含空文本")
    if _provider() == "hash":
        return _hash_embeddings(values)

    vectors: list[list[float]] = []
    batch_size = max(1, config.EMBEDDING_BATCH_SIZE)
    for start in range(0, len(values), batch_size):
        vectors.extend(_dashscope_embeddings(values[start : start + batch_size]))
    return vectors


def embed_query(query: str) -> list[float]:
    """生成查询向量。

    Args:
        query: 清洗后的查询文本。

    Returns:
        list[float]: 固定维度查询向量。
    """
    value = query.strip()
    if not value:
        raise ValueError("检索查询不能为空")
    return embed_documents([value])[0]
