"""轻量用户会话 API。"""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app import schemas
from app.db import get_db
from app.user_context import (
    USER_COOKIE_NAME,
    encode_user_cookie,
    ensure_user,
    normalize_user_key,
)

router = APIRouter(prefix="/api", tags=["users"])


@router.post("/user-session", response_model=schemas.UserSessionOut)
def create_user_session(
    body: schemas.UserSessionIn,
    response: Response,
    db: Session = Depends(get_db),
) -> schemas.UserSessionOut:
    """登记用户并写入长期同站 Cookie。"""
    try:
        user_key = normalize_user_key(body.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    claimed = ensure_user(db, user_key)
    response.set_cookie(
        USER_COOKIE_NAME,
        encode_user_cookie(user_key),
        max_age=60 * 60 * 24 * 365 * 5,
        httponly=True,
        samesite="lax",
    )
    return schemas.UserSessionOut(
        user_id=user_key,
        claimed_legacy_data=claimed,
    )
