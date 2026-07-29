"""知识库持久化任务的创建与领取。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app import config
from app.models import KnowledgeIngestJob

_UNFINISHED_STATUSES = ("pending", "running", "retry")


def enqueue_job(
    db: Session,
    *,
    document_id: uuid.UUID,
    job_type: str,
    target_index_version: str | None = None,
) -> KnowledgeIngestJob:
    """创建幂等知识库任务。

    Args:
        db: SQLAlchemy 会话。
        document_id: 目标文档 ID。
        job_type: ingest/reindex/delete。
        target_index_version: 目标索引版本，默认使用当前配置。

    Returns:
        KnowledgeIngestJob: 已存在的未完成任务或新任务。
    """
    version = target_index_version or config.RAG_INDEX_VERSION
    existing = db.scalar(
        select(KnowledgeIngestJob).where(
            KnowledgeIngestJob.document_id == document_id,
            KnowledgeIngestJob.job_type == job_type,
            KnowledgeIngestJob.target_index_version == version,
            KnowledgeIngestJob.status.in_(_UNFINISHED_STATUSES),
        )
    )
    if existing is not None:
        return existing
    job = KnowledgeIngestJob(
        document_id=document_id,
        job_type=job_type,
        target_index_version=version,
        status="pending",
        max_attempts=config.KNOWLEDGE_WORKER_MAX_ATTEMPTS,
    )
    db.add(job)
    db.flush()
    return job


def next_job_id(db: Session, worker_id: str) -> uuid.UUID | None:
    """领取下一条到期任务。

    PostgreSQL 使用行锁和 skip locked 支持多 Worker；SQLite 兼容模式仅用于
    单进程测试，不承诺并发领取。

    Args:
        db: SQLAlchemy 会话。
        worker_id: Worker 实例标识。

    Returns:
        uuid.UUID | None: 已领取任务 ID，无待处理任务时为空。
    """
    now = datetime.now(timezone.utc)
    stale_before = now - timedelta(
        seconds=max(90, config.KNOWLEDGE_WORKER_HEARTBEAT_SECONDS * 3)
    )
    db.execute(
        update(KnowledgeIngestJob)
        .where(
            KnowledgeIngestJob.status == "running",
            or_(
                KnowledgeIngestJob.heartbeat_at < stale_before,
                KnowledgeIngestJob.heartbeat_at.is_(None),
            ),
        )
        .values(
            status="retry",
            worker_id=None,
            locked_at=None,
            run_after=now,
            error_code="WORKER_HEARTBEAT_TIMEOUT",
            error="Worker 心跳超时，任务已重新入队",
        )
    )
    db.commit()
    statement = (
        select(KnowledgeIngestJob)
        .where(
            KnowledgeIngestJob.status.in_(("pending", "retry")),
            KnowledgeIngestJob.run_after <= now,
        )
        .order_by(KnowledgeIngestJob.created_at)
        .limit(1)
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        statement = statement.with_for_update(skip_locked=True)
    job = db.scalar(statement)
    if job is None:
        return None
    job.status = "running"
    job.worker_id = worker_id
    job.locked_at = now
    job.heartbeat_at = now
    job.started_at = job.started_at or now
    job.attempt += 1
    db.commit()
    return job.id
