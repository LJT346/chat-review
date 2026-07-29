"""数据库连接模块。

生产环境使用 PostgreSQL + SQLAlchemy 2.x；未配置 ``CHAT_DATABASE_URL`` 时保留
SQLite 本地兼容模式，便于迁移既有数据和执行不依赖外部服务的测试。
"""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from app import config

_engine_options: dict = {"echo": False, "pool_pre_ping": True}
if config.DATABASE_URL.startswith("sqlite"):
    # check_same_thread=False 允许 FastAPI 线程池复用 SQLite 连接。
    _engine_options["connect_args"] = {"check_same_thread": False}

#: 全局 SQLAlchemy 引擎，连接地址由 CHAT_DATABASE_URL 配置
engine: Engine = create_engine(config.DATABASE_URL, **_engine_options)


def _set_sqlite_pragma(
    dbapi_connection: DBAPIConnection,
    _connection_record: ConnectionPoolEntry,
) -> None:
    """SQLite 建立连接时开启 WAL 模式与外键约束。

    Args:
        dbapi_connection: 底层 DB-API 连接对象。
        _connection_record: SQLAlchemy 连接池记录（未使用）。

    Returns:
        None
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


if engine.dialect.name == "sqlite":
    event.listen(engine, "connect", _set_sqlite_pragma)


#: 会话工厂：API 层通过 get_db 依赖获取会话
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：提供数据库会话并在请求结束后自动关闭。

    Yields:
        Session: SQLAlchemy 会话实例。
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """建表并执行兼容迁移（幂等）。应用启动时调用。

    Returns:
        None
    """
    # 延迟导入避免循环依赖：models 依赖本模块的 Base
    from app import models  # noqa: F401
    from app.migrations import apply_compatibility_migrations

    config.ensure_dirs()
    if config.AUTO_CREATE_SCHEMA:
        Base.metadata.create_all(bind=engine)
        apply_compatibility_migrations(engine)
