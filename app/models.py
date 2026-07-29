"""ORM 数据模型。

四张业务表 + 一张导出记录表，字段均带 comment 注释（SQLite 本身不持久化
comment，但注释会保留在模型定义中作为唯一权威的字段文档）。

时间约定：所有时间字段存 UTC naive datetime，展示时由前端/模板转换。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    """返回当前 UTC 时间（naive，秒级足够）。

    Returns:
        datetime: 当前 UTC 时间。
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def utcnow_aware() -> datetime:
    """返回带 UTC 时区的当前时间。

    Returns:
        datetime: 当前 UTC 时间，包含时区信息。
    """
    return datetime.now(timezone.utc)


# PostgreSQL 使用 JSONB，SQLite 兼容和测试环境使用普通 JSON。
JSON_DOCUMENT = JSON().with_variant(JSONB(), "postgresql")


class AppUser(Base):
    """轻量用户空间：标识数据归属，不承担密码登录或权限认证。"""

    __tablename__ = "app_user"

    key: Mapped[str] = mapped_column(
        String(80), primary_key=True, comment="用户输入并由浏览器持久化的唯一标识"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, comment="首次登记时间（UTC）"
    )


class Dialogue(Base):
    """对话主表：一段完整的仿真聊天。"""

    __tablename__ = "dialogue"
    __table_args__ = (
        CheckConstraint("ui_type IN ('wechat', 'wecom')", name="ck_dialogue_ui_type"),
        CheckConstraint(
            "gen_status IN ('none', 'pending', 'done', 'failed')",
            name="ck_dialogue_gen_status",
        ),
        CheckConstraint(
            "review_status IN ('draft', 'approved')",
            name="ck_dialogue_review_status",
        ),
        CheckConstraint("revision >= 1", name="ck_dialogue_revision"),
        CheckConstraint(
            "message_font_size IS NULL OR message_font_size BETWEEN 12 AND 36",
            name="ck_dialogue_message_font_size",
        ),
        CheckConstraint(
            "message_font_family IS NULL OR message_font_family IN "
            "('system', 'pingfang', 'yahei', 'heiti', 'songti', 'kaiti', 'milanting')",
            name="ck_dialogue_message_font_family",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, comment="主键，自增 ID"
    )
    owner_key: Mapped[str] = mapped_column(
        String(80), nullable=False, index=True, comment="所属用户标识"
    )
    title: Mapped[str] = mapped_column(
        String(200), default="未命名对话", comment="对话标题，仅列表展示用"
    )
    self_name: Mapped[str] = mapped_column(
        String(80), default="我方", comment="我方显示名称，用于引用我方消息时展示"
    )
    ui_type: Mapped[str] = mapped_column(
        String(10), default="wechat", comment="界面类型：wechat=个微 / wecom=企微"
    )
    device_id: Mapped[str] = mapped_column(
        String(40), default="iphone15pro", comment="机型预设 ID，对应 devices.json"
    )
    self_avatar: Mapped[str | None] = mapped_column(
        String(300), nullable=True, comment="我方头像素材相对路径，空则用默认占位图"
    )
    customer_avatar: Mapped[str | None] = mapped_column(
        String(300), nullable=True, comment="客户头像素材相对路径，空则用默认占位图"
    )
    chat_background: Mapped[str | None] = mapped_column(
        String(300),
        nullable=True,
        comment="个微聊天区背景图素材相对路径；空则使用默认纯色背景",
    )
    status_bar: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
        comment=(
            "对话级手机状态栏设置："
            "{network,carrier,wifi,battery}；时间取系统当前时间，空则使用机型默认值"
        ),
    )
    message_font_size: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment=(
            "聊天消息正文字号（px），范围 12-36；空值使用界面默认字号：个微 17、企微 16"
        ),
    )
    message_font_family: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
        comment=(
            "聊天消息字体键：system/pingfang/yahei/heiti/songti/kaiti/milanting；"
            "空值使用小米兰亭 Pro"
        ),
    )
    self_badge: Mapped[str | None] = mapped_column(
        String(40), nullable=True, comment="历史兼容字段；当前版本不再编辑或渲染"
    )
    direction: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="创建该对话时运营提交的对话方向原文，手工创建时为空"
    )
    gen_status: Mapped[str] = mapped_column(
        String(10),
        default="none",
        comment="AI 生成状态：none=手工创建 / pending=生成中 / done=完成 / failed=失败",
    )
    gen_error: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="生成失败时的错误摘要，供前端展示"
    )
    revision: Mapped[int] = mapped_column(
        Integer,
        default=1,
        comment="乐观锁修订号；任意对话或消息修改成功后递增",
    )
    review_status: Mapped[str] = mapped_column(
        String(12),
        default="draft",
        comment="人工审核状态：draft=可编辑 / approved=已确认不可直接编辑",
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        comment="人工确认时间（UTC）；draft 状态为空",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, comment="创建时间（UTC）"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utcnow,
        onupdate=utcnow,
        comment="最后更新时间（UTC）",
    )

    #: 该对话下的全部消息，按 sort 升序
    messages: Mapped[list["Message"]] = relationship(
        back_populates="dialogue",
        cascade="all, delete-orphan",
        order_by="Message.sort",
    )


