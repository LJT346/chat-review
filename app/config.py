"""全局配置模块。

所有配置项均支持通过环境变量覆盖，未设置时使用适合本机开发的默认值。
本系统为内网工具，不做身份校验，因此没有任何鉴权相关配置。
"""

from __future__ import annotations

import os
from pathlib import Path

# ── 路径配置 ──────────────────────────────────────────────────────────

#: 项目根目录（app/ 的上一级）
BASE_DIR: Path = Path(__file__).resolve().parent.parent

#: 仅从 .env 补充本机开发常用项，不覆盖进程内已显式设置的环境变量。
#: Docker 部署优先用 compose env_file 注入；此处覆盖完整业务配置以便本机 source .env。
_DOTENV_ALLOWLIST = {
    "CHAT_DATABASE_URL",
    "CHAT_AUTO_CREATE_SCHEMA",
    "CHAT_DATA_DIR",
    "CHAT_QDRANT_URL",
    "CHAT_QDRANT_API_KEY",
    "CHAT_QDRANT_TEXT_COLLECTION",
    "CHAT_QDRANT_TEXT_ALIAS",
    "CHAT_VECTOR_STORE_PROVIDER",
    "CHAT_DASHSCOPE_API_KEY",
    "CHAT_DASHSCOPE_BASE_URL",
    "CHAT_EMBEDDING_PROVIDER",
    "CHAT_EMBEDDING_BASE_URL",
    "CHAT_EMBEDDING_API_KEY",
    "CHAT_EMBEDDING_MODEL",
    "CHAT_EMBEDDING_DIMENSIONS",
    "CHAT_EMBEDDING_BATCH_SIZE",
    "CHAT_LLM_PROVIDER",
    "CHAT_LLM_BASE_URL",
    "CHAT_LLM_API_KEY",
    "CHAT_LLM_MODEL",
    "CHAT_LLM_TEMPERATURE",
    "CHAT_LLM_TIMEOUT_SECONDS",
    "CHAT_LLM_JSON_MODE",
    "CHAT_KNOWLEDGE_INLINE_JOBS",
    "CHAT_KNOWLEDGE_WORKER_MAX_ATTEMPTS",
    "CHAT_KNOWLEDGE_WORKER_HEARTBEAT_SECONDS",
    "CHAT_RAG_CANDIDATE_TOP_K",
    "CHAT_RAG_PER_DOCUMENT_LIMIT",
    "CHAT_RAG_STYLE_TOP_K",
    "CHAT_RAG_PRODUCT_TOP_K",
    "CHAT_RAG_CASE_TOP_K",
    "CHAT_RAG_SNIPPET_TOP_K",
    "CHAT_RAG_MAX_DISTANCE",
    "CHAT_RAG_INDEX_VERSION",
}


def _load_dotenv_allowlist() -> None:
    """读取项目根目录 .env 中的白名单配置（不覆盖已有环境变量）。"""
    env_path = BASE_DIR / ".env"
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key not in _DOTENV_ALLOWLIST or key in os.environ:
            continue
        os.environ[key] = value.strip().strip("'").strip('"')


_load_dotenv_allowlist()

#: 数据根目录：本地兼容数据库、素材与导出图片均存放于此
DATA_DIR: Path = Path(os.environ.get("CHAT_DATA_DIR", BASE_DIR / "data"))

#: 素材（头像 / 卡片图 / Logo）存放目录
ASSETS_DIR: Path = DATA_DIR / "assets"

#: 导出图片存放目录
EXPORTS_DIR: Path = DATA_DIR / "exports"

#: 知识库原始上传文件存放目录
CORPUS_DIR: Path = DATA_DIR / "corpus"

#: 旧版 Chroma 向量库持久化目录，仅用于迁移期间保留历史数据
CHROMA_DIR: Path = DATA_DIR / "chroma"

#: SQLite 兼容数据库文件路径；生产环境通过 CHAT_DATABASE_URL 使用 PostgreSQL
SQLITE_PATH: Path = DATA_DIR / "chat.db"

#: SQLAlchemy 数据库连接串。未配置时保留 SQLite 本地兼容，生产必须设置 PostgreSQL。
DATABASE_URL: str = os.environ.get(
    "CHAT_DATABASE_URL",
    f"sqlite:///{SQLITE_PATH}",
)

#: SQLite 本地模式自动建表；PostgreSQL 默认必须先执行 Alembic migration
AUTO_CREATE_SCHEMA: bool = os.environ.get(
    "CHAT_AUTO_CREATE_SCHEMA",
    "true" if DATABASE_URL.startswith("sqlite") else "false",
).lower() in {"1", "true", "yes"}

