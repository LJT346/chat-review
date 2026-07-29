"""Qdrant collection 管理、幂等写入、检索和文档删除。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app import config
from app.knowledge.exceptions import RetryableKnowledgeError


@dataclass(frozen=True, slots=True)
class VectorPoint:
    """待写入 Qdrant 的切片向量。"""

    id: uuid.UUID
    vector: list[float]
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class VectorSearchHit:
    """Qdrant 检索命中。"""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    score: float
    payload: dict[str, Any]


class QdrantVectorStore:
    """Qdrant 文本向量集合适配器。"""

    def __init__(self) -> None:
        """按项目配置创建 Qdrant 客户端。"""
        try:
            from qdrant_client import QdrantClient
        except ImportError as exc:
            raise RuntimeError("未安装 qdrant-client，请先安装项目依赖") from exc

        if config.VECTOR_STORE_PROVIDER == "memory":
            self._client = QdrantClient(location=":memory:")
        elif config.VECTOR_STORE_PROVIDER == "qdrant":
            self._client = QdrantClient(
                url=config.QDRANT_URL,
                api_key=config.QDRANT_API_KEY or None,
                timeout=config.LLM_TIMEOUT_SECONDS,
            )
        else:
            raise ValueError(
                f"不支持的向量存储提供方：{config.VECTOR_STORE_PROVIDER}"
            )
        self.collection_name = config.QDRANT_TEXT_COLLECTION

    def ensure_collection(self) -> None:
        """确保文本集合存在且维度配置正确。

        Raises:
            ValueError: 已有集合向量维度与当前配置不一致。
            RetryableKnowledgeError: Qdrant 暂时不可访问。
        """
        from qdrant_client.models import Distance, VectorParams

        try:
            if not self._client.collection_exists(self.collection_name):
                self._client.create_collection(
                    collection_name=self.collection_name,
                    vectors_config=VectorParams(
                        size=config.EMBEDDING_DIMENSIONS,
                        distance=Distance.COSINE,
                    ),
                    on_disk_payload=config.VECTOR_STORE_PROVIDER != "memory",
                )
                return
            info = self._client.get_collection(self.collection_name)
        except Exception as exc:  # qdrant-client 暴露多种 HTTP/gRPC 异常
            raise RetryableKnowledgeError("Qdrant 暂时不可用") from exc

        vectors = info.config.params.vectors
        size = getattr(vectors, "size", None)
        if size is not None and size != config.EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"Qdrant collection 维度为 {size}，配置要求 "
                f"{config.EMBEDDING_DIMENSIONS}，必须新建 collection"
            )

    def upsert(self, points: list[VectorPoint]) -> None:
        """幂等写入切片向量。

        Args:
            points: 使用稳定 UUID 的向量点。

        Returns:
            None
        """
        if not points:
            return
        from qdrant_client.models import PointStruct

        self.ensure_collection()
        payload = [
            PointStruct(id=str(point.id), vector=point.vector, payload=point.payload)
            for point in points
        ]
        try:
            self._client.upsert(
                collection_name=self.collection_name,
                points=payload,
                wait=True,
            )
        except Exception as exc:
            raise RetryableKnowledgeError("Qdrant 写入失败") from exc

    def delete_document(self, document_id: uuid.UUID) -> None:
        """按文档 ID 删除所有向量点。"""
        from qdrant_client.models import (
            FieldCondition,
            Filter,
            FilterSelector,
            MatchValue,
        )

        self.ensure_collection()
        query_filter = Filter(
            must=[
                FieldCondition(
                    key="document_id", match=MatchValue(value=str(document_id))
                )
            ]
        )
        try:
            self._client.delete(
                collection_name=self.collection_name,
                points_selector=FilterSelector(filter=query_filter),
                wait=True,
            )
        except Exception as exc:
            raise RetryableKnowledgeError("Qdrant 删除失败") from exc

    def delete_document_version(
        self,
        document_id: uuid.UUID,
        index_version: str,
    ) -> None:
        """删除指定文档和索引版本的向量点。

        Args:
            document_id: 文档 UUID。
            index_version: 要清理的索引版本。

        Returns:
            None
        """
        from qdrant_client.models import (
            FieldCondition,
            Filter,
            FilterSelector,
            MatchValue,
        )

        self.ensure_collection()
        query_filter = Filter(
            must=[
                FieldCondition(
                    key="document_id", match=MatchValue(value=str(document_id))
                ),
                FieldCondition(
                    key="index_version", match=MatchValue(value=index_version)
                ),
            ]
        )
        try:
            self._client.delete(
                collection_name=self.collection_name,
                points_selector=FilterSelector(filter=query_filter),
                wait=True,
            )
        except Exception as exc:
            raise RetryableKnowledgeError("Qdrant 版本清理失败") from exc

    def count_document(self, document_id: uuid.UUID, index_version: str) -> int:
        """统计指定文档版本的向量数量。"""
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        self.ensure_collection()
        query_filter = Filter(
            must=[
                FieldCondition(
                    key="document_id", match=MatchValue(value=str(document_id))
                ),
                FieldCondition(
                    key="index_version", match=MatchValue(value=index_version)
                ),
            ]
        )
        try:
            return int(
                self._client.count(
                    collection_name=self.collection_name,
                    count_filter=query_filter,
                    exact=True,
                ).count
            )
        except Exception as exc:
            raise RetryableKnowledgeError("Qdrant 数量校验失败") from exc

    def search(
        self,
        vector: list[float],
        *,
        owner_key: str,
        index_version: str,
        limit: int,
        corpus_types: list[str] | None = None,
    ) -> list[VectorSearchHit]:
        """检索当前发布版本的候选切片。

        Args:
            vector: 查询向量。
            owner_key: 当前用户标识。
            index_version: 当前索引版本。
            limit: 候选数量。
            corpus_types: 可选语料类型过滤。

        Returns:
            list[VectorSearchHit]: 按相似度降序的命中。
        """
        from qdrant_client.models import (
            FieldCondition,
            Filter,
            MatchAny,
            MatchValue,
        )

        self.ensure_collection()
        conditions = [
            FieldCondition(
                key="owner_key", match=MatchValue(value=owner_key)
            ),
            FieldCondition(
                key="index_version", match=MatchValue(value=index_version)
            )
        ]
        if corpus_types:
            conditions.append(
                FieldCondition(key="corpus_type", match=MatchAny(any=corpus_types))
            )
        try:
            result = self._client.query_points(
                collection_name=self.collection_name,
                query=vector,
                query_filter=Filter(must=conditions),
                limit=limit,
                with_payload=True,
                with_vectors=False,
            )
        except Exception as exc:
            raise RetryableKnowledgeError("Qdrant 检索失败") from exc

        hits: list[VectorSearchHit] = []
        for point in result.points:
            payload = dict(point.payload or {})
            try:
                chunk_id = uuid.UUID(str(payload.get("chunk_id") or point.id))
                document_id = uuid.UUID(str(payload["document_id"]))
            except (KeyError, ValueError):
                continue
            hits.append(
                VectorSearchHit(
                    chunk_id=chunk_id,
                    document_id=document_id,
                    score=float(point.score),
                    payload=payload,
                )
            )
        return hits


@lru_cache(maxsize=1)
def get_vector_store() -> QdrantVectorStore:
    """返回进程内复用的 Qdrant 适配器。"""
    return QdrantVectorStore()
