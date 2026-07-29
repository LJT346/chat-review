"""轻量级 SQLite 兼容迁移。

当前项目仍处于单机 MVP 阶段，历史数据库由 ``create_all`` 创建，缺少 Alembic
版本记录。本模块负责将早期数据库安全升级到当前模型需要的最小结构：普通字段
使用幂等 ``ADD COLUMN``，需要扩展 SQLite ``CHECK`` 约束时事务性重建对应表并
逐列复制历史数据。

正式切换 PostgreSQL 前应使用 Alembic 接管后续迁移。
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import Table, inspect, text
from sqlalchemy.engine import Connection, Engine


#: 兼容迁移列：表名 -> (列名, SQLite DDL) 列表。
_COLUMN_MIGRATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "dialogue": (
        ("owner_key", "owner_key VARCHAR(80) NOT NULL DEFAULT '__legacy__'"),
        ("self_name", "self_name VARCHAR(80) NOT NULL DEFAULT '我方'"),
        ("status_bar", "status_bar JSON"),
        ("message_font_size", "message_font_size INTEGER"),
        ("message_font_family", "message_font_family VARCHAR(40)"),
        ("chat_background", "chat_background VARCHAR(300)"),
        ("revision", "revision INTEGER NOT NULL DEFAULT 1"),
        ("review_status", "review_status VARCHAR(12) NOT NULL DEFAULT 'draft'"),
        ("approved_at", "approved_at DATETIME"),
        ("updated_at", "updated_at DATETIME"),
    ),
    "message": (
        ("quote_author", "quote_author VARCHAR(200)"),
        ("quote_content", "quote_content TEXT"),
        (
            "quote_message_id",
            "quote_message_id INTEGER REFERENCES message(id) ON DELETE SET NULL",
        ),
        ("updated_at", "updated_at DATETIME"),
    ),
    "asset": (
        ("owner_key", "owner_key VARCHAR(80) NOT NULL DEFAULT '__legacy__'"),
        ("mime_type", "mime_type VARCHAR(50)"),
        ("size_bytes", "size_bytes INTEGER"),
        ("width", "width INTEGER"),
        ("height", "height INTEGER"),
        ("sha256", "sha256 VARCHAR(64)"),
    ),
    "corpus_doc": (
        ("owner_key", "owner_key VARCHAR(80) NOT NULL DEFAULT '__legacy__'"),
        ("sha256", "sha256 VARCHAR(64)"),
        ("index_version", "index_version VARCHAR(50)"),
    ),
    "export_record": (
        ("owner_key", "owner_key VARCHAR(80) NOT NULL DEFAULT '__legacy__'"),
        ("snapshot", "snapshot JSON"),
        ("finished_at", "finished_at DATETIME"),
    ),
    "quick_reply": (
        ("owner_key", "owner_key VARCHAR(80) NOT NULL DEFAULT '__legacy__'"),
    ),
    "kb_document": (
        ("owner_key", "owner_key VARCHAR(80) NOT NULL DEFAULT '__legacy__'"),
    ),
}


def _existing_columns(connection: Connection, table_name: str) -> set[str]:
    """读取指定表的现有列名。

    Args:
        connection: 当前数据库连接。
        table_name: 要检查的表名。

    Returns:
        set[str]: 表中已经存在的列名集合。
    """
    inspector = inspect(connection)
    return {column["name"] for column in inspector.get_columns(table_name)}


def _add_missing_columns(
    connection: Connection,
    table_name: str,
    columns: Iterable[tuple[str, str]],
) -> None:
    """为表补充缺失列。

    Args:
        connection: 当前数据库连接。
        table_name: 目标表名，值来自内部常量而非用户输入。
        columns: ``(列名, SQLite 列定义)`` 序列。

    Returns:
        None
    """
    existing = _existing_columns(connection, table_name)
    for column_name, column_ddl in columns:
        if column_name in existing:
            continue
        connection.exec_driver_sql(f"ALTER TABLE {table_name} ADD COLUMN {column_ddl}")


def _backfill_quote_message_ids(connection: Connection) -> None:
    """为旧版引用快照推断并回填原消息 ID。

    优先匹配同一对话内、引用之前、角色和文字均一致的消息；若原文字已经被
    编辑，则回退到相同角色下距离引用最近的上一条消息。

    Args:
        connection: 当前 SQLite 数据库连接。

    Returns:
        None
    """
    connection.execute(
        text(
            """
            UPDATE message AS quoted
            SET quote_message_id = (
                SELECT source.id
                FROM message AS source
                JOIN dialogue AS dialogue ON dialogue.id = quoted.dialogue_id
                WHERE source.dialogue_id = quoted.dialogue_id
                  AND source.id != quoted.id
                  AND source.sort < quoted.sort
                  AND source.msg_type = 'text'
                  AND source.content = quoted.quote_content
                  AND (
                    (source.role = 'customer' AND quoted.quote_author = dialogue.title)
                    OR
                    (source.role = 'self' AND quoted.quote_author IN (dialogue.self_name, '我方'))
                  )
                ORDER BY source.sort DESC
                LIMIT 1
            )
            WHERE quote_message_id IS NULL
              AND quote_content IS NOT NULL
              AND TRIM(quote_content) != ''
            """
        )
    )
    connection.execute(
        text(
            """
            UPDATE message AS quoted
            SET quote_message_id = (
                SELECT source.id
                FROM message AS source
                JOIN dialogue AS dialogue ON dialogue.id = quoted.dialogue_id
                WHERE source.dialogue_id = quoted.dialogue_id
                  AND source.id != quoted.id
                  AND source.sort < quoted.sort
                  AND source.msg_type = 'text'
                  AND (
                    (source.role = 'customer' AND quoted.quote_author = dialogue.title)
                    OR
                    (source.role = 'self' AND quoted.quote_author IN (dialogue.self_name, '我方'))
                  )
                ORDER BY source.sort DESC
                LIMIT 1
            )
            WHERE quote_message_id IS NULL
              AND quote_content IS NOT NULL
              AND TRIM(quote_content) != ''
            """
        )
    )
    # 回填关联后立刻以原消息当前值刷新快照，兼容“原文已先被修改”的旧数据。
    connection.execute(
        text(
            """
            UPDATE message AS quoted
            SET quote_content = COALESCE(
                  (SELECT source.content FROM message AS source
                   WHERE source.id = quoted.quote_message_id
                     AND source.msg_type = 'text'),
                  quoted.quote_content
                ),
                quote_author = COALESCE(
                  (SELECT CASE source.role
                            WHEN 'self' THEN dialogue.self_name
                            ELSE dialogue.title
                          END
                   FROM message AS source
                   JOIN dialogue AS dialogue ON dialogue.id = source.dialogue_id
                   WHERE source.id = quoted.quote_message_id),
                  quoted.quote_author
                )
            WHERE quoted.quote_message_id IS NOT NULL
            """
        )
    )


def _table_definition(connection: Connection, table_name: str) -> str:
    """读取 SQLite 主表的建表 SQL。

    Args:
        connection: 当前 SQLite 数据库连接。
        table_name: 表名，来自内部迁移常量。

    Returns:
        str: ``sqlite_master`` 中的建表 SQL；表不存在时为空串。
    """
    value = connection.scalar(
        text(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'table' AND name = :table_name"
        ),
        {"table_name": table_name},
    )
    return str(value or "")


def _rebuild_table(
    connection: Connection,
    table: Table,
    required_sql_fragment: str,
) -> None:
    """在保留公共列数据的前提下按当前模型重建 SQLite 表。

    Args:
        connection: 已关闭外键检查且处于事务中的 SQLite 连接。
        table: SQLAlchemy 当前版本表定义。
        required_sql_fragment: 判断旧约束是否已升级的 SQL 片段。

    Returns:
        None

    Raises:
        RuntimeError: 检测到上次失败遗留的临时表。
    """
    table_name = table.name
    definition = _table_definition(connection, table_name)
    if not definition or required_sql_fragment in definition:
        return

    legacy_name = f"__legacy_{table_name}"
    if _table_definition(connection, legacy_name):
        raise RuntimeError(f"检测到未完成的数据库迁移：{legacy_name}")

    # SQLite 的显式索引名在重命名表后仍占用全库命名空间。先保存并删除，
    # 否则 SQLAlchemy 创建新表索引时会报 ``index already exists``。
    index_rows = connection.execute(
        text(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type = 'index' AND tbl_name = :table_name AND sql IS NOT NULL"
        ),
        {"table_name": table_name},
    ).all()
    saved_indexes = [
        (str(index_name), str(index_sql))
        for index_name, index_sql in index_rows
        if index_name and index_sql
    ]
    for index_name, _index_sql in saved_indexes:
        escaped_name = index_name.replace('"', '""')
        connection.exec_driver_sql(f'DROP INDEX "{escaped_name}"')

    connection.exec_driver_sql(
        f'ALTER TABLE "{table_name}" RENAME TO "{legacy_name}"'
    )
    table.create(bind=connection, checkfirst=False)
    legacy_columns = _existing_columns(connection, legacy_name)
    current_columns = _existing_columns(connection, table_name)
    copied_columns = [
        column.name
        for column in table.columns
        if column.name in legacy_columns and column.name in current_columns
    ]
    quoted_columns = ", ".join(f'"{name}"' for name in copied_columns)
    connection.exec_driver_sql(
        f'INSERT INTO "{table_name}" ({quoted_columns}) '
        f'SELECT {quoted_columns} FROM "{legacy_name}"'
    )
    connection.exec_driver_sql(f'DROP TABLE "{legacy_name}"')

    current_index_names = {
        str(index["name"])
        for index in inspect(connection).get_indexes(table_name)
        if index.get("name")
    }
    for index_name, index_sql in saved_indexes:
        if index_name not in current_index_names:
            connection.exec_driver_sql(index_sql)


def _upgrade_check_constraints(engine: Engine) -> None:
    """扩展消息、素材和知识库格式约束，同时保留已有业务数据。

    Args:
        engine: SQLAlchemy SQLite 引擎。

    Returns:
        None

    Raises:
        RuntimeError: 重建后存在外键完整性问题。
    """
    from app.models import (
        Asset,
        CorpusDoc,
        KnowledgeChunk,
        KnowledgeCleaningRun,
        KnowledgeDocument,
        KnowledgeIngestJob,
        Message,
        QuickReply,
    )

    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        try:
            with connection.begin():
                _rebuild_table(connection, Message.__table__, "'image'")
                _rebuild_table(connection, Asset.__table__, "'sticker'")
                _rebuild_table(
                    connection,
                    QuickReply.__table__,
                    "uq_quick_reply_owner_content",
                )
                _rebuild_table(connection, CorpusDoc.__table__, "'docx'")
                _rebuild_table(connection, KnowledgeDocument.__table__, "'docx'")
                # SQLite 在 RENAME 父表时会把子表建表 SQL 中的外键改写成
                # ``__legacy_kb_document``；父表删掉后必须重建子表，否则写入失败。
                for table in (
                    KnowledgeIngestJob.__table__,
                    KnowledgeChunk.__table__,
                    KnowledgeCleaningRun.__table__,
                ):
                    _rebuild_table(connection, table, "REFERENCES kb_document")
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()

        violations = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        connection.commit()
        if violations:
            raise RuntimeError(f"数据库迁移后外键检查失败：{violations[:3]}")


def apply_compatibility_migrations(engine: Engine) -> None:
    """升级早期 SQLite 数据库并补充必要索引。

    Args:
        engine: SQLAlchemy 数据库引擎。

    Returns:
        None
    """
    if engine.dialect.name != "sqlite":
        return

    with engine.begin() as connection:
        table_names = set(inspect(connection).get_table_names())
        for table_name, columns in _COLUMN_MIGRATIONS.items():
            if table_name in table_names:
                _add_missing_columns(connection, table_name, columns)

        # 为新增的更新时间回填历史值，避免旧记录出现无意义的空时间。
        if "dialogue" in table_names:
            connection.execute(
                text("UPDATE dialogue SET updated_at = created_at WHERE updated_at IS NULL")
            )
        if "message" in table_names:
            connection.execute(
                text("UPDATE message SET updated_at = sent_at WHERE updated_at IS NULL")
            )
            _backfill_quote_message_ids(connection)

    _upgrade_check_constraints(engine)

    # 表重建会同步重建模型声明的索引；这里继续补齐历史兼容索引名称。
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_message_dialogue_sort "
            "ON message(dialogue_id, sort)"
        )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_message_quote_message_id "
            "ON message(quote_message_id)"
        )
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_path ON asset(path)"
        )
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_corpus_sha256 "
            "ON corpus_doc(sha256) WHERE sha256 IS NOT NULL"
        )
        connection.exec_driver_sql("DROP INDEX IF EXISTS ux_kb_document_sha256_active")
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_kb_document_sha256_active "
            "ON kb_document(owner_key, sha256) WHERE deleted_at IS NULL"
        )