#: Jinja2 模板目录（机型外框 + 个微/企微聊天模板）
TEMPLATES_DIR: Path = BASE_DIR / "app" / "templates"

#: 前端静态文件目录
WEB_DIR: Path = BASE_DIR / "web"

#: 机型预设配置文件路径
DEVICES_JSON: Path = BASE_DIR / "app" / "devices.json"

# ── LLM 配置（OpenAI 兼容协议） ───────────────────────────────────────

#: LLM 提供方："openai" 走真实 API；"mock" 返回内置示例对话（无需网络/密钥，供本地联调）
LLM_PROVIDER: str = os.environ.get("CHAT_LLM_PROVIDER", "mock")

#: OpenAI 兼容接口地址，如 DeepSeek: https://api.deepseek.com/v1
LLM_BASE_URL: str = os.environ.get("CHAT_LLM_BASE_URL", "https://api.deepseek.com/v1")

#: API 密钥，LLM_PROVIDER=openai 时必填
LLM_API_KEY: str = os.environ.get("CHAT_LLM_API_KEY", "")

#: 模型名称；默认 deepseek-v4-pro（DeepSeek OpenAI 兼容接口）
LLM_MODEL: str = os.environ.get("CHAT_LLM_MODEL", "deepseek-v4-pro")

#: 生成温度：偏低保证结构稳定，保留一定口语随机性
LLM_TEMPERATURE: float = float(os.environ.get("CHAT_LLM_TEMPERATURE", "0.7"))

#: 单次 LLM HTTP 调用超时（秒）；Pro 模型结构化输出建议更长
LLM_TIMEOUT_SECONDS: float = float(os.environ.get("CHAT_LLM_TIMEOUT_SECONDS", "120"))

#: 是否请求供应商启用 JSON Object 输出模式
LLM_JSON_MODE: bool = os.environ.get("CHAT_LLM_JSON_MODE", "true").lower() in {
    "1",
    "true",
    "yes",
}

# ── Embedding / Qdrant 配置 ──────────────────────────────────────────

#: 向量化提供方：
#:   "openai" —— 走 OpenAI 兼容 embedding API（质量最好）；
#:   "hash"   —— 本地哈希降级向量（无需网络，检索质量低，仅用于离线开发联调）；
#:   "auto"   —— 配置了 EMBEDDING_API_KEY / DASHSCOPE_API_KEY 则用 openai，
#:               否则降级 hash；不会跨服务复用 LLM 密钥
EMBEDDING_PROVIDER: str = os.environ.get("CHAT_EMBEDDING_PROVIDER", "auto")

#: embedding API 地址；为空则使用 DASHSCOPE_BASE_URL
EMBEDDING_BASE_URL: str = os.environ.get("CHAT_EMBEDDING_BASE_URL", "")

#: embedding API 密钥；为空则使用 DASHSCOPE_API_KEY
EMBEDDING_API_KEY: str = os.environ.get("CHAT_EMBEDDING_API_KEY", "")

#: embedding 模型名称，生产默认使用阿里云百炼 text-embedding-v4
EMBEDDING_MODEL: str = os.environ.get("CHAT_EMBEDDING_MODEL", "text-embedding-v4")

#: DashScope OpenAI 兼容接口；EMBEDDING_BASE_URL 未配置时使用此地址
DASHSCOPE_BASE_URL: str = os.environ.get(
    "CHAT_DASHSCOPE_BASE_URL",
    "https://dashscope.aliyuncs.com/compatible-mode/v1",
)

#: DashScope API Key；EMBEDDING_API_KEY 未配置时使用此密钥
DASHSCOPE_API_KEY: str = os.environ.get("CHAT_DASHSCOPE_API_KEY", "")

#: text-embedding-v4 输出维度，必须与 Qdrant collection 一致
EMBEDDING_DIMENSIONS: int = int(os.environ.get("CHAT_EMBEDDING_DIMENSIONS", "1024"))

#: 单次 Embedding 请求的文本数量
EMBEDDING_BATCH_SIZE: int = int(os.environ.get("CHAT_EMBEDDING_BATCH_SIZE", "10"))

#: 哈希降级向量的维度
HASH_EMBEDDING_DIM: int = EMBEDDING_DIMENSIONS

#: Qdrant 地址；测试可配置为 :memory:
QDRANT_URL: str = os.environ.get("CHAT_QDRANT_URL", "http://127.0.0.1:6333")

#: Qdrant API Key，本地无鉴权时为空
QDRANT_API_KEY: str = os.environ.get("CHAT_QDRANT_API_KEY", "")

