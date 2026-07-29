"""同源预览与 PNG 导出服务。

预览和导出都消费同一份对话快照及 Jinja2 模板。导出会先把受管素材转为 data URI，
再让 Chromium 在完全断网的页面中截图，避免 ``page.set_content`` 无法解析
``/static/assets`` 导致图片空白。
"""

from __future__ import annotations

import base64
import mimetypes
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app import config
from app.db import SessionLocal
from app.devices import get_device
from app.fonts import css_font_family
from app.models import Dialogue, ExportRecord, utcnow

_TIME_MARKER_GAP = timedelta(minutes=5)
_TZ_BEIJING = timezone(timedelta(hours=8))
_ASSET_PREFIX = "/static/assets/"
_WEEKDAY_NAMES = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")

_env = Environment(
    loader=FileSystemLoader(str(config.TEMPLATES_DIR)),
    autoescape=select_autoescape(["html"]),
)


@dataclass(frozen=True, slots=True)
class ScreenshotResult:
    """Chromium 截图结果。"""

    path: Path
    safe_breaks: list[int]
    pages: list[Path] | None = None


def _format_marker(value: datetime, now: datetime) -> str:
    """把 UTC 时间格式化为微信风格标签。

    Args:
        value: 消息 UTC naive 时间。
        now: 当前 UTC naive 时间。

    Returns:
        str: 当天、昨天、同年或跨年的显示文本。
    """
    local = value.replace(tzinfo=timezone.utc).astimezone(_TZ_BEIJING)
    local_now = now.replace(tzinfo=timezone.utc).astimezone(_TZ_BEIJING)
    hm = f"{local.hour:02d}:{local.minute:02d}"
    if local.date() == local_now.date():
        return hm
    if local.date() == (local_now - timedelta(days=1)).date():
        return f"昨天 {hm}"
    if local.year == local_now.year:
        return f"{local.month}月{local.day}日 {hm}"
    return f"{local.year}年{local.month}月{local.day}日 {hm}"


def _format_wecom_marker(value: datetime, now: datetime) -> str:
    """把 UTC 时间格式化为企业微信风格标签。

    昨天优先按“昨天 HH:MM”显示；其余当前周按“星期几 HH:MM”显示，
    非当前周按日期时间显示，跨年时补充年份。周范围以北京时间的周一
    00:00 至下周一 00:00 计算。

    Args:
        value: 消息 UTC naive 时间。
        now: 当前 UTC naive 时间。

    Returns:
        str: 企业微信消息时间标签。
    """
    local = value.replace(tzinfo=timezone.utc).astimezone(_TZ_BEIJING)
    local_now = now.replace(tzinfo=timezone.utc).astimezone(_TZ_BEIJING)
    hm = f"{local.hour:02d}:{local.minute:02d}"
    if local.date() == (local_now - timedelta(days=1)).date():
        return f"昨天 {hm}"
    week_start = local_now.date() - timedelta(days=local_now.weekday())
    week_end = week_start + timedelta(days=7)
    if week_start <= local.date() < week_end:
        return f"{_WEEKDAY_NAMES[local.weekday()]} {hm}"
    if local.year == local_now.year:
        return f"{local.month}月{local.day}日 {hm}"
    return f"{local.year}年{local.month}月{local.day}日 {hm}"


def create_snapshot(dialogue: Dialogue) -> dict[str, Any]:
    """冻结可独立渲染的对话快照。

    Args:
        dialogue: 已加载消息的对话 ORM。

    Returns:
        dict[str, Any]: 只包含 JSON 可序列化标量、字典和列表的快照。
    """
    return {
        "schema_version": "1.0",
        "dialogue": {
            "id": dialogue.id,
            "title": dialogue.title,
            "self_name": dialogue.self_name,
            "ui_type": dialogue.ui_type,
            "device_id": dialogue.device_id,
            "self_avatar": dialogue.self_avatar,
            "customer_avatar": dialogue.customer_avatar,
            "chat_background": dialogue.chat_background,
            "status_bar": dict(dialogue.status_bar) if dialogue.status_bar else None,
            "message_font_size": dialogue.message_font_size,
            "message_font_family": dialogue.message_font_family,
            "revision": dialogue.revision,
            "review_status": dialogue.review_status,
        },
        "messages": [
            {
                "id": message.id,
                "sort": message.sort,
                "role": message.role,
                "msg_type": message.msg_type,
                "content": message.content,
                "quote_author": message.quote_author,
                "quote_content": message.quote_content,
                "quote_message_id": message.quote_message_id,
                "card": dict(message.card) if message.card else None,
                "sent_at": message.sent_at.isoformat(),
                "avatar_override": message.avatar_override,
            }
            for message in dialogue.messages
        ],
    }


