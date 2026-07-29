"""知识库解析、清洗、切片、向量化和索引发布编排。"""

from __future__ import annotations

import socket
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app import config
from app.db import SessionLocal
from app.knowledge.chunkers import chunk_units
from app.knowledge.cleaners import clean_document
from app.knowledge.embeddings import embed_documents
from app.knowledge.exceptions import KnowledgeError, RetryableKnowledgeError
from app.knowledge.parsers import parse_document
from app.knowledge.repositories.jobs import next_job_id
from app.knowledge.vectorstores.qdrant import VectorPoint, get_vector_store
from app.models import (
    KnowledgeChunk,
    KnowledgeCleaningRun,
    KnowledgeDocument,
    KnowledgeIndexOutbox,
    KnowledgeIngestJob,
)

PARSER_VERSION = "parser-v2"
CLEANING_VERSION = "clean-v2"
CHUNKING_VERSION = "chunk-v2"


def _now() -> datetime:
    """返回带时区的 UTC 当前时间。"""
    return datetime.now(timezone.utc)


def _safe_error(exc: Exception) -> str:
    """生成不包含原文和密钥的错误摘要。"""
    message = str(exc)
    for secret in (config.DASHSCOPE_API_KEY, config.EMBEDDING_API_KEY):
        if secret:
            message = message.replace(secret, "[API_KEY]")
    return message[:1000] or exc.__class__.__name__


def _document_path(
    document: KnowledgeDocument,
    *,
    require_exists: bool = True,
) -> Path:
    """解析并校验本地知识库文件路径。"""
    relative = Path(document.storage_uri)
    if relative.is_absolute() or relative.name != document.storage_uri:
        raise ValueError("当前版本只支持知识库本地安全相对路径")
    path = (config.CORPUS_DIR / relative).resolve()
    root = config.CORPUS_DIR.resolve()
    if root not in path.parents:
        raise ValueError("知识库文件路径非法")
    if require_exists and not path.is_file():
        raise ValueError("知识库原文件不存在")
    return path


def _update_stage(
    db: Session,
    job: KnowledgeIngestJob,
    document: KnowledgeDocument,
    stage: str,
    progress: int,
) -> None:
    """更新任务与文档阶段并提交，便于前端实时查看。"""
    now = _now()
    job.current_stage = stage
    job.progress = progress
    job.heartbeat_at = now
    document.current_stage = stage
    document.progress = progress
    document.updated_at = now
    db.commit()


def _claim_job(db: Session, job_id: uuid.UUID, worker_id: str) -> KnowledgeIngestJob | None:
    """按 ID 领取任务，兼容内联执行和独立 Worker。"""
    statement = select(KnowledgeIngestJob).where(KnowledgeIngestJob.id == job_id)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        statement = statement.with_for_update(skip_locked=True)
    job = db.scalar(statement)
    if job is None or job.status in {"done", "failed"}:
        return None
    now = _now()
    if job.status in {"pending", "retry"}:
        job.status = "running"
        job.attempt += 1
        job.started_at = job.started_at or now
    job.worker_id = worker_id
    job.locked_at = job.locked_at or now
    job.heartbeat_at = now
    db.commit()
    return job


def _persist_chunks(
    db: Session,
    document: KnowledgeDocument,
    job: KnowledgeIngestJob,
    chunks_data: list,
    stats,
) -> list[KnowledgeChunk]:
    """持久化目标版本切片和清洗报告。"""
    version = job.target_index_version
    db.execute(
        delete(KnowledgeChunk).where(
            KnowledgeChunk.document_id == document.id,
            KnowledgeChunk.index_version == version,
        )
    )
    db.execute(
        delete(KnowledgeCleaningRun).where(KnowledgeCleaningRun.job_id == job.id)
    )

    ids = [
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"kb:{document.id}:{version}:{index}:{chunk.content_hash}",
        )
        for index, chunk in enumerate(chunks_data, start=1)
    ]
    models: list[KnowledgeChunk] = []
    for index, chunk in enumerate(chunks_data, start=1):
        duplicate_id = (
            ids[chunk.duplicate_of_index]
            if chunk.duplicate_of_index is not None
            else None
        )
        models.append(
            KnowledgeChunk(
                id=ids[index - 1],
                document_id=document.id,
                chunk_no=index,
                corpus_type=chunk.corpus_type,
                content=chunk.content,
                embedding_text=chunk.embedding_text,
                token_count=chunk.token_count,
                content_hash=chunk.content_hash,
                source_locator=chunk.source_locator,
                chunk_metadata=chunk.metadata,
                duplicate_of_chunk_id=duplicate_id,
                is_canonical=chunk.is_canonical,
                index_version=version,
            )
        )
    db.add_all(models)
    db.add(
        KnowledgeCleaningRun(
            document_id=document.id,
            job_id=job.id,
            parser_version=PARSER_VERSION,
            cleaning_version=CLEANING_VERSION,
            chunking_version=CHUNKING_VERSION,
            input_units=stats.input_units,
            output_units=stats.output_units,
            chunk_count=len(models),
            filtered_count=stats.filtered_count,
            duplicate_count=stats.duplicate_count
            + sum(not chunk.is_canonical for chunk in chunks_data),
            redaction_stats=stats.redaction_stats,
            filter_stats=stats.filter_stats,
            warnings=stats.warnings,
        )
    )
    db.commit()
    return models