#: 文本向量集合与在线查询别名
QDRANT_TEXT_COLLECTION: str = os.environ.get(
    "CHAT_QDRANT_TEXT_COLLECTION", "corpus_text_v1"
)
QDRANT_TEXT_ALIAS: str = os.environ.get(
    "CHAT_QDRANT_TEXT_ALIAS", "corpus_text_active"
)

#: Qdrant 向量存储模式：qdrant=独立服务 / memory=进程内测试实例
VECTOR_STORE_PROVIDER: str = os.environ.get(
    "CHAT_VECTOR_STORE_PROVIDER",
    "memory" if DATABASE_URL.startswith("sqlite") else "qdrant",
)

# ── 知识库 / 生成参数 ─────────────────────────────────────────────────

#: 单个语料文件大小上限（字节），默认 50 MB
CORPUS_MAX_FILE_SIZE: int = 50 * 1024 * 1024

#: 生成时最终提供给模型的语料段数量（Top-K，兼容旧单桶检索）
RAG_TOP_K: int = 6

#: 分类检索：沟通风格 / 回复特点
RAG_STYLE_TOP_K: int = int(os.environ.get("CHAT_RAG_STYLE_TOP_K", "2"))

#: 分类检索：产品信息
RAG_PRODUCT_TOP_K: int = int(os.environ.get("CHAT_RAG_PRODUCT_TOP_K", "3"))

#: 分类检索：聊天案例
RAG_CASE_TOP_K: int = int(os.environ.get("CHAT_RAG_CASE_TOP_K", "2"))

#: 分类检索：补充话术片段
RAG_SNIPPET_TOP_K: int = int(os.environ.get("CHAT_RAG_SNIPPET_TOP_K", "4"))

#: Qdrant 初次召回数量，后续会去重并限制单文档结果数
RAG_CANDIDATE_TOP_K: int = int(os.environ.get("CHAT_RAG_CANDIDATE_TOP_K", "18"))

#: 同一文档最多进入最终结果的切片数
RAG_PER_DOCUMENT_LIMIT: int = int(
    os.environ.get("CHAT_RAG_PER_DOCUMENT_LIMIT", "3")
)

#: Chroma 距离上限；L2 距离越小越相似，超过阈值的结果不注入 Prompt
RAG_MAX_DISTANCE: float = float(os.environ.get("CHAT_RAG_MAX_DISTANCE", "1.6"))

#: 当前切片与向量算法版本，写入文档和向量 metadata 便于重建
RAG_INDEX_VERSION: str = os.environ.get(
    "CHAT_RAG_INDEX_VERSION",
    f"clean-v2_chunk-v2_{EMBEDDING_MODEL}_{EMBEDDING_DIMENSIONS}",
)

#: 语料切片的最大字符数（近似 token 上限）
CHUNK_MAX_CHARS: int = 800

#: 知识库 Worker 最大重试次数和任务心跳参数
KNOWLEDGE_WORKER_MAX_ATTEMPTS: int = int(
    os.environ.get("CHAT_KNOWLEDGE_WORKER_MAX_ATTEMPTS", "5")
)
KNOWLEDGE_WORKER_HEARTBEAT_SECONDS: int = int(
    os.environ.get("CHAT_KNOWLEDGE_WORKER_HEARTBEAT_SECONDS", "15")
)

#: SQLite 本地模式默认内联处理；PostgreSQL 默认由独立 Worker 消费任务
KNOWLEDGE_INLINE_JOBS: bool = os.environ.get(
    "CHAT_KNOWLEDGE_INLINE_JOBS",
    "true" if DATABASE_URL.startswith("sqlite") else "false",
).lower() in {"1", "true", "yes"}

#: 单个素材文件大小上限（字节），默认 10 MB
ASSET_MAX_FILE_SIZE: int = 10 * 1024 * 1024

#: 头像文件大小上限（字节），默认 5 MB
ASSET_AVATAR_MAX_FILE_SIZE: int = 5 * 1024 * 1024

#: 单张素材最大像素数，防止解压炸弹和内存耗尽
ASSET_MAX_PIXELS: int = 40_000_000

# ── 导出参数 ─────────────────────────────────────────────────────────

#: 单张长图的最大高度（CSS px），超出自动分页
EXPORT_MAX_HEIGHT: int = 30_000

#: 单张导出图最大总像素数，限制 Pillow 解码内存
EXPORT_MAX_PIXELS: int = 80_000_000

#: 默认导出分辨率倍数（device_scale_factor）
EXPORT_DEFAULT_SCALE: int = 3


def ensure_dirs() -> None:
    """创建所有数据目录（幂等）。

    Returns:
        None
    """
    for d in (DATA_DIR, ASSETS_DIR, EXPORTS_DIR, CORPUS_DIR, CHROMA_DIR):
        d.mkdir(parents=True, exist_ok=True)