class Message(Base):
    """消息表：对话中的一条文本、图片、引用回复或小程序卡片消息。"""

    __tablename__ = "message"
    __table_args__ = (
        UniqueConstraint("dialogue_id", "sort", name="uq_message_dialogue_sort"),
        CheckConstraint("role IN ('self', 'customer')", name="ck_message_role"),
        CheckConstraint(
            "msg_type IN ('text', 'image', 'miniprogram')", name="ck_message_type"
        ),
        CheckConstraint("sort > 0", name="ck_message_sort"),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, comment="主键，自增 ID"
    )
    dialogue_id: Mapped[int] = mapped_column(
        ForeignKey("dialogue.id", ondelete="CASCADE"),
        index=True,
        comment="所属对话 ID，级联删除",
    )
    sort: Mapped[int] = mapped_column(
        Integer, comment="排序值，按 1024 步长递增，便于中间插入"
    )
    role: Mapped[str] = mapped_column(
        String(10), comment="发送方：self=我方 / customer=客户"
    )
    msg_type: Mapped[str] = mapped_column(
        String(20),
        default="text",
        comment="消息类型：text=文本 / image=图片 / miniprogram=小程序卡片",
    )
    content: Mapped[str] = mapped_column(
        Text,
        default="",
        comment="消息内容：文本消息存正文，图片消息存受管素材路径，小程序卡片为空串",
    )
    quote_author: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        comment="引用消息作者显示名；未引用其他消息时为空",
    )
    quote_content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="被引用消息摘要快照：文字正文、[图片] 或小程序卡片标题",
    )
    quote_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("message.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="被引用的原消息 ID；原消息删除后保留引用文字快照",
    )
    card: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
        comment=(
            "小程序卡片数据，仅 msg_type=miniprogram 时有值："
            "{brand:品牌名, logo:Logo素材路径, title:卡片标题, image:产品图素材路径, footer:底栏文字}"
        ),
    )
    sent_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, comment="消息发送时间（UTC），用于渲染时派生时间标签"
    )
    avatar_override: Mapped[str | None] = mapped_column(
        String(300), nullable=True, comment="单条消息头像覆盖路径，空则用对话级头像"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utcnow,
        onupdate=utcnow,
        comment="消息最后更新时间（UTC）",
    )

    #: 反向引用所属对话
    dialogue: Mapped[Dialogue] = relationship(back_populates="messages")

    @property
    def dialogue_revision(self) -> int:
        """返回所属对话的当前修订号。

        Returns:
            int: ``dialogue.revision``，用于前端继续提交乐观锁版本。
        """
        return self.dialogue.revision


