"""快捷消息话术库 API。"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import schemas
from app.db import get_db
from app.models import QuickReply
from app.user_context import require_user

router = APIRouter(prefix="/api/quick-replies", tags=["quick-replies"])


@router.get("", response_model=list[schemas.QuickReplyOut])
def list_quick_replies(
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> list[QuickReply]:
    """按创建时间倒序返回全局快捷消息。"""
    return list(
        db.scalars(
            select(QuickReply)
            .where(QuickReply.owner_key == user_key)
            .order_by(QuickReply.created_at.desc())
        )
    )


@router.post("", response_model=schemas.QuickReplyOut, status_code=status.HTTP_201_CREATED)
def create_quick_reply(
    body: schemas.QuickReplyIn,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> QuickReply:
    """新增一条可复用快捷消息。"""
    reply = QuickReply(owner_key=user_key, content=body.content)
    db.add(reply)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="相同快捷消息已存在") from exc
    db.refresh(reply)
    return reply


@router.post("/bulk", response_model=schemas.QuickReplyBulkOut)
def create_quick_replies_bulk(
    body: schemas.QuickReplyBulkIn,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> schemas.QuickReplyBulkOut:
    """批量新增快捷消息，自动跳过库中已存在的内容。"""
    existing = set(
        db.scalars(
            select(QuickReply.content).where(
                QuickReply.owner_key == user_key,
                QuickReply.content.in_(body.contents),
            )
        )
    )
    replies = [
        QuickReply(owner_key=user_key, content=content)
        for content in body.contents
        if content not in existing
    ]
    db.add_all(replies)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="批量保存时检测到重复快捷消息，请重试") from exc
    for reply in replies:
        db.refresh(reply)
    return schemas.QuickReplyBulkOut(
        created=[schemas.QuickReplyOut.model_validate(reply) for reply in replies],
        skipped_count=len(body.contents) - len(replies),
    )


@router.delete("/{reply_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_quick_reply(
    reply_id: int,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> None:
    """删除一条快捷消息，不影响已经插入的聊天消息。"""
    reply = db.scalar(
        select(QuickReply).where(
            QuickReply.id == reply_id,
            QuickReply.owner_key == user_key,
        )
    )
    if reply is None:
        raise HTTPException(status_code=404, detail="快捷消息不存在")
    db.delete(reply)
    db.commit()
