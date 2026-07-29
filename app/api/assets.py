"""受管图片素材 API。

上传文件会经过魔数识别、完整解码、像素限制、EXIF 方向纠正和重新编码。数据库与
业务数据只保存本站 ``/static/assets`` 路径，不接受任意远程 URL。
"""

from __future__ import annotations

import hashlib
import io
import uuid
import warnings
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config, schemas
from app.db import get_db
from app.models import Asset, Dialogue, Message
from app.user_context import require_user

router = APIRouter(prefix="/api", tags=["assets"])
public_router = APIRouter(tags=["assets"])

_ALLOWED_KINDS = {"avatar", "message_image", "card_image", "logo", "sticker"}
_FORMAT_META: dict[str, tuple[str, str]] = {
    "PNG": ("png", "image/png"),
    "JPEG": ("jpg", "image/jpeg"),
    "WEBP": ("webp", "image/webp"),
}


@dataclass(frozen=True, slots=True)
class ProcessedImage:
    """完成安全规范化后的图片。"""

    content: bytes
    extension: str
    mime_type: str
    width: int
    height: int
    sha256: str


def _process_image(content: bytes) -> ProcessedImage:
    """完整解码并重新编码图片。

    Args:
        content: 上传文件二进制。

    Returns:
        ProcessedImage: 规范化图片和可信元数据。

    Raises:
        HTTPException: 图片格式、尺寸或内容不合法。
    """
    from PIL import Image, ImageOps, UnidentifiedImageError

    Image.MAX_IMAGE_PIXELS = config.ASSET_MAX_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as source:
                source_format = (source.format or "").upper()
                if source_format not in _FORMAT_META:
                    raise HTTPException(
                        status_code=422, detail="仅支持 PNG、JPEG、WebP 图片"
                    )
                source.load()
                normalized = ImageOps.exif_transpose(source).copy()
        width, height = normalized.size
        if width < 1 or height < 1 or width * height > config.ASSET_MAX_PIXELS:
            raise HTTPException(status_code=422, detail="图片像素尺寸超出限制")

        extension, mime_type = _FORMAT_META[source_format]
        output = io.BytesIO()
        if source_format == "JPEG":
            if normalized.mode not in {"RGB", "L"}:
                normalized = normalized.convert("RGB")
            normalized.save(output, format="JPEG", quality=92, optimize=True)
        elif source_format == "PNG":
            normalized.save(output, format="PNG", optimize=True)
        else:
            normalized.save(output, format="WEBP", quality=92, method=4)
        encoded = output.getvalue()
        return ProcessedImage(
            content=encoded,
            extension=extension,
            mime_type=mime_type,
            width=width,
            height=height,
            sha256=hashlib.sha256(encoded).hexdigest(),
        )
    except HTTPException:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(status_code=422, detail="图片像素尺寸超出限制") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="文件不是可完整解码的图片") from exc


def _to_out(asset: Asset) -> schemas.AssetOut:
    """把素材 ORM 转换为 API 响应。

    Args:
        asset: 素材记录。

    Returns:
        AssetOut: 带受管访问 URL 和可信图片元数据的响应。
    """
    return schemas.AssetOut(
        id=asset.id,
        kind=asset.kind,
        filename=asset.filename,
        url=f"/static/assets/{asset.path}",
        mime_type=asset.mime_type,
        size_bytes=asset.size_bytes,
        width=asset.width,
        height=asset.height,
        sha256=asset.sha256,
    )


