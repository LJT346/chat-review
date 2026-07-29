"""导出 API：创建渲染导出作业、查询状态与下载地址；附机型预设查询。"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas
from app import config
from app.db import get_db
from app.devices import Device, get_device, load_devices
from app.models import Dialogue, ExportRecord
from app.services.renderer import create_snapshot, run_export
from app.user_context import require_user

router = APIRouter(prefix="/api", tags=["export"])
public_router = APIRouter(tags=["export"])


@router.get("/devices")
def list_devices() -> list[Device]:
    """机型预设列表（前端机型切换下拉框数据源）。

    Returns:
        list[Device]: devices.json 中的全部机型预设。
    """
    return load_devices()


def _to_out(record: ExportRecord) -> schemas.ExportOut:
    """把导出记录 ORM 转为响应体（拼下载地址）。

    Args:
        record: 导出记录 ORM 对象。

    Returns:
        ExportOut: 响应体，``urls`` 为可直接下载的相对地址。
    """
    return schemas.ExportOut(
        id=record.id,
        dialogue_id=record.dialogue_id,
        device_id=record.device_id,
        scale=record.scale,
        status=record.status,
        error=record.error,
        urls=[f"/static/exports/{name}" for name in (record.files or [])],
        created_at=record.created_at,
        finished_at=record.finished_at,
    )


@router.post(
    "/dialogues/{dialogue_id}/export", response_model=schemas.ExportOut, status_code=202
)
def create_export(
    dialogue_id: int,
    body: schemas.ExportIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> schemas.ExportOut:
    """创建导出作业并在后台渲染截图。

    Args:
        dialogue_id: 对话 ID。
        body: 导出请求体（机型、分辨率倍数）。
        background: FastAPI 后台任务队列。
        db: 数据库会话（依赖注入）。

    Returns:
        ExportOut: 新建的导出记录（status=pending），前端据此轮询。

    Raises:
        HTTPException: 404 对话不存在；409 尚未人工确认；422 对话无消息或导出倍率不符合固定画布要求。
    """
    dialogue = db.scalar(
        select(Dialogue).where(
            Dialogue.id == dialogue_id,
            Dialogue.owner_key == user_key,
        )
    )
    if dialogue is None:
        raise HTTPException(status_code=404, detail="对话不存在")
    if not dialogue.messages:
        raise HTTPException(status_code=422, detail="对话没有消息，无法导出")
    if dialogue.review_status != "approved":
        raise HTTPException(status_code=409, detail="请先人工确认当前对话，再正式导出")

    device_id = body.device_id or dialogue.device_id
    device = get_device(device_id)
    recommended_scale = device.get("recommended_scale")
    if recommended_scale is not None and body.scale != recommended_scale:
        raise HTTPException(
            status_code=422,
            detail=(
                f"{device['name']}必须使用{recommended_scale}x导出，"
                f"当前为{body.scale}x"
            ),
        )

    record = ExportRecord(
        owner_key=user_key,
        dialogue_id=dialogue_id,
        device_id=device_id,
        scale=body.scale,
        status="pending",
        snapshot=create_snapshot(dialogue),
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    background.add_task(run_export, record.id)
    return _to_out(record)


@router.get("/exports", response_model=list[schemas.ExportOut])
def list_exports(
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> list[schemas.ExportOut]:
    """返回全部导出记录，按创建时间倒序。

    Args:
        db: 数据库会话。

    Returns:
        list[ExportOut]: 导出记录列表。
    """
    records = db.scalars(
        select(ExportRecord)
        .where(ExportRecord.owner_key == user_key)
        .order_by(ExportRecord.created_at.desc())
    )
    return [_to_out(record) for record in records]


@router.get("/exports/{export_id}", response_model=schemas.ExportOut)
def get_export(
    export_id: int,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> schemas.ExportOut:
    """查询导出状态与产物下载地址。

    Args:
        export_id: 导出记录 ID。
        db: 数据库会话（依赖注入）。

    Returns:
        ExportOut: 导出记录，``status=done`` 时 ``urls`` 为产物地址。

    Raises:
        HTTPException: 404，记录不存在。
    """
    record = db.scalar(
        select(ExportRecord).where(
            ExportRecord.id == export_id,
            ExportRecord.owner_key == user_key,
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="导出记录不存在")
    return _to_out(record)


@router.get("/exports/{export_id}/download-all")
def download_all_export_images(
    export_id: int,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> StreamingResponse:
    """把一次导出的全部 PNG 打包成 ZIP 下载。

    Args:
        export_id: 导出记录 ID。
        db: 数据库会话。

    Returns:
        StreamingResponse: 内存中生成的 ZIP 文件响应。

    Raises:
        HTTPException: 导出不存在、尚未完成或产物文件缺失。
    """
    record = db.scalar(
        select(ExportRecord).where(
            ExportRecord.id == export_id,
            ExportRecord.owner_key == user_key,
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="导出记录不存在")
    if record.status != "done" or not record.files:
        raise HTTPException(status_code=409, detail="导出尚未完成")

    archive = io.BytesIO()
    with zipfile.ZipFile(
        archive,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
    ) as bundle:
        for index, filename in enumerate(record.files, start=1):
            if filename != filename.split("/")[-1]:
                raise HTTPException(status_code=422, detail="导出文件名无效")
            path = config.EXPORTS_DIR / filename
            if not path.is_file():
                raise HTTPException(status_code=404, detail=f"导出图片缺失：{filename}")
            bundle.writestr(f"page_{index:02d}.png", path.read_bytes())
    archive.seek(0)
    headers = {
        "Content-Disposition": (
            f'attachment; filename="dialogue_export_{export_id}.zip"'
        )
    }
    return StreamingResponse(archive, media_type="application/zip", headers=headers)


@public_router.get("/static/exports/{filename}", response_class=FileResponse)
def get_export_file(
    filename: str,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> FileResponse:
    """仅向导出记录所属用户返回单张 PNG。"""
    if Path(filename).name != filename:
        raise HTTPException(status_code=404, detail="导出图片不存在")
    records = db.scalars(
        select(ExportRecord).where(ExportRecord.owner_key == user_key)
    )
    if not any(filename in (record.files or []) for record in records):
        raise HTTPException(status_code=404, detail="导出图片不存在")
    path = config.EXPORTS_DIR / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="导出图片不存在")
    return FileResponse(path, media_type="image/png")