def _index_chunks(
    db: Session,
    document: KnowledgeDocument,
    job: KnowledgeIngestJob,
    chunks: list[KnowledgeChunk],
) -> None:
    """向量化主切片、写入 Qdrant 并校验数量。"""
    store = get_vector_store()
    version = job.target_index_version
    canonical = [chunk for chunk in chunks if chunk.is_canonical]
    store.delete_document_version(document.id, version)
    outbox = KnowledgeIndexOutbox(
        operation="upsert",
        document_id=document.id,
        index_version=version,
        status="running",
        attempt=1,
    )
    db.add(outbox)
    db.commit()

    total = len(canonical)
    batch_size = max(1, config.EMBEDDING_BATCH_SIZE)
    for start in range(0, total, batch_size):
        batch = canonical[start : start + batch_size]
        vectors = embed_documents([chunk.embedding_text for chunk in batch])
        points = [
            VectorPoint(
                id=chunk.id,
                vector=vector,
                payload={
                    "owner_key": document.owner_key,
                    "document_id": str(document.id),
                    "chunk_id": str(chunk.id),
                    "corpus_type": chunk.corpus_type,
                    "file_type": document.fmt,
                    "index_version": version,
                    "status": "active",
                    **dict(chunk.chunk_metadata or {}),
                },
            )
            for chunk, vector in zip(batch, vectors, strict=True)
        ]
        store.upsert(points)
        synced_at = _now()
        for chunk in batch:
            chunk.qdrant_synced_at = synced_at
        progress = 60 + int(30 * min(start + len(batch), total) / max(total, 1))
        _update_stage(db, job, document, "index", progress)

    actual = store.count_document(document.id, version)
    if actual != total:
        raise RetryableKnowledgeError(
            f"Qdrant 数量校验失败：期望 {total}，实际 {actual}"
        )
    outbox.status = "done"
    outbox.finished_at = _now()
    db.commit()


def _run_ingest(
    db: Session,
    job: KnowledgeIngestJob,
    document: KnowledgeDocument,
) -> None:
    """执行 ingest/reindex 清洗索引任务。"""
    previous_version = document.index_version
    document.status = "reindexing" if previous_version else "processing"
    document.error = None
    document.error_code = None
    _update_stage(db, job, document, "validate", 5)
    path = _document_path(document)

    _update_stage(db, job, document, "parse", 15)
    parsed = parse_document(path, document.fmt)
    _update_stage(db, job, document, "clean", 30)
    units, stats = clean_document(parsed)
    _update_stage(db, job, document, "chunk", 45)
    chunks_data = chunk_units(units, path)
    _update_stage(db, job, document, "persist", 55)
    chunks = _persist_chunks(db, document, job, chunks_data, stats)
    _update_stage(db, job, document, "embed", 60)
    _index_chunks(db, document, job, chunks)

    _update_stage(db, job, document, "publish", 95)
    canonical = [chunk for chunk in chunks if chunk.is_canonical]
    document.status = "ready"
    document.current_stage = None
    document.progress = 100
    document.parser_version = PARSER_VERSION
    document.cleaning_version = CLEANING_VERSION
    document.chunking_version = CHUNKING_VERSION
    document.index_version = job.target_index_version
    document.embedding_model = config.EMBEDDING_MODEL
    document.embedding_dimensions = config.EMBEDDING_DIMENSIONS
    document.chunk_count = len(canonical)
    document.token_count = sum(chunk.token_count for chunk in canonical)
    document.error = None
    document.error_code = None
    job.status = "done"
    job.current_stage = None
    job.progress = 100
    job.finished_at = _now()
    publish_event = KnowledgeIndexOutbox(
        operation="publish",
        document_id=document.id,
        index_version=job.target_index_version,
        status="done",
        attempt=1,
        finished_at=_now(),
    )
    db.add(publish_event)
    db.commit()

    if previous_version and previous_version != job.target_index_version:
        get_vector_store().delete_document_version(document.id, previous_version)
        db.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.document_id == document.id,
                KnowledgeChunk.index_version == previous_version,
            )
        )
        db.commit()