def _inline_asset_url(url: str | None) -> str | None:
    """把受管素材 URL 转为 data URI。

    Args:
        url: ``/static/assets/<uuid>.<ext>`` 或 ``None``。

    Returns:
        str | None: data URI；空值原样返回。

    Raises:
        RuntimeError: 路径不受管、越界或文件缺失。
    """
    if url is None:
        return None
    if not url.startswith(_ASSET_PREFIX):
        raise RuntimeError("快照包含非受管素材路径")
    filename = url.removeprefix(_ASSET_PREFIX)
    if Path(filename).name != filename:
        raise RuntimeError("素材路径包含非法目录")
    path = (config.ASSETS_DIR / filename).resolve()
    if path.parent != config.ASSETS_DIR.resolve() or not path.is_file():
        raise RuntimeError(f"素材文件不存在：{filename}")
    mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    payload = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{payload}"


def _snapshot_with_inlined_assets(snapshot: dict[str, Any]) -> dict[str, Any]:
    """复制快照并内联所有图片。

    Args:
        snapshot: 原始不可变快照。

    Returns:
        dict[str, Any]: 可供断网 Chromium 渲染的副本。
    """
    dialogue = dict(snapshot["dialogue"])
    dialogue["self_avatar"] = _inline_asset_url(dialogue.get("self_avatar"))
    dialogue["customer_avatar"] = _inline_asset_url(dialogue.get("customer_avatar"))
    dialogue["chat_background"] = _inline_asset_url(dialogue.get("chat_background"))
    messages: list[dict[str, Any]] = []
    for raw_message in snapshot["messages"]:
        message = dict(raw_message)
        message["avatar_override"] = _inline_asset_url(
            message.get("avatar_override")
        )
        if message.get("msg_type") == "image":
            message["content"] = _inline_asset_url(message.get("content"))
        if message.get("card"):
            card = dict(message["card"])
            card["logo"] = _inline_asset_url(card.get("logo"))
            card["image"] = _inline_asset_url(card.get("image"))
            message["card"] = card
        messages.append(message)
    return {**snapshot, "dialogue": dialogue, "messages": messages}


