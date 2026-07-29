"""Pydantic 请求与响应模型。

约定：

- ``XxxIn``：创建或命令请求体；
- ``XxxPatch``：部分更新请求体，使用 ``model_fields_set`` 区分“未传”与“传 null”；
- ``XxxOut``：响应体；
- 所有写请求默认拒绝未知字段，避免前端拼错字段后被静默忽略。
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

UIType = Literal["wechat", "wecom"]
MessageRole = Literal["self", "customer"]
MessageType = Literal["text", "image", "miniprogram"]
AssetKind = Literal["avatar", "message_image", "card_image", "logo", "sticker"]
MessageFontFamily = Literal[
    "system", "pingfang", "yahei", "heiti", "songti", "kaiti", "milanting"
]
StatusNetwork = Literal["4G", "5G", "5GA", "5G+"]

_ASSET_PATH_RE = re.compile(
    r"^/static/assets/[0-9a-f]{32}\.(?:png|jpe?g|webp)$", re.IGNORECASE
)


class StrictIn(BaseModel):
    """所有写请求的严格基类。"""

    model_config = ConfigDict(extra="forbid")


class UserSessionIn(StrictIn):
    """首次访问时提交的轻量用户标识。"""

    user_id: str = Field(min_length=1, max_length=80)


class UserSessionOut(BaseModel):
    """已规范化并持久化的用户会话。"""

    user_id: str
    claimed_legacy_data: bool = False


def validate_asset_path(value: str | None) -> str | None:
    """校验素材引用只能指向本站受管静态目录。

    Args:
        value: 待校验路径；``None`` 表示未绑定素材。

    Returns:
        str | None: 通过校验的原值。

    Raises:
        ValueError: 路径不是受管素材 URL。
    """
    if value is None:
        return None
    if not _ASSET_PATH_RE.fullmatch(value):
        raise ValueError("素材路径必须来自 /static/assets 下的已上传文件")
    return value


def _validate_device_id(value: str | None) -> str | None:
    """校验机型预设 ID。

    Args:
        value: 机型 ID；``None`` 表示沿用现值。

    Returns:
        str | None: 通过校验的原值。

    Raises:
        ValueError: 机型不存在。
    """
    if value is None:
        return None
    from app.devices import has_device

    if not has_device(value):
        raise ValueError(f"未知机型预设：{value}")
    return value


def _as_utc_naive(value: datetime | None) -> datetime | None:
    """把带时区时间转换为 UTC naive，兼容项目当前 SQLite 约定。

    Args:
        value: Pydantic 已解析的时间。

    Returns:
        datetime | None: UTC naive 时间；输入为空时返回 ``None``。
    """
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _validate_self_name(value: str | None) -> str | None:
    """校验并清理我方显示名称。

    Args:
        value: 待校验名称；``None`` 表示补丁请求未设置该字段。

    Returns:
        str | None: 去除首尾空白后的名称或 ``None``。

    Raises:
        ValueError: 名称只包含空白字符。
    """
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        raise ValueError("我方名称不能为空")
    return normalized


def _validate_message_font_family(value: str | None) -> str | None:
    """校验聊天预览字体键。

    Args:
        value: 字体键；空串视为清除。

    Returns:
        str | None: 合法字体键或 ``None``。

    Raises:
        ValueError: 字体键不在白名单内。
    """
    from app.fonts import normalize_message_font_family

    return normalize_message_font_family(value)


def _validate_customer_name(value: str) -> str:
    """校验并清理客户名称。

    Args:
        value: 待校验客户名称。

    Returns:
        str: 去除首尾空白后的名称。

    Raises:
        ValueError: 名称只包含空白字符。
    """
    normalized = value.strip()
    if not normalized:
        raise ValueError("客户名称不能为空")
    return normalized


class Card(StrictIn):
    """小程序卡片数据。"""

    brand: str = Field(
        default="品牌名", min_length=1, max_length=80, description="卡片头部品牌名"
    )
    logo: str | None = Field(
        default=None, max_length=300, description="品牌 Logo 受管素材路径"
    )
    title: str = Field(min_length=1, max_length=500, description="卡片标题文案")
    image: str | None = Field(
        default=None, max_length=300, description="产品大图受管素材路径"
    )
    footer: str = Field(
        default="小程序", min_length=1, max_length=40, description="卡片底栏文字"
    )

    _logo_path = field_validator("logo")(validate_asset_path)
    _image_path = field_validator("image")(validate_asset_path)


class StatusBarSettings(StrictIn):
    """对话级手机状态栏显示设置。"""

    network: StatusNetwork = Field(default="5G", description="蜂窝网络类型")
    carrier: str = Field(default="", max_length=30, description="运营商名称；空值隐藏")
    wifi: bool = Field(default=False, description="是否显示 Wi-Fi 图标")
    battery: int = Field(default=80, ge=0, le=100, description="电池电量百分比")

    @field_validator("carrier")
    @classmethod
    def normalize_carrier(cls, value: str) -> str:
        """清理运营商名称首尾空白。

        Args:
            value: 原始运营商名称。

        Returns:
            str: 清理后的运营商名称。
        """
        return value.strip()


class StatusBarSettingsOut(BaseModel):
    """状态栏响应数据；自动忽略历史版本已经废弃的设置。"""

    network: StatusNetwork = Field(default="5G", description="蜂窝网络类型")
    carrier: str = Field(default="", max_length=30, description="运营商名称；空值隐藏")
    wifi: bool = Field(default=False, description="是否显示 Wi-Fi 图标")
    battery: int = Field(default=80, ge=0, le=100, description="电池电量百分比")


class MessageIn(StrictIn):
    """追加消息请求体。"""

    role: MessageRole = Field(description="发送方：self / customer")
    msg_type: MessageType = Field(default="text", description="消息类型")
    content: str = Field(
        default="",
        max_length=500,
        description="文本正文；图片消息为受管素材路径；小程序消息为空串",
    )
    quote_author: str | None = Field(
        default=None, min_length=1, max_length=200, description="引用消息作者显示名"
    )
    quote_content: str | None = Field(
        default=None, min_length=1, max_length=500, description="被引用消息摘要快照"
    )
    quote_message_id: int | None = Field(
        default=None, ge=1, description="被引用的文字、图片或小程序消息 ID"
    )
    card: Card | None = Field(
        default=None, description="小程序卡片数据，msg_type=miniprogram 时必填"
    )
    sent_at: datetime | None = Field(
        default=None, description="发送时间（UTC）；为空时自动取上一条 +1 分钟"
    )
    base_revision: int | None = Field(
        default=None, ge=1, description="对话乐观锁版本；为空仅兼容旧客户端"
    )

    _sent_at_utc = field_validator("sent_at")(_as_utc_naive)

    @model_validator(mode="after")
    def validate_message_shape(self) -> "MessageIn":
        """校验文本、图片与小程序消息的字段组合。

        Returns:
            MessageIn: 校验通过的当前模型。

        Raises:
            ValueError: 消息字段组合无效。
        """
        if self.msg_type == "text":
            if not self.content.strip():
                raise ValueError("文本消息内容不能为空")
            if self.card is not None:
                raise ValueError("文本消息不能携带 card")
            if self.quote_message_id is None:
                has_quote_author = bool(self.quote_author and self.quote_author.strip())
                has_quote_content = bool(self.quote_content and self.quote_content.strip())
                if has_quote_author != has_quote_content:
                    raise ValueError("引用作者和引用内容必须同时填写")
                if has_quote_author and has_quote_content:
                    self.quote_author = self.quote_author.strip()
                    self.quote_content = self.quote_content.strip()
                elif self.quote_author is not None or self.quote_content is not None:
                    self.quote_author = None
                    self.quote_content = None
        elif self.msg_type == "image":
            if self.card is not None:
                raise ValueError("图片消息不能携带 card")
            self.content = validate_asset_path(self.content) or ""
            if self.quote_message_id is None:
                has_quote_author = bool(self.quote_author and self.quote_author.strip())
                has_quote_content = bool(self.quote_content and self.quote_content.strip())
                if has_quote_author != has_quote_content:
                    raise ValueError("引用作者和引用内容必须同时填写")
                if has_quote_author and has_quote_content:
                    self.quote_author = self.quote_author.strip()
                    self.quote_content = self.quote_content.strip()
                elif self.quote_author is not None or self.quote_content is not None:
                    self.quote_author = None
                    self.quote_content = None
        else:
            if self.role != "self":
                raise ValueError("小程序卡片仅允许由我方发送")
            if self.card is None:
                raise ValueError("小程序消息必须提供 card")
            if (
                self.quote_author is not None
                or self.quote_content is not None
                or self.quote_message_id is not None
            ):
                raise ValueError("小程序消息不能携带引用内容")
            self.content = ""
        return self


class MessagePatch(StrictIn):
    """消息部分更新请求体。"""

    msg_type: MessageType | None = Field(
        default=None,
        description="消息类型；仅允许在 text 与 image 之间原位转换",
    )
    content: str | None = Field(
        default=None,
        max_length=500,
        description="文本正文或图片消息的受管素材路径",
    )
    quote_author: str | None = Field(
        default=None, max_length=200, description="引用消息作者；与 quote_content 配对"
    )
    quote_content: str | None = Field(
        default=None, max_length=500, description="引用消息摘要；与 quote_author 配对"
    )
    quote_message_id: int | None = Field(
        default=None, ge=1, description="被引用的原消息 ID"
    )
    sent_at: datetime | None = Field(default=None, description="发送时间（UTC）")
    card: Card | None = Field(default=None, description="小程序卡片数据")
    avatar_override: str | None = Field(
        default=None, max_length=300, description="单条头像受管素材路径"
    )
    base_revision: int | None = Field(
        default=None, ge=1, description="对话乐观锁版本；为空仅兼容旧客户端"
    )

    _sent_at_utc = field_validator("sent_at")(_as_utc_naive)
    _avatar_path = field_validator("avatar_override")(validate_asset_path)


class MessageOut(BaseModel):
    """消息响应体。"""

    id: int = Field(description="消息 ID")
    sort: int = Field(description="排序值")
    role: MessageRole = Field(description="发送方")
    msg_type: MessageType = Field(description="消息类型")
    content: str = Field(description="文本内容")
    quote_author: str | None = Field(default=None, description="引用消息作者显示名")
    quote_content: str | None = Field(default=None, description="被引用消息摘要快照")
    quote_message_id: int | None = Field(default=None, description="被引用的原消息 ID")
    card: Card | None = Field(default=None, description="小程序卡片数据")
    sent_at: datetime = Field(description="发送时间（UTC）")
    avatar_override: str | None = Field(default=None, description="单条头像路径")
    dialogue_revision: int = Field(description="所属对话当前修订号")

    model_config = ConfigDict(from_attributes=True)


class ReorderMessagesIn(StrictIn):
    """整段消息重新排序请求体。"""

    message_ids: list[int] = Field(
        min_length=1, max_length=100, description="排序后的完整消息 ID 列表"
    )
    base_revision: int = Field(ge=1, description="对话乐观锁版本")

    @field_validator("message_ids")
    @classmethod
    def unique_message_ids(cls, value: list[int]) -> list[int]:
        """保证排序列表没有重复 ID。

        Args:
            value: 消息 ID 列表。

        Returns:
            list[int]: 通过校验的列表。

        Raises:
            ValueError: 列表包含重复 ID。
        """
        if len(value) != len(set(value)):
            raise ValueError("message_ids 不能包含重复项")
        return value


class TimelineUpdateIn(StrictIn):
    """修改单条时间并可同步平移后续消息。"""

    message_id: int = Field(description="目标消息 ID")
    sent_at: datetime = Field(description="新的发送时间（UTC）")
    shift_following: bool = Field(default=False, description="是否平移后续消息")
    base_revision: int = Field(ge=1, description="对话乐观锁版本")

    _sent_at_utc = field_validator("sent_at")(_as_utc_naive)


class MutationOut(BaseModel):
    """无实体写操作的统一响应体。"""

    ok: bool = Field(default=True, description="操作是否成功")
    dialogue_revision: int = Field(description="操作后的对话修订号")


class DialogueIn(StrictIn):
    """新建对话请求体。"""

    title: str = Field(
        default="未命名对话", min_length=1, max_length=200, description="对话标题"
    )
    self_name: str = Field(
        default="我方", min_length=1, max_length=80, description="我方显示名称"
    )
    ui_type: UIType = Field(default="wechat", description="界面类型")
    device_id: str = Field(default="iphone15pro", min_length=1, max_length=40)
    status_bar: StatusBarSettings | None = Field(
        default=None, description="状态栏覆盖设置；为空使用机型默认值"
    )
    message_font_size: int | None = Field(
        default=None,
        ge=12,
        le=36,
        description="聊天消息正文字号（px）；为空使用当前界面默认字号",
    )
    message_font_family: MessageFontFamily | None = Field(
        default=None,
        description="聊天消息正文字体键；为空使用小米兰亭 Pro",
    )

    _device = field_validator("device_id")(_validate_device_id)
    _self_name = field_validator("self_name")(_validate_self_name)
    _message_font_family = field_validator("message_font_family")(
        _validate_message_font_family
    )


class DialoguePatch(StrictIn):
    """对话部分更新请求体；显式 ``null`` 可清空头像。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    self_name: str | None = Field(
        default=None, min_length=1, max_length=80, description="我方显示名称"
    )
    ui_type: UIType | None = Field(default=None)
    device_id: str | None = Field(default=None, min_length=1, max_length=40)
    self_avatar: str | None = Field(default=None, max_length=300)
    customer_avatar: str | None = Field(default=None, max_length=300)
    chat_background: str | None = Field(
        default=None,
        max_length=300,
        description="个微聊天背景图路径；显式 null 清除背景",
    )
    status_bar: StatusBarSettings | None = Field(
        default=None, description="状态栏覆盖设置；显式 null 恢复机型默认值"
    )
    message_font_size: int | None = Field(
        default=None,
        ge=12,
        le=36,
        description="聊天消息正文字号（px）；显式 null 恢复界面默认字号",
    )
    message_font_family: MessageFontFamily | None = Field(
        default=None,
        description="聊天消息正文字体键；显式 null 恢复小米兰亭 Pro",
    )
    base_revision: int | None = Field(
        default=None, ge=1, description="对话乐观锁版本；为空仅兼容旧客户端"
    )

    _device = field_validator("device_id")(_validate_device_id)
    _self_name = field_validator("self_name")(_validate_self_name)
    _self_avatar = field_validator("self_avatar")(validate_asset_path)
    _customer_avatar = field_validator("customer_avatar")(validate_asset_path)
    _chat_background = field_validator("chat_background")(validate_asset_path)
    _message_font_family = field_validator("message_font_family")(
        _validate_message_font_family
    )