class Asset(Base):
    """素材表：上传的头像、消息图片、卡片产品图和品牌 Logo。"""

    __tablename__ = "asset"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('avatar', 'message_image', 'card_image', 'logo', 'sticker')",
            name="ck_asset_kind",
        ),
        UniqueConstraint("path", name="uq_asset_path"),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, comment="主键，自增 ID"
    )
    owner_key: Mapped[str] = mapped_column(
        String(80), nullable=False, index=True, comment="所属用户标识"
    )
    kind: Mapped[str] = mapped_column(
        String(20),
        comment=(
            "素材类型：avatar=头像 / message_image=聊天图片 / "
            "card_image=卡片产品图 / logo=品牌Logo / sticker=图片表情包"
        ),
    )
    filename: Mapped[str] = mapped_column(
        String(300), comment="原始文件名，仅展示用，不参与路径拼接"
    )
    path: Mapped[str] = mapped_column(
        String(300), comment="相对 data/assets 的存储文件名（UUID 命名，防路径穿越）"
    )
    mime_type: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="服务端完整解码后确认的 MIME 类型"
    )
    size_bytes: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="规范化后文件字节数"
    )
    width: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="规范化后图片宽度（像素）"
    )
    height: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="规范化后图片高度（像素）"
    )
    sha256: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="规范化后文件 SHA-256"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, comment="上传时间（UTC）"
    )


class QuickReply(Base):
    """全局快捷消息话术，可在消息编辑器中选择并复用。"""

    __tablename__ = "quick_reply"
    __table_args__ = (
        UniqueConstraint("owner_key", "content", name="uq_quick_reply_owner_content"),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, comment="主键，自增 ID"
    )
    owner_key: Mapped[str] = mapped_column(
        String(80), nullable=False, index=True, comment="所属用户标识"
    )
    content: Mapped[str] = mapped_column(
        Text, comment="快捷消息正文，用户空间内去重"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, comment="创建时间（UTC）"
    )


class CorpusDoc(Base):
    """知识库文档表：已上传的私域语料文件及其索引状态。"""

    __tablename__ = "corpus_doc"
    __table_args__ = (
        CheckConstraint(
            "fmt IN ('txt', 'csv', 'docx', 'xls', 'xlsx')",
            name="ck_corpus_fmt",
        ),
        CheckConstraint(
            "status IN ('indexing', 'ready', 'failed')", name="ck_corpus_status"
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, comment="主键，自增 ID"
    )
    owner_key: Mapped[str] = mapped_column(
        String(80), nullable=False, index=True, comment="所属用户标识"
    )
    filename: Mapped[str] = mapped_column(
        String(300), comment="原始文件名，仅展示用"
    )
    path: Mapped[str] = mapped_column(
        String(300), comment="相对 data/corpus 的存储文件名（UUID 命名）"
    )
    fmt: Mapped[str] = mapped_column(
        String(10), comment="文件格式：txt / csv / docx / xls / xlsx"
    )
    status: Mapped[str] = mapped_column(
        String(10),
        default="indexing",
        comment="索引状态：indexing=向量化中 / ready=可检索 / failed=失败",
    )
    error: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="索引失败时的错误摘要"
    )
    chunk_count: Mapped[int] = mapped_column(
        Integer, default=0, comment="切片数量，索引完成后写入"
    )
    sha256: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="原始上传文件 SHA-256，用于去重"
    )
    index_version: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="切片与向量算法版本"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, comment="上传时间（UTC）"
    )


