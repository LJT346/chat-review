"""知识库 API：上传、清洗状态、切片查看、重试、重建索引与删除。"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import config, schemas
from app.db import get_db
from app.knowledge.ingestion import process_job
from app.knowledge.repositories import enqueue_job
from app.knowledge.retrieval import search_results
from app.models import (
    KnowledgeChunk,
    KnowledgeCleaningRun,
    KnowledgeDocument,
)
from app.user_context import require_user

router = APIRouter(prefix="/api", tags=["corpus"])

_ALLOWED_EXTS = {"txt", "csv", "docx", "xls", "xlsx"}
_READ_SIZE = 1024 * 1024
_ZIP_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_XLS_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _schedule(
    background: BackgroundTasks,
    job_id: uuid.UUID,
) -> None:
    """在本地兼容模式内联消费任务，生产由独立 Worker 消费。"""
    if config.KNOWLEDGE_INLINE_JOBS:
        background.add_task(process_job, job_id)


def _validate_signature(ext: str, first_bytes: bytes) -> None:
    """校验基础文件签名，避免只信任扩展名。

    Args:
        ext: 已校验的文件扩展名。
        first_bytes: 文件开头字节。

    Returns:
        None

    Raises:
        HTTPException: 文件签名与扩展名明显冲突。
    """
    if ext in {"docx", "xlsx"} and not first_bytes.startswith(_ZIP_SIGNATURES):
        raise HTTPException(status_code=422, detail=f"{ext.upper()} 文件签名无效")
    if ext == "xls" and not first_bytes.startswith(_XLS_SIGNATURE):
        raise HTTPException(status_code=422, detail="XLS 文件签名无效")
    if ext in {"txt", "csv"} and b"\x00" in first_bytes:
        raise HTTPException(status_code=422, detail="文本文件包含非法二进制内容")


async def _store_upload(file: UploadFile, ext: str) -> tuple[str, int, str]:
    """流式保存上传文件并计算哈希。

    Args:
        file: FastAPI 上传对象。
        ext: 已校验扩展名。

    Returns:
        tuple[str, int, str]: 存储文件名、字节数和 SHA-256。
    """
    stored_name = f"{uuid.uuid4().hex}.{ext}"
    stored_path = config.CORPUS_DIR / stored_name
    digest = hashlib.sha256()
    size = 0
    first_bytes = b""
    try:
        with stored_path.open("wb") as output:
            while True:
                chunk = await file.read(_READ_SIZE)
                if not chunk:
                    break
                if not first_bytes:
                    first_bytes = chunk[:4096]
                    _validate_signature(ext, first_bytes)
                size += len(chunk)
                if size > config.CORPUS_MAX_FILE_SIZE:
                    raise HTTPException(status_code=422, detail="文件超过 50 MB 上限")
                digest.update(chunk)
                output.write(chunk)
        if size == 0:
            raise HTTPException(status_code=422, detail="文件内容为空")
        return stored_name, size, digest.hexdigest()
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise


@router.post("/corpus", response_model=schemas.CorpusDocOut, status_code=202)
async def upload_corpus(
    file: UploadFile,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> KnowledgeDocument:
    """上传知识库文件并创建持久化清洗任务。

    Args:
        file: TXT、CSV、DOCX、XLS 或 XLSX 文件。
        background: 本地兼容模式后台执行器。
        db: 数据库会话。
        user_key: 当前用户空间标识。

    Returns:
        KnowledgeDocument: 新建文档，初始状态为 uploaded。

    Raises:
        HTTPException: 格式、大小、签名或重复文件校验失败。
    """
    filename = Path(file.filename or "unnamed").name[:300]
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in _ALLOWED_EXTS:
        raise HTTPException(
            status_code=422,
            detail=f"仅支持 {'/'.join(sorted(_ALLOWED_EXTS))} 格式",
        )
    stored_name, size, sha256 = await _store_upload(file, ext)
    duplicate = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.sha256 == sha256,
            KnowledgeDocument.owner_key == user_key,
            KnowledgeDocument.deleted_at.is_(None),
        )
    )
    if duplicate is not None:
        (config.CORPUS_DIR / stored_name).unlink(missing_ok=True)
        raise HTTPException(
            status_code=409,
            detail=f"相同文件已上传：{duplicate.filename}（文档 ID {duplicate.id}）",
        )

    document = KnowledgeDocument(
        owner_key=user_key,
        filename=filename,
        storage_uri=stored_name,
        fmt=ext,
        mime_type=file.content_type,
        size_bytes=size,
        sha256=sha256,
        status="uploaded",
        progress=0,
    )
    try:
        db.add(document)
        db.flush()
        job = enqueue_job(
            db,
            document_id=document.id,
            job_type="ingest",
        )
        db.commit()
        db.refresh(document)
    except IntegrityError as exc:
        db.rollback()
        (config.CORPUS_DIR / stored_name).unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail="相同文件已上传") from exc
    except Exception:
        db.rollback()
        (config.CORPUS_DIR / stored_name).unlink(missing_ok=True)
        raise
    _schedule(background, job.id)
    return document


@router.get("/corpus", response_model=list[schemas.CorpusDocOut])
def list_corpus(
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> list[KnowledgeDocument]:
    """返回未删除知识库文档，按上传时间倒序。"""
    return list(
        db.scalars(
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.owner_key == user_key,
                KnowledgeDocument.deleted_at.is_(None),
            )
            .order_by(KnowledgeDocument.created_at.desc())
        )
    )


@router.get("/corpus/{doc_id}", response_model=schemas.CorpusDetailOut)
def get_corpus(
    doc_id: uuid.UUID,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> schemas.CorpusDetailOut:
    """返回知识库文档和最近一次清洗报告。"""
    document = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == doc_id,
            KnowledgeDocument.owner_key == user_key,
        )
    )
    if document is None or document.deleted_at is not None:
        raise HTTPException(status_code=404, detail="文档不存在")
    report = db.scalar(
        select(KnowledgeCleaningRun)
        .where(KnowledgeCleaningRun.document_id == doc_id)
        .order_by(KnowledgeCleaningRun.created_at.desc())
        .limit(1)
    )
    base = schemas.CorpusDocOut.model_validate(document).model_dump()
    return schemas.CorpusDetailOut(**base, cleaning_report=report)


@router.get("/corpus/{doc_id}/chunks", response_model=list[schemas.CorpusChunkOut])
def list_corpus_chunks(
    doc_id: uuid.UUID,
    offset: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> list[KnowledgeChunk]:
    """分页返回当前发布版本的清洗切片。"""
    if offset < 0 or limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="offset/limit 参数超出范围")
    document = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == doc_id,
            KnowledgeDocument.owner_key == user_key,
        )
    )
    if document is None or document.deleted_at is not None:
        raise HTTPException(status_code=404, detail="文档不存在")
    if not document.index_version:
        return []
    return list(
        db.scalars(
            select(KnowledgeChunk)
            .where(
                KnowledgeChunk.document_id == doc_id,
                KnowledgeChunk.index_version == document.index_version,
            )
            .order_by(KnowledgeChunk.chunk_no)
            .offset(offset)
            .limit(limit)
        )
    )


@router.post("/corpus/{doc_id}/retry", response_model=schemas.CorpusDocOut, status_code=202)
def retry_corpus(
    doc_id: uuid.UUID,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> KnowledgeDocument:
    """重试失败的知识库文档。"""
    document = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == doc_id,
            KnowledgeDocument.owner_key == user_key,
        )
    )
    if document is None or document.deleted_at is not None:
        raise HTTPException(status_code=404, detail="文档不存在")
    if document.status != "failed":
        raise HTTPException(status_code=409, detail="仅失败文档可以重试")
    document.status = "uploaded"
    document.progress = 0
    document.current_stage = None
    document.error = None
    document.error_code = None
    job = enqueue_job(db, document_id=document.id, job_type="ingest")
    db.commit()
    db.refresh(document)
    _schedule(background, job.id)
    return document


@router.post("/corpus/{doc_id}/reindex", response_model=schemas.CorpusDocOut, status_code=202)
def reindex_corpus(
    doc_id: uuid.UUID,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> KnowledgeDocument:
    """使用当前清洗规则与 Embedding 模型重新索引。"""
    document = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == doc_id,
            KnowledgeDocument.owner_key == user_key,
        )
    )
    if document is None or document.deleted_at is not None:
        raise HTTPException(status_code=404, detail="文档不存在")
    if document.status not in {"ready", "failed"}:
        raise HTTPException(status_code=409, detail="当前状态不能重新索引")
    document.status = "reindexing" if document.index_version else "uploaded"
    document.progress = 0
    document.current_stage = None
    document.error = None
    document.error_code = None
    job = enqueue_job(db, document_id=document.id, job_type="reindex")
    db.commit()
    db.refresh(document)
    _schedule(background, job.id)
    return document


@router.delete("/corpus/{doc_id}")
def delete_corpus(
    doc_id: uuid.UUID,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> dict[str, bool]:
    """异步删除知识库文档、切片、原文件和 Qdrant 向量。"""
    document = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == doc_id,
            KnowledgeDocument.owner_key == user_key,
        )
    )
    if document is None or document.deleted_at is not None:
        raise HTTPException(status_code=404, detail="文档不存在")
    if document.status in {"uploaded", "processing", "reindexing", "deleting"}:
        raise HTTPException(status_code=409, detail="文档正在处理中，请完成后再删除")
    document.status = "deleting"
    document.current_stage = None
    document.progress = 0
    job = enqueue_job(db, document_id=document.id, job_type="delete")
    db.commit()
    _schedule(background, job.id)
    return {"ok": True}


@router.post(
    "/knowledge/search",
    response_model=list[schemas.KnowledgeSearchResultOut],
)
def search_knowledge(
    payload: schemas.KnowledgeSearchIn,
    user_key: str = Depends(require_user),
) -> list[schemas.KnowledgeSearchResultOut]:
    """检索当前已发布知识切片，供内部调试和召回评估使用。

    Args:
        payload: 查询文本、结果数和可选语料类型。

    Returns:
        list[schemas.KnowledgeSearchResultOut]: 带文档与切片来源的检索结果。
    """
    try:
        results = search_results(
            payload.query,
            owner_key=user_key,
            top_k=payload.top_k,
            corpus_types=payload.corpus_types,
        )
    except Exception as exc:
        print(
            f"[knowledge/search] failed owner={user_key!r} err={exc!r}",
            flush=True,
        )
        raise HTTPException(status_code=500, detail=f"知识库检索失败：{exc}") from exc
    print(
        f"[knowledge/search] owner={user_key!r} hits={len(results)} "
        f"query={payload.query[:80]!r}",
        flush=True,
    )
    return [
        schemas.KnowledgeSearchResultOut(
            chunk_id=result.chunk_id,
            document_id=result.document_id,
            content=result.content,
            score=result.score,
            corpus_type=result.corpus_type,
            metadata=result.metadata,
        )
        for result in results
    ]