class DialogueOut(BaseModel):
    """对话响应体（列表用，不含消息）。"""

    id: int
    title: str
    self_name: str
    ui_type: UIType
    device_id: str
    self_avatar: str | None = None
    customer_avatar: str | None = None
    chat_background: str | None = None
    status_bar: StatusBarSettingsOut | None = None
    message_font_size: int | None = Field(
        default=None, description="聊天消息正文字号（px）；空值表示使用界面默认值"
    )
    message_font_family: MessageFontFamily | None = Field(
        default=None, description="聊天消息正文字体键；空值表示小米兰亭 Pro"
    )
    gen_status: Literal["none", "pending", "done", "failed"]
    gen_error: str | None = None
    revision: int
    review_status: Literal["draft", "approved"]
    approved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DialogueDetailOut(DialogueOut):
    """对话详情响应体（含全部消息）。"""

    messages: list[MessageOut] = Field(default_factory=list, description="按 sort 升序")


class ApproveDialogueIn(StrictIn):
    """确认或重新打开对话请求体。"""

    base_revision: int = Field(ge=1, description="对话乐观锁版本")


class GenerateIn(StrictIn):
    """提交生成方向请求体。"""

    direction: str = Field(min_length=5, max_length=4000, description="对话方向")
    customer_name: str = Field(
        min_length=1, max_length=200, description="客户名称，写入对话标题"
    )
    self_name: str = Field(
        min_length=1, max_length=80, description="我方显示名称"
    )
    ui_type: UIType = Field(default="wechat")
    device_id: str = Field(default="iphone15pro", max_length=40)
    message_count: int = Field(default=12, ge=2, le=100)
    time_span_minutes: int = Field(default=60, ge=1, le=10080)
    start_at: datetime | None = Field(default=None, description="起始 UTC 时间")

    _device = field_validator("device_id")(_validate_device_id)
    _start_at_utc = field_validator("start_at")(_as_utc_naive)
    _customer_name = field_validator("customer_name")(_validate_customer_name)
    _self_name = field_validator("self_name")(_validate_self_name)