class KnowledgeDocument(Base):
    """知识库文档表：清洗、索引和发布状态的唯一事实来源。"""

    __tablename__ = "kb_document"
    __table_args__ = (
        CheckConstraint(
            "fmt IN ('txt', 'csv', 'docx', 'xls', 'xlsx')",
            name="ck_kb_document_fmt",
        ),
        CheckConstraint(
            "status IN ('uploaded', 'processing', 'ready', 'failed', "
            "'reindexing', 'deleting', 'deleted')",
            name="ck_kb_document_status",
        ),
        CheckConstraint("progress >= 0 AND progress <= 100", name="ck_kb_progress"),
        Index("ix_kb_document_status_created", "status", "created_at"),
        Index(
            "ux_kb_document_sha256_active",
            "owner_key",
            "sha256",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4, comment="文档 UUID 主键"
    )
    owner_key: Mapped[str] = mapped_column(
        String(80), nullable=False, index=True, comment="所属用户标识"
    )
    filename: Mapped[str] = mapped_column(
        String(300), comment="上传时原始文件名，仅用于展示"
    )
    storage_uri: Mapped[str] = mapped_column(
        Text, comment="原文件本地相对路径或对象存储 URI"
    )
    fmt: Mapped[str] = mapped_column(
        String(20), comment="文件格式：txt / csv / docx / xls / xlsx"
    )
    mime_type: Mapped[str | None] = mapped_column(
        String(100), nullable=True, comment="服务端检测后的 MIME 类型"
    )
    size_bytes: Mapped[int] = mapped_column(
        BigInteger, comment="原始上传文件字节数"
    )
    sha256: Mapped[str] = mapped_column(
        String(64), comment="原始上传文件 SHA-256，用于活动文档去重"
    )
    status: Mapped[str] = mapped_column(
        String(20), default="uploaded", comment="文档业务状态"
    )
    current_stage: Mapped[str | None] = mapped_column(
        String(20), nullable=True, comment="当前阶段：validate/parse/clean/chunk/persist/embed/index/publish"
    )
    progress: Mapped[int] = mapped_column(
        SmallInteger, default=0, comment="处理进度，范围 0～100"
    )
    parser_version: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="解析器版本"
    )
    cleaning_version: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="清洗规则版本"
    )
    chunking_version: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="切片规则版本"
    )
    index_version: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True, comment="当前已发布索引版本"
    )
    embedding_model: Mapped[str | None] = mapped_column(
        String(100), nullable=True, comment="已发布索引使用的 Embedding 模型"
    )
    embedding_dimensions: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="已发布索引的向量维度"
    )
    chunk_count: Mapped[int] = mapped_column(
        Integer, default=0, comment="已发布的有效切片数量"
    )
    token_count: Mapped[int] = mapped_column(
        Integer, default=0, comment="已发布清洗语料的估算 token 总数"
    )
    error_code: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="失败错误码"
    )
    error: Mapped[str | None] = mapped_column(
        String(1000), nullable=True, comment="脱敏后的失败摘要"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, comment="创建时间（UTC）"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow_aware,
        onupdate=utcnow_aware,
        comment="最后更新时间（UTC）",
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="软删除完成时间（UTC）"
    )

    jobs: Mapped[list["KnowledgeIngestJob"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    chunks: Mapped[list["KnowledgeChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class KnowledgeIngestJob(Base):
    """知识库任务表：支持持久化领取、重试和 Worker 崩溃恢复。"""

    __tablename__ = "kb_ingest_job"
    __table_args__ = (
        CheckConstraint(
            "job_type IN ('ingest', 'reindex', 'delete')", name="ck_kb_job_type"
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'retry', 'done', 'failed')",
            name="ck_kb_job_status",
        ),
        CheckConstraint("progress >= 0 AND progress <= 100", name="ck_kb_job_progress"),
        Index("ix_kb_job_claim", "status", "run_after", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4, comment="任务 UUID 主键"
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("kb_document.id", ondelete="CASCADE"),
        index=True,
        comment="所属知识库文档 ID",
    )
    job_type: Mapped[str] = mapped_column(
        String(20), default="ingest", comment="任务类型：ingest/reindex/delete"
    )
    target_index_version: Mapped[str] = mapped_column(
        String(100), comment="任务目标索引版本，用于幂等控制"
    )
    status: Mapped[str] = mapped_column(
        String(20), default="pending", comment="任务执行状态"
    )
    current_stage: Mapped[str | None] = mapped_column(
        String(20), nullable=True, comment="任务当前处理阶段"
    )
    progress: Mapped[int] = mapped_column(
        SmallInteger, default=0, comment="任务进度，范围 0～100"
    )
    attempt: Mapped[int] = mapped_column(
        Integer, default=0, comment="已经尝试执行的次数"
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, default=5, comment="最大尝试次数"
    )
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, comment="下次允许执行时间（UTC）"
    )
    worker_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, comment="当前领取任务的 Worker 标识"
    )
    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="任务领取时间（UTC）"
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="Worker 最近心跳时间（UTC）"
    )
    error_code: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="失败错误码"
    )
    error: Mapped[str | None] = mapped_column(
        String(1000), nullable=True, comment="脱敏后的任务错误摘要"
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="首次开始时间（UTC）"
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="任务完成时间（UTC）"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, comment="任务创建时间（UTC）"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow_aware,
        onupdate=utcnow_aware,
        comment="任务更新时间（UTC）",
    )

    document: Mapped[KnowledgeDocument] = relationship(back_populates="jobs")