def build_scene_from_snapshot(
    snapshot: dict[str, Any],
    device_id: str | None = None,
    *,
    inline_assets: bool = False,
    export_mode: bool = False,
) -> dict[str, Any]:
    """把快照转换为模板场景。

    Args:
        snapshot: ``create_snapshot`` 生成的数据。
        device_id: 可选机型覆盖。
        inline_assets: 是否把素材转为 data URI。
        export_mode: 是否按完整长图导出模式渲染；关闭时固定手机视口并允许消息区滚动。

    Returns:
        dict[str, Any]: Jinja2 模板上下文。

    Raises:
        RuntimeError: 快照版本、模板类型或素材无效。
    """
    if snapshot.get("schema_version") != "1.0":
        raise RuntimeError("不支持的导出快照版本")
    source = _snapshot_with_inlined_assets(snapshot) if inline_assets else snapshot
    dialogue = dict(source["dialogue"])
    if dialogue.get("ui_type") not in {"wechat", "wecom"}:
        raise RuntimeError("快照界面类型无效")
    raw_device = get_device(device_id or dialogue["device_id"])
    device = {
        **raw_device,
        "viewport": dict(raw_device["viewport"]),
        "status_bar": (
            dict(raw_device["status_bar"])
            if raw_device.get("status_bar")
            else None
        ),
    }
    status_override = dialogue.get("status_bar")
    if device["status_bar"] is not None and status_override:
        # 仅合并当前可配置字段，忽略旧数据中的时间和蓝牙设置。
        for key in ("network", "carrier", "wifi", "battery"):
            if key in status_override:
                device["status_bar"][key] = status_override[key]
    if device["status_bar"] is not None:
        device["status_bar"]["time"] = (
            utcnow()
            .replace(tzinfo=timezone.utc)
            .astimezone(_TZ_BEIJING)
            .strftime("%H:%M")
        )
    items: list[dict[str, Any]] = []
    source_messages = {
        int(message["id"]): message for message in source["messages"]
    }
    previous_time: datetime | None = None
    now = utcnow()
    for raw_message in sorted(source["messages"], key=lambda item: item["sort"]):
        message = dict(raw_message)
        message["quote_type"] = "text"
        message["quote_display_content"] = message.get("quote_content")
        message["quote_thumbnail"] = None
        quote_message_id = message.get("quote_message_id")
        quote_source = source_messages.get(int(quote_message_id)) if quote_message_id else None
        if quote_source:
            quote_type = str(quote_source.get("msg_type") or "text")
            message["quote_type"] = quote_type
            if quote_type == "image":
                message["quote_display_content"] = ""
                message["quote_thumbnail"] = quote_source.get("content")
            elif quote_type == "miniprogram":
                quote_card = quote_source.get("card") or {}
                message["quote_display_content"] = (
                    str(quote_card.get("title") or "").strip()
                    or message.get("quote_content")
                    or "小程序"
                )
                message["quote_thumbnail"] = quote_card.get("image")
        sent_at = datetime.fromisoformat(message["sent_at"])
        if sent_at.tzinfo is not None:
            sent_at = sent_at.astimezone(timezone.utc).replace(tzinfo=None)
        message["sent_at"] = sent_at
        if previous_time is None or sent_at - previous_time > _TIME_MARKER_GAP:
            marker_formatter = (
                _format_wecom_marker
                if dialogue.get("ui_type") == "wecom"
                else _format_marker
            )
            items.append({"kind": "marker", "text": marker_formatter(sent_at, now)})
        avatar = message.get("avatar_override") or (
            dialogue.get("self_avatar")
            if message["role"] == "self"
            else dialogue.get("customer_avatar")
        )
        items.append({"kind": "message", "msg": message, "avatar": avatar})
        previous_time = sent_at
    dialogue["message_font_family_css"] = css_font_family(
        dialogue.get("message_font_family")
    )
    return {
        "dialogue": dialogue,
        "device": device,
        "items": items,
        "export_mode": export_mode,
    }


def build_scene(dialogue: Dialogue, device_id: str | None = None) -> dict[str, Any]:
    """把 ORM 对话组装为预览场景。

    Args:
        dialogue: 对话 ORM。
        device_id: 可选机型覆盖。

    Returns:
        dict[str, Any]: Jinja2 模板上下文。
    """
    return build_scene_from_snapshot(create_snapshot(dialogue), device_id)


def render_snapshot_html(
    snapshot: dict[str, Any],
    device_id: str | None = None,
    *,
    inline_assets: bool = False,
    export_mode: bool = False,
) -> str:
    """把冻结快照渲染为完整 HTML。

    Args:
        snapshot: 对话快照。
        device_id: 可选机型覆盖。
        inline_assets: 是否内联受管素材。
        export_mode: 是否渲染完整长图；预览模式下消息区独立滚动。

    Returns:
        str: 完整 HTML。
    """
    scene = build_scene_from_snapshot(
        snapshot,
        device_id,
        inline_assets=inline_assets,
        export_mode=export_mode,
    )
    template = _env.get_template(f"{scene['dialogue']['ui_type']}/chat.html")
    return template.render(**scene)


def render_html(dialogue: Dialogue, device_id: str | None = None) -> str:
    """把当前对话渲染为预览 HTML。

    Args:
        dialogue: 对话 ORM。
        device_id: 可选机型覆盖。

    Returns:
        str: 完整 HTML。
    """
    return render_snapshot_html(create_snapshot(dialogue), device_id)


