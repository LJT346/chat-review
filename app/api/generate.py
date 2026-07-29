"""AI 生成 API：提交对话方向、轮询生成状态。"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas
from app.db import get_db
from app.models import Dialogue, utcnow
from app.services.generator import run_generation
from app.user_context import require_user

router = APIRouter(prefix="/api", tags=["generate"])


@router.post("/generate", response_model=schemas.GenerateOut, status_code=202)
def submit_generate(
    body: schemas.GenerateIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> schemas.GenerateOut:
    """提交对话方向，创建对话并在后台执行 AI 生成。

    Args:
        body: 生成请求体（方向、界面类型、条数、时间跨度等）。
        background: FastAPI 后台任务队列。
        db: 数据库会话（依赖注入）。

    Returns:
        GenerateOut: 已创建的对话 ID，前端据此轮询状态。
    """
    dialogue = Dialogue(
        owner_key=user_key,
        title=body.customer_name,
        self_name=body.self_name,
        ui_type=body.ui_type,
        device_id=body.device_id,
        direction=body.direction,
        gen_status="pending",
        updated_at=utcnow(),
    )
    db.add(dialogue)
    db.commit()
    db.refresh(dialogue)

    background.add_task(
        run_generation,
        dialogue_id=dialogue.id,
        direction=body.direction,
        message_count=body.message_count,
        time_span_minutes=body.time_span_minutes,
        start_at=body.start_at,
        customer_name=body.customer_name,
        self_name=body.self_name,
    )
    return schemas.GenerateOut(dialogue_id=dialogue.id)


@router.get("/generate/{dialogue_id}/status", response_model=schemas.GenerateStatusOut)
def generate_status(
    dialogue_id: int,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> schemas.GenerateStatusOut:
    """轮询生成进度。

    Args:
        dialogue_id: 对话 ID。
        db: 数据库会话（依赖注入）。

    Returns:
        GenerateStatusOut: 状态（pending/done/failed）、失败摘要与知识库命中情况。

    Raises:
        HTTPException: 404，对话不存在。
    """
    dialogue = db.scalar(
        select(Dialogue).where(
            Dialogue.id == dialogue_id,
            Dialogue.owner_key == user_key,
        )
    )
    if dialogue is None:
        raise HTTPException(status_code=404, detail="对话不存在")
    if dialogue.gen_status == "none":
        raise HTTPException(status_code=409, detail="该对话不是 AI 生成任务")
    # gen_error 在 done 时用于承载知识库提示（未命中 / 检索失败），不是任务失败
    rag_hit: bool | None = None
    rag_note: str | None = None
    if dialogue.gen_status == "done":
        note = (dialogue.gen_error or "").strip() or None
        rag_note = note
        rag_hit = note is None
    return schemas.GenerateStatusOut(
        status=dialogue.gen_status,
        error=dialogue.gen_error if dialogue.gen_status == "failed" else None,
        rag_hit=rag_hit,
        rag_note=rag_note,
    )