class GenerateOut(BaseModel):
    """提交生成后的响应体。"""

    dialogue_id: int


class GenerateStatusOut(BaseModel):
    """生成状态轮询响应体。"""

    status: Literal["pending", "done", "failed"]
    error: str | None = None
    rag_hit: bool | None = None
    rag_note: str | None = Field(
        default=None,
        description="知识库命中说明：未命中或检索失败原因（成功命中时为空）",
    )


class CorpusDocOut(BaseModel):
    """知识库文档响应体。"""

    id: uuid.UUID
    filename: str
    fmt: Literal["txt", "csv", "docx", "xls", "xlsx"]
    status: Literal[
        "uploaded",
        "processing",
        "ready",
        "failed",
        "reindexing",
        "deleting",
        "deleted",
    ]
    stage: str | None = Field(
        default=None,
        validation_alias=AliasChoices("current_stage", "stage"),
    )
    progress: int = Field(ge=0, le=100)
    error: str | None = None
    error_code: str | None = None
    chunk_count: int
    token_count: int
    size_bytes: int
    mime_type: str | None = None
    sha256: str
    index_version: str | None = None
    embedding_model: str | None = None
    embedding_dimensions: int | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CorpusChunkOut(BaseModel):
    """知识库清洗切片响应体。"""

    id: uuid.UUID
    chunk_no: int
    corpus_type: Literal["style", "product", "case", "snippet"]
    content: str
    token_count: int
    content_hash: str
    source_locator: dict
    metadata: dict = Field(
        validation_alias=AliasChoices("chunk_metadata", "metadata")
    )
    is_canonical: bool
    index_version: str

    model_config = ConfigDict(from_attributes=True)