def _screenshot(
    html: str,
    viewport: dict[str, int],
    scale: int,
    out_path: Path,
    *,
    scroll_pages: bool = False,
) -> ScreenshotResult:
    """在断网 Chromium 中截取导出根元素。

    Args:
        html: 所有素材已内联的 HTML。
        viewport: 逻辑 viewport。
        scale: 2 或 3 倍输出。
        out_path: PNG 目标路径。
        scroll_pages: 是否按固定手机视口滚动消息区并生成多张截图。

    Returns:
        ScreenshotResult: 图片路径、分页断点及可选的滚动截图列表。

    Raises:
        RuntimeError: 浏览器、资源或布局未就绪。
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "Playwright 未安装，请执行 pip install playwright && playwright install chromium"
        ) from exc

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(
                viewport={
                    "width": viewport["width"] + 40,
                    "height": viewport["height"] + 40,
                },
                device_scale_factor=scale,
            )
            page.route(re.compile(r"^https?://"), lambda route: route.abort())
            page.set_content(html, wait_until="load")
            page.wait_for_function("document.fonts.status === 'loaded'", timeout=10_000)
            page.wait_for_function(
                "Array.from(document.images).every("
                "img => img.complete && img.naturalWidth > 0)",
                timeout=10_000,
            )
            root = page.locator("[data-export-root]")
            root.wait_for(state="visible", timeout=10_000)
            root_box = root.bounding_box()
            if root_box is None:
                raise RuntimeError("导出根元素不可见")

            from PIL import Image

            if scroll_pages:
                chat = page.locator(".chat")
                metrics = chat.evaluate(
                    "element => ({scrollHeight: element.scrollHeight, clientHeight: element.clientHeight})"
                )
                client_height = max(1, int(metrics["clientHeight"]))
                scroll_height = max(client_height, int(metrics["scrollHeight"]))
                max_scroll = max(0, scroll_height - client_height)
                message_tops = chat.evaluate(
                    "element => Array.from(element.querySelectorAll('.msg'))"
                    ".map(message => message.offsetTop)"
                )
                offsets = [0]
                current_offset = 0
                safe_overlap = 20
                while current_offset < max_scroll:
                    target = min(current_offset + client_height, max_scroll)
                    candidates = [
                        int(top)
                        for top in message_tops
                        if current_offset + safe_overlap < int(top) <= target
                    ]
                    next_offset = (
                        max(candidates) - safe_overlap if candidates else target
                    )
                    next_offset = max(current_offset + 1, next_offset)
                    if next_offset <= current_offset:
                        next_offset = target
                    offsets.append(next_offset)
                    current_offset = next_offset
                pages: list[Path] = []
                for page_number, offset in enumerate(offsets, start=1):
                    chat.evaluate(
                        "(element, value) => { element.scrollTop = value; }",
                        offset,
                    )
                    page.wait_for_timeout(20)
                    page_path = (
                        out_path
                        if page_number == 1
                        else out_path.with_name(
                            f"{out_path.stem}_p{page_number}.png"
                        )
                    )
                    root.screenshot(path=str(page_path), animations="disabled")
                    pages.append(page_path)
                with Image.open(pages[0]) as image:
                    page_height = image.height
                return ScreenshotResult(
                    path=pages[0],
                    safe_breaks=[0, page_height],
                    pages=pages,
                )

            safe_breaks = [0]
            for element in root.locator(".marker, .msg, .inputbar").all():
                box = element.bounding_box()
                if box is not None:
                    safe_breaks.append(
                        max(0, round((box["y"] - root_box["y"]) * scale))
                    )
            root.screenshot(path=str(out_path), animations="disabled")
            with Image.open(out_path) as image:
                safe_breaks.append(image.height)
            return ScreenshotResult(
                path=out_path,
                safe_breaks=sorted(set(safe_breaks)),
            )
        finally:
            browser.close()


def _paginate(
    result: ScreenshotResult,
    scale: int,
    output_size: dict[str, int] | None = None,
) -> list[Path]:
    """按安全断点分页，尽量不切断消息和卡片。

    Args:
        result: Chromium 截图及安全断点。
        scale: 输出倍数。
        output_size: 固定输出尺寸（物理像素），通常为逻辑 viewport 乘以
            ``scale``。每一页都会补齐到指定尺寸，适合机型画布和社媒长图。

    Returns:
        list[Path]: 单张长图或分页图片。

    Raises:
        RuntimeError: 截图宽度与固定输出画布宽度不一致。
    """
    from PIL import Image

    with Image.open(result.path) as image:
        if output_size is None:
            raise RuntimeError("导出画布尺寸未配置")
        target_width = int(output_size["width"])
        target_height = int(output_size["height"])
        if image.width != target_width:
            raise RuntimeError(
                f"固定画布宽度不匹配：截图 {image.width}px，目标 {target_width}px"
            )
        by_height = target_height
        pad_height = target_height
        by_pixels = max(1, config.EXPORT_MAX_PIXELS // image.width)
        max_page_height = min(by_height, by_pixels)

        pages: list[Path] = []
        top = 0
        page_number = 1
        while top < image.height:
            target = min(top + max_page_height, image.height)
            candidates = [
                point for point in result.safe_breaks if top < point <= target
            ]
            bottom = max(candidates) if candidates else target
            if bottom <= top:
                bottom = target
            piece = image.crop((0, top, image.width, bottom))
            if pad_height is not None and piece.height < pad_height:
                canvas = Image.new(
                    image.mode,
                    (image.width, pad_height),
                    image.getpixel((0, 0)),
                )
                canvas.paste(piece, (0, 0))
                piece.close()
                piece = canvas
            page_path = result.path.with_name(
                f"{result.path.stem}_p{page_number}.png"
            )
            piece.save(page_path, format="PNG", optimize=True)
            pages.append(page_path)
            top = bottom
            page_number += 1
    result.path.unlink(missing_ok=True)
    return pages


def _output_size_for_device(device: dict[str, Any], scale: int) -> dict[str, int]:
    """计算机型导出的物理画布尺寸。

    Args:
        device: ``devices.json`` 中的机型配置。
        scale: 导出分辨率倍率。

    Returns:
        dict[str, int]: 包含 ``width``、``height`` 的物理像素尺寸。
    """
    configured = device.get("output_size")
    if configured is not None:
        return {
            "width": int(configured["width"]),
            "height": int(configured["height"]),
        }
    viewport = device["viewport"]
    return {
        "width": int(viewport["width"]) * scale,
        "height": int(viewport["height"]) * scale,
    }


def _safe_error(exc: Exception) -> str:
    """生成导出失败摘要。

    Args:
        exc: 原始异常。

    Returns:
        str: 单行、最多 500 字的错误信息。
    """
    return re.sub(r"\s+", " ", str(exc)).strip()[:500] or exc.__class__.__name__


def _cleanup_export_files(export_id: int) -> None:
    """清理指定导出 ID 的全部临时和最终图片。

    Args:
        export_id: 导出记录 ID。

    Returns:
        None
    """
    for path in config.EXPORTS_DIR.glob(f"export_{export_id}*.png"):
        path.unlink(missing_ok=True)


def run_export(export_id: int) -> None:
    """基于冻结快照执行 PNG 导出。

    Args:
        export_id: ``ExportRecord.id``。

    Returns:
        None
    """
    db = SessionLocal()
    try:
        record = db.get(ExportRecord, export_id)
        if record is None or record.status == "done":
            return
        snapshot = record.snapshot
        if snapshot is None:
            dialogue = db.get(Dialogue, record.dialogue_id)
            if dialogue is None:
                raise RuntimeError("对话不存在")
            snapshot = create_snapshot(dialogue)
            record.snapshot = snapshot
            db.commit()

        device = get_device(record.device_id)
        html = render_snapshot_html(
            snapshot,
            record.device_id,
            inline_assets=True,
            export_mode=True,
        )
        _cleanup_export_files(export_id)
        output = config.EXPORTS_DIR / f"export_{export_id}.png"
        screenshot = _screenshot(
            html,
            device["viewport"],
            record.scale,
            output,
            scroll_pages=True,
        )
        pages = screenshot.pages or _paginate(
            screenshot,
            record.scale,
            output_size=_output_size_for_device(device, record.scale),
        )
        record.files = [path.name for path in pages]
        record.status = "done"
        record.error = None
        record.finished_at = utcnow()
        db.commit()
    except Exception as exc:
        db.rollback()
        _cleanup_export_files(export_id)
        record = db.get(ExportRecord, export_id)
        if record is not None:
            record.status = "failed"
            record.error = _safe_error(exc)
            record.files = None
            record.finished_at = utcnow()
            db.commit()
    finally:
        db.close()