@router.post("/assets", response_model=schemas.AssetOut)
async def upload_asset(
    file: UploadFile,
    kind: str = Form(default="avatar"),
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> schemas.AssetOut:
    """上传并规范化头像、聊天图片、产品图或品牌 Logo。

    Args:
        file: PNG/JPEG/WebP 文件。
        kind: ``avatar``、``message_image``、``card_image``、``logo`` 或 ``sticker``。
        db: 数据库会话。

    Returns:
        AssetOut: 可直接绑定到对话或卡片的素材。

    Raises:
        HTTPException: kind、文件大小、格式或像素不合法。
    """
    if kind not in _ALLOWED_KINDS:
        raise HTTPException(
            status_code=422,
            detail=f"kind 仅支持 {'/'.join(sorted(_ALLOWED_KINDS))}",
        )
    content = await file.read()
    limit = (
        config.ASSET_AVATAR_MAX_FILE_SIZE
        if kind == "avatar"
        else config.ASSET_MAX_FILE_SIZE
    )
    if not content:
        raise HTTPException(status_code=422, detail="图片内容为空")
    if len(content) > limit:
        raise HTTPException(
            status_code=422,
            detail=f"文件超过 {limit // 1024 // 1024} MB 上限",
        )
    processed = _process_image(content)
    if len(processed.content) > config.ASSET_MAX_FILE_SIZE:
        raise HTTPException(status_code=422, detail="图片规范化后仍超过 10 MB")

    duplicate = db.scalar(
        select(Asset).where(
            Asset.kind == kind,
            Asset.sha256 == processed.sha256,
            Asset.owner_key == user_key,
        )
    )
    if duplicate is not None and (config.ASSETS_DIR / duplicate.path).is_file():
        return _to_out(duplicate)

    stored_name = f"{uuid.uuid4().hex}.{processed.extension}"
    stored_path = config.ASSETS_DIR / stored_name
    stored_path.write_bytes(processed.content)
    try:
        asset = Asset(
            owner_key=user_key,
            kind=kind,
            filename=Path(file.filename or "unnamed").name[:300],
            path=stored_name,
            mime_type=processed.mime_type,
            size_bytes=len(processed.content),
            width=processed.width,
            height=processed.height,
            sha256=processed.sha256,
        )
        db.add(asset)
        db.commit()
        db.refresh(asset)
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise
    return _to_out(asset)


@router.get("/assets", response_model=list[schemas.AssetOut])
def list_assets(
    kind: str | None = None,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> list[schemas.AssetOut]:
    """查询素材列表。

    Args:
        kind: 可选素材类型过滤。
        db: 数据库会话。

    Returns:
        list[AssetOut]: 按上传时间倒序的素材。

    Raises:
        HTTPException: kind 不受支持。
    """
    if kind is not None and kind not in _ALLOWED_KINDS:
        raise HTTPException(status_code=422, detail="未知素材类型")
    statement = (
        select(Asset)
        .where(Asset.owner_key == user_key)
        .order_by(Asset.created_at.desc())
    )
    if kind is not None:
        statement = statement.where(Asset.kind == kind)
    return [_to_out(asset) for asset in db.scalars(statement)]


@router.delete("/assets/{asset_id}")
def delete_asset(
    asset_id: int,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> dict[str, bool]:
    """删除未被对话或消息引用的素材。

    Args:
        asset_id: 素材 ID。
        db: 数据库会话。

    Returns:
        dict[str, bool]: ``{"ok": True}``。

    Raises:
        HTTPException: 素材不存在或正在使用。
    """
    asset = db.scalar(
        select(Asset).where(Asset.id == asset_id, Asset.owner_key == user_key)
    )
    if asset is None:
        raise HTTPException(status_code=404, detail="素材不存在")
    url = f"/static/assets/{asset.path}"
    dialogue_used = db.scalar(
        select(Dialogue.id).where(
            Dialogue.owner_key == user_key,
            (Dialogue.self_avatar == url)
            | (Dialogue.customer_avatar == url)
            | (Dialogue.chat_background == url),
        )
    )
    message_used = False
    for message in db.scalars(
        select(Message)
        .join(Dialogue, Dialogue.id == Message.dialogue_id)
        .where(Dialogue.owner_key == user_key)
    ):
        card = message.card or {}
        if (
            message.avatar_override == url
            or (message.msg_type == "image" and message.content == url)
            or card.get("logo") == url
            or card.get("image") == url
        ):
            message_used = True
            break
    if dialogue_used is not None or message_used:
        raise HTTPException(status_code=409, detail="素材正在使用，不能删除")

    stored_path = config.ASSETS_DIR / asset.path
    db.delete(asset)
    db.commit()
    stored_path.unlink(missing_ok=True)
    return {"ok": True}


@public_router.get("/static/assets/{filename}", response_class=FileResponse)
def get_asset_file(
    filename: str,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> FileResponse:
    """仅向素材所属用户返回原始图片文件。"""
    if Path(filename).name != filename:
        raise HTTPException(status_code=404, detail="素材不存在")
    asset = db.scalar(
        select(Asset).where(
            Asset.path == filename,
            Asset.owner_key == user_key,
        )
    )
    path = config.ASSETS_DIR / filename
    if asset is None or not path.is_file():
        raise HTTPException(status_code=404, detail="素材不存在")
    return FileResponse(path, media_type=asset.mime_type)
