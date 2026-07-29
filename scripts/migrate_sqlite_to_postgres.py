"""将旧 SQLite 业务数据迁移到已完成 Alembic 建表的 PostgreSQL。

示例：

    python -m scripts.migrate_sqlite_to_postgres \
        --sqlite-path data/chat.db \
        --postgres-url postgresql+psycopg://chat:password@127.0.0.1:5432/chat

    # 清空目标库业务表后全量覆盖（用于本机从 SQLite 切到 Postgres）
    python -m scripts.migrate_sqlite_to_postgres \
        --sqlite-path data/chat.db \
        --postgres-url "$CHAT_DATABASE_URL" \
        --replace

默认只读访问 SQLite，按主键幂等插入；``--replace`` 会先 TRUNCATE 目标业务表。
旧 ``corpus_doc``（若无）会转换为 ``kb_document`` 并入队重索引；若 SQLite
已有新版 ``kb_*`` 表，则直接复制这些表。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from sqlalchemy import MetaData, Table, create_engine, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine

from app import config

#: 有自增整型主键、迁移后需校正序列的表
_SEQUENCE_TABLES = (
    "asset",
    "quick_reply",
    "dialogue",
    "message",
    "export_record",
)

#: 全量覆盖时按依赖顺序清空 / 写入的业务表
_REPLACE_TABLES = (
    "app_user",
    "asset",
    "quick_reply",
    "dialogue",
    "message",
    "export_record",
    "kb_document",
    "kb_ingest_job",
    "kb_chunk",
    "kb_cleaning_run",
    "kb_index_outbox",
)

#: 幂等模式（不 truncate）时复制的旧业务表
_BUSINESS_TABLES = (
    "asset",
    "quick_reply",
    "dialogue",
    "message",
    "export_record",
)

_JSON_COLUMNS = {
    "dialogue": {"status_bar"},
    "message": {"card"},
    "export_record": {"files", "snapshot"},
    "kb_chunk": {"source_locator", "metadata"},
    "kb_cleaning_run": {"redaction_stats", "filter_stats", "warnings"},
}

_LEGACY_NAMESPACE = uuid.UUID("268f4423-927b-4b37-a6b8-d93acd078999")


def _parse_args() -> argparse.Namespace:
    """解析迁移命令行参数。

    Returns:
        argparse.Namespace: SQLite、PostgreSQL 和语料目录参数。
    """
    parser = argparse.ArgumentParser(description="SQLite 到 PostgreSQL 数据迁移")
    parser.add_argument(
        "--sqlite-path",
        type=Path,
        default=config.SQLITE_PATH,
        help="旧 SQLite 文件路径，默认 data/chat.db",
    )
    parser.add_argument(
        "--postgres-url",
        required=True,
        help="已执行 alembic upgrade head 的 PostgreSQL SQLAlchemy URL",
    )
    parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=None,
        help="旧知识库原文件目录，默认 SQLite 同级目录下的 corpus",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="清空目标业务表后全量覆盖写入（保留 alembic_version）",
    )
    return parser.parse_args()


def _readonly_sqlite_engine(path: Path) -> Engine:
    """创建 SQLite 只读引擎。

    Args:
        path: SQLite 文件路径。

    Returns:
        Engine: 使用 URI 只读模式的 SQLAlchemy 引擎。

    Raises:
        FileNotFoundError: SQLite 文件不存在。
    """
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"SQLite 文件不存在：{resolved}")
    return create_engine(
        f"sqlite:///file:{resolved.as_posix()}?mode=ro&uri=true",
        future=True,
    )


def _decode_json(value: Any) -> Any:
    """兼容 SQLite 中以字符串保存的 JSON 字段。"""
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def _as_uuid(value: Any) -> Any:
    """把 SQLite 中的 UUID 字符串转为 uuid.UUID。"""
    if value is None or isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def _project_row(
    row: Mapping[str, Any],
    target: Table,
    *,
    table_name: str,
) -> dict[str, Any]:
    """将源行投影到目标表当前存在的字段。

    Args:
        row: SQLite 行映射。
        target: PostgreSQL 目标表。
        table_name: 表名，用于识别 JSON 字段。

    Returns:
        dict[str, Any]: 可交给 PostgreSQL insert 的字段字典。
    """
    target_columns = {column.name for column in target.columns}
    values = {key: value for key, value in row.items() if key in target_columns}
    for name in _JSON_COLUMNS.get(table_name, set()):
        if name in values:
            values[name] = _decode_json(values[name])
    for column in target.columns:
        if column.name not in values:
            continue
        type_name = type(column.type).__name__.lower()
        if "uuid" in type_name:
            values[column.name] = _as_uuid(values[column.name])
    return values


def _copy_rows(
    source: Connection,
    target: Connection,
    source_table: Table,
    target_table: Table,
    *,
    defer_message_quotes: bool = False,
    defer_chunk_duplicates: bool = False,
    on_conflict: bool = True,
) -> int:
    """按主键复制一张业务表。

    Args:
        source: SQLite 连接。
        target: PostgreSQL 事务连接。
        source_table: 源表。
        target_table: 目标表。
        defer_message_quotes: 是否延后写入消息自引用外键。
        defer_chunk_duplicates: 是否延后写入切片重复引用外键。
        on_conflict: 冲突时跳过；``False`` 时假定目标表已清空。

    Returns:
        int: 本次实际插入行数。
    """
    inserted = 0
    pending_quotes: list[tuple[Any, Any]] = []
    pending_duplicates: list[tuple[Any, Any]] = []
    order_column = (
        source_table.c.id
        if "id" in source_table.c
        else source_table.c.key
        if "key" in source_table.c
        else None
    )
    query = select(source_table)
    if order_column is not None:
        query = query.order_by(order_column)
    rows = source.execute(query).mappings()
    pk_column = "id" if "id" in target_table.c else "key"

    for row in rows:
        values = _project_row(row, target_table, table_name=source_table.name)
        if defer_message_quotes and values.get("quote_message_id") is not None:
            pending_quotes.append((values[pk_column], values["quote_message_id"]))
            values["quote_message_id"] = None
        if defer_chunk_duplicates and values.get("duplicate_of_chunk_id") is not None:
            pending_duplicates.append(
                (values[pk_column], values["duplicate_of_chunk_id"])
            )
            values["duplicate_of_chunk_id"] = None

        stmt = pg_insert(target_table).values(**values)
        if on_conflict:
            stmt = stmt.on_conflict_do_nothing()
        result = target.execute(stmt.returning(getattr(target_table.c, pk_column)))
        inserted += int(result.scalar_one_or_none() is not None)

    for message_id, quote_id in pending_quotes:
        target.execute(
            update(target_table)
            .where(target_table.c.id == message_id)
            .values(quote_message_id=quote_id)
        )
    for chunk_id, duplicate_id in pending_duplicates:
        target.execute(
            update(target_table)
            .where(target_table.c.id == chunk_id)
            .values(duplicate_of_chunk_id=_as_uuid(duplicate_id))
        )
    return inserted


def _sha256(path: Path) -> str:
    """流式计算文件 SHA-256。"""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _migrate_corpus(
    source: Connection,
    target: Connection,
    source_table: Table,
    kb_document: Table,
    kb_job: Table,
    corpus_dir: Path,
) -> tuple[int, int, int]:
    """把旧语料元数据转换为新文档并建立重索引任务。

    Args:
        source: SQLite 连接。
        target: PostgreSQL 事务连接。
        source_table: 旧 ``corpus_doc`` 表。
        kb_document: 新文档表。
        kb_job: 新持久化任务表。
        corpus_dir: 旧语料原文件目录。

    Returns:
        tuple[int, int, int]: 新文档数、入队数、缺失原文件数。
    """
    documents = 0
    jobs = 0
    missing = 0
    for row in source.execute(select(source_table).order_by(source_table.c.id)).mappings():
        legacy_id = int(row["id"])
        document_id = uuid.uuid5(_LEGACY_NAMESPACE, f"corpus_doc:{legacy_id}")
        storage_name = Path(str(row["path"])).name
        source_path = corpus_dir / storage_name
        exists = source_path.is_file()
        sha256 = str(row.get("sha256") or "")
        if exists and len(sha256) != 64:
            sha256 = _sha256(source_path)
        if not sha256:
            sha256 = hashlib.sha256(
                f"missing:{legacy_id}:{storage_name}".encode()
            ).hexdigest()
        now = row.get("created_at")
        status = "uploaded" if exists else "failed"
        values = {
            "id": document_id,
            "filename": str(row["filename"]),
            "storage_uri": storage_name,
            "fmt": str(row["fmt"]).lower(),
            "mime_type": mimetypes.guess_type(str(row["filename"]))[0],
            "size_bytes": source_path.stat().st_size if exists else 0,
            "sha256": sha256,
            "status": status,
            "current_stage": None,
            "progress": 0,
            "chunk_count": 0,
            "token_count": 0,
            "error_code": None if exists else "MIGRATION_SOURCE_MISSING",
            "error": None if exists else "迁移时未找到知识库原文件",
            "created_at": now,
            "updated_at": now,
        }
        if "owner_key" in kb_document.c and "owner_key" in row:
            values["owner_key"] = row["owner_key"]
        result = target.execute(
            pg_insert(kb_document)
            .values(**values)
            .on_conflict_do_nothing()
            .returning(kb_document.c.id)
        )
        documents += int(result.scalar_one_or_none() is not None)
        if not exists:
            missing += 1
            continue

        job_id = uuid.uuid5(_LEGACY_NAMESPACE, f"corpus_doc:{legacy_id}:ingest")
        job_result = target.execute(
            pg_insert(kb_job)
            .values(
                id=job_id,
                document_id=document_id,
                job_type="ingest",
                target_index_version=config.RAG_INDEX_VERSION,
                status="pending",
                progress=0,
                attempt=0,
                max_attempts=config.KNOWLEDGE_WORKER_MAX_ATTEMPTS,
                created_at=now,
                updated_at=now,
                run_after=now,
            )
            .on_conflict_do_nothing()
            .returning(kb_job.c.id)
        )
        jobs += int(job_result.scalar_one_or_none() is not None)
    return documents, jobs, missing


def _reset_sequences(target: Connection, table_names: Iterable[str]) -> None:
    """将 PostgreSQL 自增序列推进到当前最大主键。

    Args:
        target: PostgreSQL 事务连接。
        table_names: 经过代码白名单约束的表名。

    Returns:
        None
    """
    for table_name in table_names:
        if table_name not in _SEQUENCE_TABLES:
            raise ValueError(f"不允许校正未知表序列：{table_name}")
        target.execute(
            text(
                f"SELECT setval(pg_get_serial_sequence('{table_name}', 'id'), "
                f"COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM {table_name}"
            )
        )


def _truncate_business_tables(target: Connection, table_names: Iterable[str]) -> None:
    """清空目标业务表，保留 alembic_version。

    Args:
        target: PostgreSQL 事务连接。
        table_names: 允许清空的表白名单。

    Returns:
        None
    """
    allowed = set(_REPLACE_TABLES)
    names = [name for name in table_names if name in allowed]
    unknown = set(table_names) - allowed
    if unknown:
        raise ValueError(f"不允许清空未知表：{', '.join(sorted(unknown))}")
    if not names:
        return
    joined = ", ".join(names)
    target.execute(text(f"TRUNCATE TABLE {joined} RESTART IDENTITY CASCADE"))


def migrate(
    sqlite_path: Path,
    postgres_url: str,
    corpus_dir: Path | None,
    *,
    replace: bool = False,
) -> dict[str, int]:
    """执行一次 SQLite 到 PostgreSQL 迁移。

    Args:
        sqlite_path: 旧 SQLite 文件。
        postgres_url: PostgreSQL SQLAlchemy URL。
        corpus_dir: 旧知识库文件目录；为空时从 SQLite 路径推导。
        replace: 是否先清空目标业务表再全量写入。

    Returns:
        dict[str, int]: 各表新增数量和知识库迁移统计。

    Raises:
        ValueError: 目标不是 PostgreSQL 或目标结构未完成迁移。
    """
    source_engine = _readonly_sqlite_engine(sqlite_path)
    target_engine = create_engine(postgres_url, pool_pre_ping=True)
    if target_engine.dialect.name != "postgresql":
        raise ValueError("--postgres-url 必须使用 PostgreSQL")

    source_metadata = MetaData()
    target_metadata = MetaData()
    # SQLite 可能残留指向已删除 legacy 表的外键，关闭自动解析避免 reflect 失败。
    source_metadata.reflect(bind=source_engine, resolve_fks=False)
    target_metadata.reflect(bind=target_engine)
    required_targets = {*_BUSINESS_TABLES, "kb_document", "kb_ingest_job"}
    missing_targets = required_targets - set(target_metadata.tables)
    if missing_targets:
        names = ", ".join(sorted(missing_targets))
        raise ValueError(f"PostgreSQL 缺少表：{names}；请先执行 alembic upgrade head")

    counts: dict[str, int] = {}
    resolved_corpus_dir = (corpus_dir or sqlite_path.parent / "corpus").resolve()
    copy_tables = _REPLACE_TABLES if replace else _BUSINESS_TABLES
    has_new_kb = "kb_document" in source_metadata.tables and replace

    try:
        with source_engine.connect() as source, target_engine.begin() as target:
            if replace:
                existing = [
                    name
                    for name in _REPLACE_TABLES
                    if name in target_metadata.tables
                ]
                _truncate_business_tables(target, existing)
                counts["truncated"] = 1

            for table_name in copy_tables:
                if table_name not in source_metadata.tables:
                    counts[table_name] = 0
                    continue
                if table_name.startswith("kb_") and not has_new_kb and replace:
                    # replace 且源库无有新 kb 表时，交给下方 corpus_doc 转换
                    if table_name != "kb_document" and table_name != "kb_ingest_job":
                        counts[table_name] = 0
                        continue
                    if (
                        table_name in {"kb_document", "kb_ingest_job"}
                        and "corpus_doc" in source_metadata.tables
                    ):
                        continue
                counts[table_name] = _copy_rows(
                    source,
                    target,
                    source_metadata.tables[table_name],
                    target_metadata.tables[table_name],
                    defer_message_quotes=table_name == "message",
                    defer_chunk_duplicates=table_name == "kb_chunk",
                    on_conflict=not replace,
                )

            if not has_new_kb and "corpus_doc" in source_metadata.tables:
                documents, jobs, missing = _migrate_corpus(
                    source,
                    target,
                    source_metadata.tables["corpus_doc"],
                    target_metadata.tables["kb_document"],
                    target_metadata.tables["kb_ingest_job"],
                    resolved_corpus_dir,
                )
                counts["kb_document"] = documents
                counts["kb_ingest_job"] = jobs
                counts["missing_corpus_files"] = missing
            elif not replace and "corpus_doc" in source_metadata.tables:
                documents, jobs, missing = _migrate_corpus(
                    source,
                    target,
                    source_metadata.tables["corpus_doc"],
                    target_metadata.tables["kb_document"],
                    target_metadata.tables["kb_ingest_job"],
                    resolved_corpus_dir,
                )
                counts["kb_document"] = documents
                counts["kb_ingest_job"] = jobs
                counts["missing_corpus_files"] = missing

            _reset_sequences(target, _SEQUENCE_TABLES)
    finally:
        source_engine.dispose()
        target_engine.dispose()
    return counts


def main() -> None:
    """执行迁移并输出不包含业务正文的数量核对结果。"""
    args = _parse_args()
    counts = migrate(
        args.sqlite_path,
        args.postgres_url,
        args.corpus_dir,
        replace=args.replace,
    )
    for name, count in counts.items():
        print(f"{name}: {count}")


if __name__ == "__main__":
    main()