class KnowledgeChunk(Base):
    """知识库切片表：保存清洗正文、向量文本及来源定位。"""

    __tablename__ = "kb_chunk"
    __table_args__ = (
        CheckConstraint(
            "corpus_type IN ('style', 'product', 'case', 'snippet')",
            name="ck_kb_chunk_corpus_type",
        ),
        UniqueConstraint(
            "document_id", "index_version", "chunk_no", name="uq_kb_chunk_version_no"
        ),
        Index("ix_kb_chunk_document_version", "document_id", "index_version"),
        Index("ix_kb_chunk_content_hash", "content_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        comment="切片 UUID，同时作为 Qdrant Point ID",
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("kb_document.id", ondelete="CASCADE"),
        comment="所属知识库文档 ID",
    )
    chunk_no: Mapped[int] = mapped_column(Integer, comment="文档版本内切片序号")
    corpus_type: Mapped[str] = mapped_column(
        String(20), default="snippet", comment="语料类型：style/product/case/snippet"
    )
    content: Mapped[str] = mapped_column(Text, comment="清洗后的完整正文")
    embedding_text: Mapped[str] = mapped_column(
        Text, comment="实际提交给 Embedding 模型的文本"
    )
    token_count: Mapped[int] = mapped_column(Integer, comment="切片估算 token 数")
    content_hash: Mapped[str] = mapped_column(
        String(64), comment="清洗正文 SHA-256"
    )
    source_locator: Mapped[dict] = mapped_column(
        JSON_DOCUMENT, default=dict, comment="工作表、行号、段落号或消息范围"
    )
    chunk_metadata: Mapped[dict] = mapped_column(
        "metadata", JSON_DOCUMENT, default=dict, comment="场景、产品、角色和 persona 等元数据"
    )
    duplicate_of_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("kb_chunk.id", ondelete="SET NULL"),
        nullable=True,
        comment="近似重复内容对应的主切片 ID",
    )
    is_canonical: Mapped[bool] = mapped_column(
        Boolean, default=True, comment="是否为需要写入向量库的主切片"
    )
    index_version: Mapped[str] = mapped_column(
        String(100), comment="切片所属索引版本"
    )
    qdrant_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="最近成功同步 Qdrant 时间（UTC）"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, comment="切片创建时间（UTC）"
    )

    document: Mapped[KnowledgeDocument] = relationship(back_populates="chunks")