def _run_delete(
    db: Session,
    job: KnowledgeIngestJob,
    document: KnowledgeDocument,
) -> None:
    """执行文档软删除和向量清理。"""
    document.status = "deleting"
    _update_stage(db, job, document, "index", 40)
    event = KnowledgeIndexOutbox(
        operation="delete",
        document_id=document.id,
        index_version=document.index_version or job.target_index_version,
        status="running",
        attempt=1,
    )
    db.add(event)
    db.commit()
    get_vector_store().delete_document(document.id)
    path = _document_path(document, require_exists=False)
    path.unlink(missing_ok=True)
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id))
    document.status = "deleted"
    document.current_stage = None
    document.progress = 100
    document.deleted_at = _now()
    document.chunk_count = 0
    document.token_count = 0
    job.status = "done"
    job.current_stage = None
    job.progress = 100
    job.finished_at = _now()
    event.status = "done"
    event.finished_at = _now()
    db.commit()


def _mark_failure(
    db: Session,
    job: KnowledgeIngestJob,
    document: KnowledgeDocument,
    exc: Exception,
) -> None:
    """根据异常类型设置重试或最终失败状态。"""
    retryable = isinstance(exc, RetryableKnowledgeError)
    error_code = exc.code if isinstance(exc, KnowledgeError) else "PROCESSING_ERROR"
    error = _safe_error(exc)
    db.execute(
        update(KnowledgeIndexOutbox)
        .where(
            KnowledgeIndexOutbox.document_id == document.id,
            KnowledgeIndexOutbox.index_version == job.target_index_version,
            KnowledgeIndexOutbox.status == "running",
        )
        .values(status="failed", error=error, finished_at=_now())
    )
    job.error_code = error_code
    job.error = error
    document.error_code = error_code
    document.error = error
    document.current_stage = job.current_stage or document.current_stage
    if retryable and job.attempt < job.max_attempts:
        delay_seconds = min(300, 5 * (2 ** max(job.attempt - 1, 0)))
        job.status = "retry"
        job.run_after = _now() + timedelta(seconds=delay_seconds)
        document.status = "reindexing" if document.index_version else "processing"
    else:
        job.status = "failed"
        job.finished_at = _now()
        document.status = "ready" if document.index_version else "failed"
    db.commit()


def process_job(job_id: uuid.UUID | str, worker_id: str | None = None) -> None:
    """执行指定知识库任务并持久化状态。

    Args:
        job_id: 任务 UUID 或字符串。
        worker_id: Worker 标识，内联模式自动生成。

    Returns:
        None
    """
    resolved_id = job_id if isinstance(job_id, uuid.UUID) else uuid.UUID(str(job_id))
    identity = worker_id or f"inline:{socket.gethostname()}:{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        job = _claim_job(db, resolved_id, identity)
        if job is None:
            return
        document = db.get(KnowledgeDocument, job.document_id)
        if document is None:
            job.status = "failed"
            job.error_code = "DOCUMENT_NOT_FOUND"
            job.error = "知识库文档不存在"
            job.finished_at = _now()
            db.commit()
            return
        try:
            if job.job_type == "delete":
                _run_delete(db, job, document)
            else:
                _run_ingest(db, job, document)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            job = db.get(KnowledgeIngestJob, resolved_id)
            document = db.get(KnowledgeDocument, job.document_id) if job else None
            if job is not None and document is not None:
                _mark_failure(db, job, document, exc)
    finally:
        db.close()


def process_next_job(worker_id: str) -> bool:
    """领取并执行一条到期任务。

    Args:
        worker_id: Worker 唯一标识。

    Returns:
        bool: 执行了任务时为 True，无任务时为 False。
    """
    db = SessionLocal()
    try:
        job_id = next_job_id(db, worker_id)
    finally:
        db.close()
    if job_id is None:
        return False
    process_job(job_id, worker_id)
    return True