class CorpusCleaningReportOut(BaseModel):
    """知识库清洗统计响应体。"""

    parser_version: str
    cleaning_version: str
    chunking_version: str
    input_units: int
    output_units: int
    chunk_count: int
    filtered_count: int
    duplicate_count: int
    redaction_stats: dict
    filter_stats: dict
    warnings: list
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CorpusDetailOut(CorpusDocOut):
    """知识库文档详情及最近一次清洗报告。"""

    cleaning_report: CorpusCleaningReportOut | None = None


class KnowledgeSearchIn(StrictIn):
    """知识库检索调试请求体。"""

    query: str = Field(min_length=1, max_length=2000, description="检索问题或案例方向")
    top_k: int = Field(default=6, ge=1, le=20, description="最终返回结果数量")
    corpus_types: list[Literal["style", "product", "case", "snippet"]] | None = Field(
        default=None,
        max_length=4,
        description="可选语料类型过滤",
    )


class KnowledgeSearchResultOut(BaseModel):
    """单条知识库检索命中及其可追溯来源。"""

    chunk_id: uuid.UUID = Field(description="PostgreSQL 切片 ID")
    document_id: uuid.UUID = Field(description="来源文档 ID")
    content: str = Field(description="从 PostgreSQL 读取的清洗正文")
    score: float = Field(description="Qdrant 余弦相似度")
    corpus_type: Literal["style", "product", "case", "snippet"]
    metadata: dict = Field(default_factory=dict, description="切片检索元数据")