class KnowledgeCleaningRun(Base):
    """清洗报告表：记录规则版本、统计、告警与可追溯结果。"""

    __tablename__ = "kb_cleaning_run"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4, comment="清洗运行 UUID"
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("kb_document.id", ondelete="CASCADE"),
        index=True,
        comment="所属知识库文档 ID",
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("kb_ingest_job.id", ondelete="CASCADE"),
        unique=True,
        comment="所属清洗任务 ID",
    )
    parser_version: Mapped[str] = mapped_column(String(50), comment="解析器版本")
    cleaning_version: Mapped[str] = mapped_column(String(50), comment="清洗规则版本")
    chunking_version: Mapped[str] = mapped_column(String(50), comment="切片规则版本")
    input_units: Mapped[int] = mapped_column(Integer, default=0, comment="解析输入单元数")
    output_units: Mapped[int] = mapped_column(Integer, default=0, comment="清洗后有效单元数")
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, comment="生成切片数")
    filtered_count: Mapped[int] = mapped_column(Integer, default=0, comment="被质量规则过滤的单元数")
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0, comment="重复切片数量")
    redaction_stats: Mapped[dict] = mapped_column(
        JSON_DOCUMENT, default=dict, comment="按隐私类型统计的脱敏命中数量"
    )
    filter_stats: Mapped[dict] = mapped_column(
        JSON_DOCUMENT, default=dict, comment="按原因统计的内容过滤数量"
    )
    warnings: Mapped[list] = mapped_column(
        JSON_DOCUMENT, default=list, comment="不包含原始隐私值的清洗告警"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, comment="清洗报告创建时间（UTC）"
    )


class KnowledgeIndexOutbox(Base):
    """索引事件表：保证 PostgreSQL 与 Qdrant 最终一致。"""

    __tablename__ = "kb_index_outbox"
    __table_args__ = (
        CheckConstraint(
            "operation IN ('upsert', 'delete', 'publish')", name="ck_kb_outbox_operation"
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'done', 'failed')", name="ck_kb_outbox_status"
        ),
        Index("ix_kb_outbox_pending", "status", "run_after"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4, comment="事件 UUID 主键"
    )
    operation: Mapped[str] = mapped_column(
        String(20), comment="Qdrant 操作：upsert/delete/publish"
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), index=True, comment="目标知识库文档 ID"
    )
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, comment="单切片操作的切片 ID"
    )
    index_version: Mapped[str] = mapped_column(String(100), comment="目标索引版本")
    status: Mapped[str] = mapped_column(
        String(20), default="pending", comment="事件处理状态"
    )
    attempt: Mapped[int] = mapped_column(Integer, default=0, comment="已尝试次数")
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, comment="下次执行时间（UTC）"
    )
    error: Mapped[str | None] = mapped_column(
        String(1000), nullable=True, comment="脱敏后的失败摘要"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow_aware, comment="事件创建时间（UTC）"
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="事件完成时间（UTC）"
    )


class ExportRecord(Base):
    """导出记录表：一次渲染导出作业及其产物。"""

    __tablename__ = "export_record"
    __table_args__ = (
        CheckConstraint("scale IN (2, 3)", name="ck_export_scale"),
        CheckConstraint(
            "status IN ('pending', 'done', 'failed')", name="ck_export_status"
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, comment="主键，自增 ID"
    )
    owner_key: Mapped[str] = mapped_column(
        String(80), nullable=False, index=True, comment="所属用户标识"
    )
    dialogue_id: Mapped[int] = mapped_column(
        ForeignKey("dialogue.id", ondelete="CASCADE"),
        index=True,
        comment="来源对话 ID",
    )
    device_id: Mapped[str] = mapped_column(
        String(40), comment="导出时使用的机型预设 ID"
    )
    scale: Mapped[int] = mapped_column(
        Integer, default=3, comment="分辨率倍数（device_scale_factor），2 或 3"
    )
    status: Mapped[str] = mapped_column(
        String(10),
        default="pending",
        comment="导出状态：pending=排队/执行中 / done=完成 / failed=失败",
    )
    error: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="导出失败时的错误摘要"
    )
    files: Mapped[list | None] = mapped_column(
        JSON, nullable=True, comment="产物文件名列表（相对 data/exports），长图分页时为多张"
    )
    snapshot: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
        comment="创建导出时冻结的完整对话快照；后台渲染不得再读取可变消息",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, comment="创建时间（UTC）"
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="导出完成或失败时间（UTC）"
    )
