"""SQLite 兼容迁移测试。"""

from __future__ import annotations

import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db import Base
from app.migrations import apply_compatibility_migrations
from app.models import (
    Asset,
    Dialogue,
    KnowledgeChunk,
    KnowledgeCleaningRun,
    KnowledgeDocument,
    KnowledgeIndexOutbox,
    KnowledgeIngestJob,
    Message,
)

class MigrationTests(unittest.TestCase):
    """验证旧数据库约束升级、数据保留和外键完整性。"""

    @staticmethod
    def _legacy_definition(
        engine: Engine,
        table_name: str,
        current_fragment: str,
        legacy_fragment: str,
    ) -> None:
        """将当前表改造成仅约束枚举值不同的旧版表。

        Args:
            engine: 临时 SQLite 引擎。
            table_name: 要降级约束的表名。
            current_fragment: 当前建表 SQL 中的枚举片段。
            legacy_fragment: 旧版建表 SQL 中的枚举片段。

        Returns:
            None
        """
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            definition = connection.scalar(
                text(
                    "SELECT sql FROM sqlite_master "
                    "WHERE type = 'table' AND name = :table_name"
                ),
                {"table_name": table_name},
            )
            if not isinstance(definition, str):
                raise AssertionError(f"找不到测试表：{table_name}")
            legacy_definition = definition.replace(current_fragment, legacy_fragment)
            if legacy_definition == definition:
                raise AssertionError(f"未找到待替换的约束：{current_fragment}")

            columns = [
                str(column["name"])
                for column in inspect(connection).get_columns(table_name)
            ]
            quoted_columns = ", ".join(f'"{name}"' for name in columns)
            current_name = f"__current_{table_name}"
            connection.exec_driver_sql(
                f'ALTER TABLE "{table_name}" RENAME TO "{current_name}"'
            )
            connection.exec_driver_sql(legacy_definition)
            connection.exec_driver_sql(
                f'INSERT INTO "{table_name}" ({quoted_columns}) '
                f'SELECT {quoted_columns} FROM "{current_name}"'
            )
            connection.exec_driver_sql(f'DROP TABLE "{current_name}"')
            connection.commit()
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()

    def test_old_constraints_upgrade_without_data_loss(self) -> None:
        """旧消息和素材应保留，并可写入新增的图片枚举值。

        Returns:
            None
        """
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "legacy.sqlite3"
            engine = create_engine(f"sqlite:///{database_path}")

            @event.listens_for(engine, "connect")
            def enable_foreign_keys(dbapi_connection, _connection_record) -> None:
                """为临时数据库连接开启 SQLite 外键检查。"""
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

            Base.metadata.create_all(engine)
            with Session(engine) as session:
                dialogue = Dialogue(owner_key="migration-test", title="旧数据")
                session.add(dialogue)
                session.flush()
                session.add_all(
                    [
                        Message(
                            dialogue=dialogue,
                            sort=1024,
                            role="self",
                            msg_type="text",
                            content="迁移前的文本消息",
                        ),
                        Asset(
                            owner_key="migration-test",
                            kind="avatar",
                            filename="legacy.png",
                            path="11111111111111111111111111111111.png",
                        ),
                    ]
                )
                session.commit()

            self._legacy_definition(
                engine,
                "message",
                "msg_type IN ('text', 'image', 'miniprogram')",
                "msg_type IN ('text', 'miniprogram')",
            )
            self._legacy_definition(
                engine,
                "asset",
                "kind IN ('avatar', 'message_image', 'card_image', 'logo', 'sticker')",
                "kind IN ('avatar', 'card_image', 'logo')",
            )
            with engine.begin() as connection:
                connection.exec_driver_sql(
                    "CREATE INDEX IF NOT EXISTS ix_message_dialogue_id "
                    "ON message(dialogue_id)"
                )
                connection.exec_driver_sql(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_path ON asset(path)"
                )

            apply_compatibility_migrations(engine)

            with engine.begin() as connection:
                self.assertEqual(
                    1,
                    connection.scalar(text("SELECT COUNT(*) FROM message")),
                )
                self.assertEqual(
                    "迁移前的文本消息",
                    connection.scalar(text("SELECT content FROM message")),
                )
                self.assertEqual(
                    1,
                    connection.scalar(text("SELECT COUNT(*) FROM asset")),
                )
                dialogue_id = connection.scalar(text("SELECT id FROM dialogue"))
                connection.execute(
                    text(
                        "INSERT INTO message "
                        "(dialogue_id, sort, role, msg_type, content, sent_at, updated_at) "
                        "VALUES (:dialogue_id, 2048, 'customer', 'image', :content, "
                        "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {
                        "dialogue_id": dialogue_id,
                        "content": "/static/assets/22222222222222222222222222222222.png",
                    },
                )
                connection.execute(
                    text(
                        "INSERT INTO asset (owner_key, kind, filename, path, created_at) "
                        "VALUES ('migration-test', 'message_image', 'new.png', "
                        "'22222222222222222222222222222222.png', CURRENT_TIMESTAMP)"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO asset (owner_key, kind, filename, path, created_at) "
                        "VALUES ('migration-test', 'sticker', 'sticker.png', "
                        "'33333333333333333333333333333333.png', CURRENT_TIMESTAMP)"
                    )
                )
                self.assertEqual(
                    [],
                    connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall(),
                )

            engine.dispose()

    def test_knowledge_table_columns_have_database_comments(self) -> None:
        """所有新增知识库字段都必须提供数据库列注释。"""
        model_types = (
            KnowledgeDocument,
            KnowledgeIngestJob,
            KnowledgeChunk,
            KnowledgeCleaningRun,
            KnowledgeIndexOutbox,
        )
        missing = [
            f"{model.__tablename__}.{column.name}"
            for model in model_types
            for column in model.__table__.columns
            if not column.comment
        ]
        self.assertEqual([], missing)

    def test_kb_document_rebuild_repairs_child_foreign_keys(self) -> None:
        """重建 kb_document 后，子表外键应重新指向 kb_document。"""
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "kb_legacy.sqlite3"
            engine = create_engine(f"sqlite:///{database_path}")

            @event.listens_for(engine, "connect")
            def enable_foreign_keys(dbapi_connection, _connection_record) -> None:
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

            Base.metadata.create_all(engine)
            self._legacy_definition(
                engine,
                "kb_document",
                "fmt IN ('txt', 'csv', 'docx', 'xls', 'xlsx')",
                "fmt IN ('txt', 'csv')",
            )

            apply_compatibility_migrations(engine)

            with engine.begin() as connection:
                for table_name in (
                    "kb_ingest_job",
                    "kb_chunk",
                    "kb_cleaning_run",
                ):
                    definition = connection.scalar(
                        text(
                            "SELECT sql FROM sqlite_master "
                            "WHERE type = 'table' AND name = :table_name"
                        ),
                        {"table_name": table_name},
                    )
                    self.assertIsInstance(definition, str)
                    self.assertIn("REFERENCES kb_document", definition)
                    self.assertNotIn("__legacy_kb_document", definition)

                document_id = uuid.uuid4().hex
                job_id = uuid.uuid4().hex
                now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(
                    sep=" "
                )
                connection.execute(
                    text(
                        "INSERT INTO kb_document "
                        "(id, owner_key, filename, storage_uri, fmt, size_bytes, "
                        "sha256, status, progress, chunk_count, token_count, "
                        "created_at, updated_at) "
                        "VALUES (:id, 'migration-test', 'demo.docx', 'demo.docx', "
                        "'docx', 12, :sha, 'uploaded', 0, 0, 0, :now, :now)"
                    ),
                    {
                        "id": document_id,
                        "sha": "a" * 64,
                        "now": now,
                    },
                )
                connection.execute(
                    text(
                        "INSERT INTO kb_ingest_job "
                        "(id, document_id, job_type, target_index_version, status, "
                        "progress, attempt, max_attempts, run_after, created_at, "
                        "updated_at) "
                        "VALUES (:id, :document_id, 'ingest', 'v1', 'pending', 0, 0, "
                        "5, :now, :now, :now)"
                    ),
                    {
                        "id": job_id,
                        "document_id": document_id,
                        "now": now,
                    },
                )
                self.assertEqual(
                    [],
                    connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall(),
                )

            engine.dispose()


if __name__ == "__main__":
    unittest.main()