class AssetOut(BaseModel):
    """素材响应体。"""

    id: int
    kind: AssetKind
    filename: str
    url: str
    mime_type: str | None = None
    size_bytes: int | None = None
    width: int | None = None
    height: int | None = None
    sha256: str | None = None

    model_config = ConfigDict(from_attributes=True)


class QuickReplyIn(StrictIn):
    """新增快捷消息请求体。"""

    content: str = Field(min_length=1, max_length=500, description="快捷消息正文")

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        """移除首尾空白并拒绝空话术。"""
        normalized = value.strip()
        if not normalized:
            raise ValueError("快捷消息内容不能为空")
        return normalized


class QuickReplyBulkIn(StrictIn):
    """批量新增快捷消息请求体。"""

    contents: list[str] = Field(
        min_length=1,
        max_length=200,
        description="快捷消息正文列表，最多 200 条",
    )

    @field_validator("contents")
    @classmethod
    def normalize_contents(cls, values: list[str]) -> list[str]:
        """清理空白、忽略空项并按输入顺序去重。"""
        normalized: list[str] = []
        seen: set[str] = set()
        for value in values:
            content = value.strip()
            if not content or content in seen:
                continue
            if len(content) > 500:
                raise ValueError("每条快捷消息不能超过 500 字")
            seen.add(content)
            normalized.append(content)
        if not normalized:
            raise ValueError("至少需要一条非空快捷消息")
        return normalized


class QuickReplyOut(BaseModel):
    """快捷消息响应体。"""

    id: int
    content: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class QuickReplyBulkOut(BaseModel):
    """批量新增快捷消息结果。"""

    created: list[QuickReplyOut]
    skipped_count: int


class ExportIn(StrictIn):
    """创建导出请求体。"""

    device_id: str | None = Field(default=None, max_length=40)
    scale: Literal[2, 3] = Field(default=3, description="分辨率倍数")

    _device = field_validator("device_id")(_validate_device_id)


class ExportOut(BaseModel):
    """导出记录响应体。"""

    id: int
    dialogue_id: int
    device_id: str
    scale: Literal[2, 3]
    status: Literal["pending", "done", "failed"]
    error: str | None = None
    urls: list[str] = Field(default_factory=list)
    created_at: datetime
    finished_at: datetime | None = None
