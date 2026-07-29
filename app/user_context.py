"""轻量用户标识、请求上下文与旧数据归属迁移。"""

from __future__ import annotations

import re
from urllib.parse import quote, unquote

from fastapi import Cookie, Depends, Header, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    AppUser,
    Asset,
    CorpusDoc,
    Dialogue,
    ExportRecord,
    KnowledgeDocument,
    QuickReply,
)

USER_COOKIE_NAME = "chat_user_id"
LEGACY_OWNER_KEY = "__legacy__"
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
_OWNED_MODELS = (
    Dialogue,
    Asset,
    QuickReply,
    CorpusDoc,
    KnowledgeDocument,
    ExportRecord,
)


def normalize_user_key(value: str) -> str:
    """清理并校验用户输入的唯一标识。"""
    normalized = value.strip()
    if not normalized:
        raise ValueError("用户标识不能为空")
    if len(normalized) > 80:
        raise ValueError("用户标识不能超过 80 个字符")
    if _CONTROL_CHARACTERS.search(normalized):
        raise ValueError("用户标识不能包含控制字符")
    if normalized == LEGACY_OWNER_KEY:
        raise ValueError("该用户标识为系统保留值")
    return normalized


def encode_user_cookie(user_key: str) -> str:
    """编码 Cookie 值，使中文标识可安全写入响应头。"""
    return quote(user_key, safe="")


def require_user(
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    chat_user_id: str | None = Cookie(default=None, alias=USER_COOKIE_NAME),
) -> str:
    """从请求头或 Cookie 解析当前用户；请求头优先。"""
    raw = unquote(x_user_id if x_user_id is not None else (chat_user_id or ""))
    try:
        return normalize_user_key(raw)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def ensure_user(db: Session, user_key: str) -> bool:
    """登记用户；首位用户会接管升级前的历史数据。"""
    existing = db.get(AppUser, user_key)
    if existing is not None:
        return False

    is_first_user = db.scalar(select(AppUser.key).limit(1)) is None
    db.add(AppUser(key=user_key))
    if is_first_user:
        for model in _OWNED_MODELS:
            db.execute(
                update(model)
                .where(model.owner_key == LEGACY_OWNER_KEY)
                .values(owner_key=user_key)
            )
    db.commit()
    return is_first_user


def assert_owned_asset_urls(
    db: Session,
    user_key: str,
    urls: list[str | None],
) -> None:
    """确保业务数据引用的每个素材都属于当前用户。"""
    filenames = {
        url.removeprefix("/static/assets/")
        for url in urls
        if url and url.startswith("/static/assets/")
    }
    if not filenames:
        return
    owned = set(
        db.scalars(
            select(Asset.path).where(
                Asset.owner_key == user_key,
                Asset.path.in_(filenames),
            )
        )
    )
    if owned != filenames:
        raise HTTPException(status_code=422, detail="素材不存在或不属于当前用户")


def get_user_db(
    user_key: str = Depends(require_user),
    db: Session = Depends(get_db),
) -> tuple[str, Session]:
    """保留给需要同时解析用户与数据库的组合依赖。"""
    return user_key, db
