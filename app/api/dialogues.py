"""对话与消息 API。

提供手工创建、文字/引用/时间/头像/卡片编辑、消息排序、人工确认和同源模板预览。
所有写操作都会递增 ``Dialogue.revision``；新前端携带 ``base_revision`` 后可获得
乐观锁保护，旧客户端暂时允许不传版本。
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config, schemas
from app.db import get_db
from app.devices import has_device
from app.models import Dialogue, ExportRecord, Message, utcnow
from app.user_context import assert_owned_asset_urls, require_user
from app.services.generator import SORT_STEP
from app.services.renderer import render_html

router = APIRouter(prefix="/api", tags=["dialogues"])


def _get_dialogue_or_404(db: Session, dialogue_id: int, user_key: str) -> Dialogue:
    """查询对话，不存在时抛出 404。

    Args:
        db: 数据库会话。
        dialogue_id: 对话 ID。

    Returns:
        Dialogue: 对话 ORM 对象。

    Raises:
        HTTPException: 对话不存在。
    """
    dialogue = db.scalar(
        select(Dialogue).where(
            Dialogue.id == dialogue_id,
            Dialogue.owner_key == user_key,
        )
    )
    if dialogue is None:
        raise HTTPException(status_code=404, detail="对话不存在")
    return dialogue


def _check_revision(dialogue: Dialogue, expected: int | None) -> None:
    """检查乐观锁修订号。

    Args:
        dialogue: 待修改对话。
        expected: 客户端基准修订号；``None`` 仅用于兼容旧客户端。

    Returns:
        None

    Raises:
        HTTPException: 修订号已过期。
    """
    if expected is not None and expected != dialogue.revision:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "REVISION_CONFLICT",
                "message": "对话已被其他操作修改，请刷新后重试",
                "current_revision": dialogue.revision,
            },
        )


def _assert_editable(dialogue: Dialogue) -> None:
    """确保对话处于可编辑状态。

    Args:
        dialogue: 待修改对话。

    Returns:
        None

    Raises:
        HTTPException: 对话已经人工确认。
    """
    if dialogue.review_status == "approved":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DIALOGUE_APPROVED",
                "message": "对话已确认，请先重新打开后再编辑",
                "current_revision": dialogue.revision,
            },
        )


def _touch(dialogue: Dialogue) -> int:
    """递增对话修订号并更新时间。

    Args:
        dialogue: 已发生业务修改的对话。

    Returns:
        int: 递增后的修订号。
    """
    dialogue.revision += 1
    dialogue.updated_at = utcnow()
    return dialogue.revision


def _quote_author(dialogue: Dialogue, source: Message) -> str:
    """根据原消息角色返回引用条作者名称。

    Args:
        dialogue: 原消息所属对话。
        source: 被引用的原消息。

    Returns:
        str: 我方名称或客户名称。
    """
    return dialogue.self_name if source.role == "self" else dialogue.title


def _quote_content(source: Message) -> str:
    """根据原消息类型生成稳定的引用摘要。

    Args:
        source: 被引用的文字、图片或小程序消息。

    Returns:
        str: 文字正文、``[图片]`` 或小程序卡片标题。
    """
    if source.msg_type == "image":
        return "[图片]"
    if source.msg_type == "miniprogram":
        card = source.card or {}
        title = str(card.get("title") or "").strip()
        return title or "小程序"
    return source.content


def _sync_linked_quotes(db: Session, source: Message) -> int:
    """把原消息当前摘要和作者同步到全部关联引用。

    Args:
        db: 数据库会话。
        source: 被引用的原消息。

    Returns:
        int: 本次更新的引用消息数量。
    """
    linked_quotes = list(
        db.scalars(
            select(Message).where(Message.quote_message_id == source.id)
        )
    )
    author = _quote_author(source.dialogue, source)
    content = _quote_content(source)
    for quoted in linked_quotes:
        quoted.quote_author = author
        quoted.quote_content = content
        quoted.updated_at = utcnow()
    return len(linked_quotes)


def _validate_timeline(messages: list[Message]) -> None:
    """校验消息时间按排序非递减。

    Args:
        messages: 已按 ``sort`` 排序的消息。

    Returns:
        None

    Raises:
        HTTPException: 出现时间倒序。
    """
    for previous, current in zip(messages, messages[1:]):
        if current.sent_at < previous.sent_at:
            raise HTTPException(
                status_code=422,
                detail=f"消息 {current.id} 的时间早于上一条消息",
            )


@router.post("/dialogues", response_model=schemas.DialogueOut)
def create_dialogue(
    body: schemas.DialogueIn,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> Dialogue:
    """新建空对话。

    Args:
        body: 标题、我方名称、界面类型和机型预设。
        db: 数据库会话。

    Returns:
        Dialogue: 新建对话。
    """
    dialogue = Dialogue(
        owner_key=user_key,
        title=body.title,
        self_name=body.self_name.strip(),
        ui_type=body.ui_type,
        device_id=body.device_id,
        status_bar=body.status_bar.model_dump() if body.status_bar else None,
        message_font_size=body.message_font_size,
        message_font_family=body.message_font_family,
        updated_at=utcnow(),
    )
    db.add(dialogue)
    db.commit()
    db.refresh(dialogue)
    return dialogue


@router.get("/dialogues", response_model=list[schemas.DialogueOut])
def list_dialogues(
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> list[Dialogue]:
    """按更新时间倒序返回全部对话。

    Args:
        db: 数据库会话。

    Returns:
        list[Dialogue]: 对话列表。
    """
    return list(
        db.scalars(
            select(Dialogue)
            .where(Dialogue.owner_key == user_key)
            .order_by(Dialogue.updated_at.desc(), Dialogue.id.desc())
        )
    )


@router.get("/dialogues/{dialogue_id}", response_model=schemas.DialogueDetailOut)
def get_dialogue(
    dialogue_id: int,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> Dialogue:
    """获取对话详情。

    Args:
        dialogue_id: 对话 ID。
        db: 数据库会话。

    Returns:
        Dialogue: 对话和有序消息。

    Raises:
        HTTPException: 对话不存在。
    """
    return _get_dialogue_or_404(db, dialogue_id, user_key)


@router.patch("/dialogues/{dialogue_id}", response_model=schemas.DialogueOut)
def patch_dialogue(
    dialogue_id: int,
    body: schemas.DialoguePatch,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> Dialogue:
    """更新对话标题、我方名称、模板、机型或角色头像。

    Args:
        dialogue_id: 对话 ID。
        body: 部分更新字段和可选基准修订号。
        db: 数据库会话。

    Returns:
        Dialogue: 更新后的对话。

    Raises:
        HTTPException: 对话不存在、已确认或发生版本冲突。
    """
    dialogue = _get_dialogue_or_404(db, dialogue_id, user_key)
    _assert_editable(dialogue)
    _check_revision(dialogue, body.base_revision)

    data = body.model_dump(exclude_unset=True)
    data.pop("base_revision", None)
    if "status_bar" in data and data["status_bar"] is not None:
        data["status_bar"] = dict(data["status_bar"])
    if "self_name" in data:
        if data["self_name"] is None or not str(data["self_name"]).strip():
            raise HTTPException(status_code=422, detail="我方名称不能为空")
        data["self_name"] = str(data["self_name"]).strip()
    assert_owned_asset_urls(
        db,
        user_key,
        [
            data.get("self_avatar"),
            data.get("customer_avatar"),
            data.get("chat_background"),
        ],
    )
    if data:
        for field, value in data.items():
            setattr(dialogue, field, value)
        if {"title", "self_name"}.intersection(data):
            for source in dialogue.messages:
                _sync_linked_quotes(db, source)
        _touch(dialogue)
        db.commit()
        db.refresh(dialogue)
    return dialogue


@router.delete("/dialogues/{dialogue_id}")
def delete_dialogue(
    dialogue_id: int,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> dict[str, bool]:
    """删除对话及其关联消息和导出记录。

    Args:
        dialogue_id: 对话 ID。
        db: 数据库会话。

    Returns:
        dict[str, bool]: ``{"ok": True}``。

    Raises:
        HTTPException: 对话不存在。
    """
    dialogue = _get_dialogue_or_404(db, dialogue_id, user_key)
    export_files: list[str] = []
    for record in db.scalars(
        select(ExportRecord).where(ExportRecord.dialogue_id == dialogue_id)
    ):
        export_files.extend(record.files or [])
    db.delete(dialogue)
    db.commit()
    for filename in export_files:
        if filename == Path(filename).name:
            (config.EXPORTS_DIR / filename).unlink(missing_ok=True)
    return {"ok": True}


@router.post(
    "/dialogues/{dialogue_id}/messages", response_model=schemas.MessageOut
)
def add_message(
    dialogue_id: int,
    body: schemas.MessageIn,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> Message:
    """在对话末尾追加文本、图片、引用回复或小程序消息。

    Args:
        dialogue_id: 对话 ID。
        body: 消息字段和可选基准修订号。
        db: 数据库会话。

    Returns:
        Message: 新建消息，包含操作后的对话修订号。

    Raises:
        HTTPException: 对话不可编辑、版本冲突或发送时间倒序。
    """
    dialogue = _get_dialogue_or_404(db, dialogue_id, user_key)
    _assert_editable(dialogue)
    _check_revision(dialogue, body.base_revision)
    last = dialogue.messages[-1] if dialogue.messages else None
    sent_at = body.sent_at or (
        last.sent_at + timedelta(minutes=1) if last else utcnow()
    )
    if last is not None and sent_at < last.sent_at:
        raise HTTPException(status_code=422, detail="新增消息时间不能早于最后一条")

    quote_source: Message | None = None
    quote_author = body.quote_author
    quote_content = body.quote_content
    if body.quote_message_id is not None:
        quote_source = db.get(Message, body.quote_message_id)
        if quote_source is None or quote_source.dialogue_id != dialogue.id:
            raise HTTPException(status_code=422, detail="被引用消息不属于当前对话")
        quote_author = _quote_author(dialogue, quote_source)
        quote_content = _quote_content(quote_source)

    card = body.card.model_dump() if body.card else None
    assert_owned_asset_urls(
        db,
        user_key,
        [
            body.content if body.msg_type == "image" else None,
            card.get("logo") if card else None,
            card.get("image") if card else None,
        ],
    )

    message = Message(
        dialogue=dialogue,
        sort=(last.sort + SORT_STEP) if last else SORT_STEP,
        role=body.role,
        msg_type=body.msg_type,
        content=body.content,
        quote_author=quote_author,
        quote_content=quote_content,
        quote_message_id=quote_source.id if quote_source else None,
        card=card,
        sent_at=sent_at,
        updated_at=utcnow(),
    )
    db.add(message)
    _touch(dialogue)
    db.commit()
    db.refresh(message)
    return message


@router.patch("/messages/{message_id}", response_model=schemas.MessageOut)
def patch_message(
    message_id: int,
    body: schemas.MessagePatch,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> Message:
    """更新消息文字、引用、时间、卡片或单条头像。

    Args:
        message_id: 消息 ID。
        body: 更新字段和可选基准修订号。
        db: 数据库会话。

    Returns:
        Message: 更新后的消息。

    Raises:
        HTTPException: 消息不存在、版本冲突、字段组合错误或时间倒序。
    """
    message = db.get(Message, message_id)
    if message is None or message.dialogue.owner_key != user_key:
        raise HTTPException(status_code=404, detail="消息不存在")
    dialogue = message.dialogue
    _assert_editable(dialogue)
    _check_revision(dialogue, body.base_revision)

    data = body.model_dump(exclude_unset=True)
    data.pop("base_revision", None)
    target_type = data.get("msg_type", message.msg_type)
    if "msg_type" in data:
        if message.msg_type == "miniprogram" or target_type == "miniprogram":
            raise HTTPException(status_code=422, detail="小程序消息不能转换类型")
        if target_type not in {"text", "image"}:
            raise HTTPException(status_code=422, detail="仅支持文字与图片消息互相转换")
        if "content" not in data:
            raise HTTPException(status_code=422, detail="转换消息类型时必须同时提供内容")
    if "content" in data:
        if target_type == "miniprogram":
            raise HTTPException(status_code=422, detail="小程序消息不能修改 content")
        if target_type == "text":
            if data["content"] is None or not str(data["content"]).strip():
                raise HTTPException(status_code=422, detail="文本消息内容不能为空")
        else:
            try:
                data["content"] = schemas.validate_asset_path(data["content"])
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if data["content"] is None:
                raise HTTPException(status_code=422, detail="图片消息素材不能为空")
    if "card" in data:
        if message.msg_type != "miniprogram":
            raise HTTPException(status_code=422, detail="仅小程序消息可以修改 card")
        if data["card"] is None:
            raise HTTPException(status_code=422, detail="小程序 card 不能为空")

    quote_fields = {"quote_author", "quote_content"}
    if quote_fields.intersection(data):
        if message.msg_type == "miniprogram":
            raise HTTPException(status_code=422, detail="小程序消息不能修改引用内容")
        quote_author = data.get("quote_author", message.quote_author)
        quote_content = data.get("quote_content", message.quote_content)
        normalized_author = str(quote_author).strip() if quote_author is not None else ""
        normalized_content = str(quote_content).strip() if quote_content is not None else ""
        if bool(normalized_author) != bool(normalized_content):
            raise HTTPException(status_code=422, detail="引用作者和引用内容必须同时填写")
        data["quote_author"] = normalized_author or None
        data["quote_content"] = normalized_content or None

    if "quote_message_id" in data:
        source_id = data["quote_message_id"]
        if source_id is None:
            data["quote_author"] = message.quote_author
            data["quote_content"] = message.quote_content
        else:
            quote_source = db.get(Message, source_id)
            if quote_source is None or quote_source.dialogue_id != dialogue.id:
                raise HTTPException(status_code=422, detail="被引用消息不属于当前对话")
            data["quote_author"] = _quote_author(dialogue, quote_source)
            data["quote_content"] = _quote_content(quote_source)

    if "sent_at" in data:
        ordered = dialogue.messages
        index = next(i for i, item in enumerate(ordered) if item.id == message.id)
        new_time = data["sent_at"]
        if index > 0 and new_time < ordered[index - 1].sent_at:
            raise HTTPException(status_code=422, detail="消息时间不能早于上一条")
        if index + 1 < len(ordered) and new_time > ordered[index + 1].sent_at:
            raise HTTPException(status_code=422, detail="消息时间不能晚于下一条")

    card = data.get("card")
    assert_owned_asset_urls(
        db,
        user_key,
        [
            data.get("content") if target_type == "image" else None,
            data.get("avatar_override"),
            card.get("logo") if card else None,
            card.get("image") if card else None,
        ],
    )

    if data:
        if "msg_type" in data:
            data["card"] = None
        for field, value in data.items():
            setattr(message, field, value)
        if {"content", "card"}.intersection(data):
            _sync_linked_quotes(db, message)
        message.updated_at = utcnow()
        _touch(dialogue)
        db.commit()
        db.refresh(message)
    return message


@router.delete("/messages/{message_id}", response_model=schemas.MutationOut)
def delete_message(
    message_id: int,
    base_revision: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> schemas.MutationOut:
    """删除单条消息。

    Args:
        message_id: 消息 ID。
        base_revision: 可选基准修订号。
        db: 数据库会话。

    Returns:
        MutationOut: 操作结果和新修订号。

    Raises:
        HTTPException: 消息不存在、对话已确认或版本冲突。
    """
    message = db.get(Message, message_id)
    if message is None or message.dialogue.owner_key != user_key:
        raise HTTPException(status_code=404, detail="消息不存在")
    dialogue = message.dialogue
    _assert_editable(dialogue)
    _check_revision(dialogue, base_revision)
    db.delete(message)
    revision = _touch(dialogue)
    db.commit()
    return schemas.MutationOut(dialogue_revision=revision)


@router.post(
    "/dialogues/{dialogue_id}/messages/reorder",
    response_model=schemas.DialogueDetailOut,
)
def reorder_messages(
    dialogue_id: int,
    body: schemas.ReorderMessagesIn,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> Dialogue:
    """按完整 ID 列表原子重排消息。

    Args:
        dialogue_id: 对话 ID。
        body: 完整消息 ID 顺序和基准修订号。
        db: 数据库会话。

    Returns:
        Dialogue: 重排后的完整对话。

    Raises:
        HTTPException: ID 集合不匹配、版本冲突或重排后时间倒序。
    """
    dialogue = _get_dialogue_or_404(db, dialogue_id, user_key)
    _assert_editable(dialogue)
    _check_revision(dialogue, body.base_revision)
    by_id = {message.id: message for message in dialogue.messages}
    if set(body.message_ids) != set(by_id):
        raise HTTPException(status_code=422, detail="message_ids 必须是当前完整消息集合")
    ordered = [by_id[message_id] for message_id in body.message_ids]
    # 重排内容时复用原有的有序时间槽，避免交换后产生时间倒序。
    time_slots = sorted(message.sent_at for message in dialogue.messages)
    # 先写临时负数，避免交换位置时触发唯一索引冲突。
    for index, message in enumerate(ordered, start=1):
        message.sort = -index
    db.flush()
    for index, (message, sent_at) in enumerate(
        zip(ordered, time_slots, strict=True), start=1
    ):
        message.sort = index * SORT_STEP
        message.sent_at = sent_at
        message.updated_at = utcnow()
    _touch(dialogue)
    db.commit()
    db.expire(dialogue, ["messages"])
    return dialogue


@router.post(
    "/dialogues/{dialogue_id}/timeline", response_model=schemas.DialogueDetailOut
)
def update_timeline(
    dialogue_id: int,
    body: schemas.TimelineUpdateIn,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> Dialogue:
    """修改消息时间，并按需同步平移后续消息。

    Args:
        dialogue_id: 对话 ID。
        body: 目标消息、新时间、平移策略和基准修订号。
        db: 数据库会话。

    Returns:
        Dialogue: 更新时间后的完整对话。

    Raises:
        HTTPException: 消息不属于对话、版本冲突或产生时间倒序。
    """
    dialogue = _get_dialogue_or_404(db, dialogue_id, user_key)
    _assert_editable(dialogue)
    _check_revision(dialogue, body.base_revision)
    ordered = dialogue.messages
    index = next(
        (i for i, message in enumerate(ordered) if message.id == body.message_id),
        None,
    )
    if index is None:
        raise HTTPException(status_code=404, detail="消息不属于当前对话")

    target = ordered[index]
    delta = body.sent_at - target.sent_at
    if body.shift_following:
        for message in ordered[index:]:
            message.sent_at += delta
            message.updated_at = utcnow()
    else:
        if index > 0 and body.sent_at < ordered[index - 1].sent_at:
            raise HTTPException(status_code=422, detail="消息时间不能早于上一条")
        if index + 1 < len(ordered) and body.sent_at > ordered[index + 1].sent_at:
            raise HTTPException(status_code=422, detail="消息时间不能晚于下一条")
        target.sent_at = body.sent_at
        target.updated_at = utcnow()
    _validate_timeline(ordered)
    _touch(dialogue)
    db.commit()
    return dialogue


@router.post(
    "/dialogues/{dialogue_id}/approve", response_model=schemas.DialogueOut
)
def approve_dialogue(
    dialogue_id: int,
    body: schemas.ApproveDialogueIn,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> Dialogue:
    """人工确认当前对话版本。

    Args:
        dialogue_id: 对话 ID。
        body: 基准修订号。
        db: 数据库会话。

    Returns:
        Dialogue: 已确认对话。

    Raises:
        HTTPException: 对话不可确认、版本冲突或内容不完整。
    """
    dialogue = _get_dialogue_or_404(db, dialogue_id, user_key)
    _check_revision(dialogue, body.base_revision)
    if dialogue.review_status == "approved":
        return dialogue
    if dialogue.gen_status in {"pending", "failed"}:
        raise HTTPException(status_code=409, detail="生成未完成，不能确认")
    if len(dialogue.messages) < 2:
        raise HTTPException(status_code=422, detail="至少需要两条消息才能确认")
    _validate_timeline(dialogue.messages)
    for message in dialogue.messages:
        if message.msg_type == "text" and not message.content.strip():
            raise HTTPException(status_code=422, detail=f"消息 {message.id} 内容为空")
        if message.msg_type == "image":
            try:
                schemas.validate_asset_path(message.content)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail=f"消息 {message.id} 的图片素材无效"
                ) from exc
        if bool(message.quote_author) != bool(message.quote_content):
            raise HTTPException(
                status_code=422, detail=f"消息 {message.id} 的引用内容不完整"
            )
        if message.msg_type == "miniprogram":
            try:
                schemas.Card.model_validate(message.card)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail=f"消息 {message.id} 的卡片不完整"
                ) from exc
    dialogue.review_status = "approved"
    dialogue.approved_at = utcnow()
    _touch(dialogue)
    db.commit()
    db.refresh(dialogue)
    return dialogue


@router.post(
    "/dialogues/{dialogue_id}/reopen", response_model=schemas.DialogueOut
)
def reopen_dialogue(
    dialogue_id: int,
    body: schemas.ApproveDialogueIn,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> Dialogue:
    """将已确认对话重新打开为可编辑草稿。

    Args:
        dialogue_id: 对话 ID。
        body: 基准修订号。
        db: 数据库会话。

    Returns:
        Dialogue: 重新打开后的对话。

    Raises:
        HTTPException: 对话不存在或版本冲突。
    """
    dialogue = _get_dialogue_or_404(db, dialogue_id, user_key)
    _check_revision(dialogue, body.base_revision)
    if dialogue.review_status == "draft":
        return dialogue
    dialogue.review_status = "draft"
    dialogue.approved_at = None
    _touch(dialogue)
    db.commit()
    db.refresh(dialogue)
    return dialogue


@router.get("/dialogues/{dialogue_id}/preview", response_class=HTMLResponse)
def preview_dialogue(
    dialogue_id: int,
    device_id: str | None = None,
    db: Session = Depends(get_db),
    user_key: str = Depends(require_user),
) -> str:
    """返回与导出同源的仿真预览 HTML。

    Args:
        dialogue_id: 对话 ID。
        device_id: 可选机型覆盖。
        db: 数据库会话。

    Returns:
        str: 完整 HTML。

    Raises:
        HTTPException: 对话或机型不存在。
    """
    if device_id is not None and not has_device(device_id):
        raise HTTPException(status_code=422, detail="未知机型预设")
    dialogue = _get_dialogue_or_404(db, dialogue_id, user_key)
    return render_html(dialogue, device_id)
