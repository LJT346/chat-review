"""FastAPI 主链路集成测试。

测试在独立临时数据目录运行，不读写开发数据库。
"""

from __future__ import annotations

import io
import os
import shutil
import tempfile
import unittest
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="chat-tests-")
os.environ["CHAT_DATA_DIR"] = _TEST_DATA_DIR
os.environ["CHAT_LLM_PROVIDER"] = "mock"
os.environ["CHAT_EMBEDDING_PROVIDER"] = "hash"

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.knowledge.repositories.jobs import next_job_id  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ExportRecord, KnowledgeIngestJob  # noqa: E402


def tearDownModule() -> None:
    """删除测试临时目录。

    Returns:
        None
    """
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


class ApiFlowTests(unittest.TestCase):
    """覆盖生成、编辑、确认、素材、语料和导出的主链路。"""

    @classmethod
    def setUpClass(cls) -> None:
        """创建复用的 TestClient。

        Returns:
            None
        """
        cls.client = TestClient(app)
        session = cls.client.post(
            "/api/user-session",
            json={"user_id": "api-flow-tests"},
        )
        if session.status_code != 200:
            raise AssertionError(session.text)

    def test_fixed_canvas_device_is_exposed(self) -> None:
        """固定聊天长图预设应声明 1080×1860 和 3x 推荐倍率。"""
        devices = self.client.get("/api/devices").json()
        target = next(device for device in devices if device["id"] == "chat1080x1860")
        self.assertEqual({"width": 1080, "height": 1860}, target["output_size"])
        self.assertEqual(3, target["recommended_scale"])

    def test_user_spaces_are_persistent_and_isolated(self) -> None:
        """两个用户可保存相同数据，但不能读取或修改彼此资源。"""
        suffix = uuid.uuid4().hex[:8]
        with TestClient(app) as anonymous, TestClient(app) as user_a, TestClient(app) as user_b:
            self.assertEqual(401, anonymous.get("/api/dialogues").status_code)

            session_a = user_a.post(
                "/api/user-session",
                json={"user_id": f"  用户A-{suffix}  "},
            )
            session_b = user_b.post(
                "/api/user-session",
                json={"user_id": f"用户B-{suffix}"},
            )
            self.assertEqual(200, session_a.status_code, session_a.text)
            self.assertEqual(f"用户A-{suffix}", session_a.json()["user_id"])
            self.assertIn("chat_user_id=", session_a.headers["set-cookie"])
            self.assertEqual(200, session_b.status_code, session_b.text)

            quick_content = f"相同快捷消息-{suffix}"
            quick_a = user_a.post(
                "/api/quick-replies", json={"content": quick_content}
            )
            quick_b = user_b.post(
                "/api/quick-replies", json={"content": quick_content}
            )
            self.assertEqual(201, quick_a.status_code, quick_a.text)
            self.assertEqual(201, quick_b.status_code, quick_b.text)
            self.assertEqual(1, len(user_a.get("/api/quick-replies").json()))
            self.assertEqual(1, len(user_b.get("/api/quick-replies").json()))

            dialogue = user_a.post(
                "/api/dialogues", json={"title": f"A的对话-{suffix}"}
            ).json()
            message = user_a.post(
                f"/api/dialogues/{dialogue['id']}/messages",
                json={
                    "role": "self",
                    "msg_type": "text",
                    "content": "仅用户A可见",
                    "base_revision": dialogue["revision"],
                },
            ).json()

            image_buffer = io.BytesIO()
            Image.new("RGB", (20, 20), "#39745a").save(image_buffer, format="PNG")
            asset = user_a.post(
                "/api/assets",
                files={"file": ("private.png", image_buffer.getvalue(), "image/png")},
                data={"kind": "sticker"},
            ).json()

            self.assertEqual([], user_b.get("/api/dialogues").json())
            self.assertEqual([], user_b.get("/api/assets").json())
            self.assertEqual(
                404,
                user_b.get(f"/api/dialogues/{dialogue['id']}").status_code,
            )
            self.assertEqual(
                404,
                user_b.patch(
                    f"/api/messages/{message['id']}",
                    json={"content": "越权修改"},
                ).status_code,
            )
            self.assertEqual(
                404,
                user_b.delete(f"/api/assets/{asset['id']}").status_code,
            )
            self.assertEqual(404, user_b.get(asset["url"]).status_code)

            b_dialogue = user_b.post(
                "/api/dialogues", json={"title": f"B的对话-{suffix}"}
            ).json()
            cross_asset = user_b.post(
                f"/api/dialogues/{b_dialogue['id']}/messages",
                json={
                    "role": "self",
                    "msg_type": "image",
                    "content": asset["url"],
                    "base_revision": b_dialogue["revision"],
                },
            )
            self.assertEqual(422, cross_asset.status_code, cross_asset.text)

            corpus_payload = f"用户空间相同知识文件 {suffix}".encode()
            corpus_a = user_a.post(
                "/api/corpus",
                files={"file": ("same.txt", corpus_payload, "text/plain")},
            )
            self.assertEqual(202, corpus_a.status_code, corpus_a.text)
            document_a = corpus_a.json()
            search_b = user_b.post(
                "/api/knowledge/search",
                json={"query": f"用户空间相同知识文件 {suffix}", "top_k": 5},
            )
            self.assertEqual(200, search_b.status_code, search_b.text)
            self.assertNotIn(
                document_a["id"],
                [result["document_id"] for result in search_b.json()],
            )
            corpus_b = user_b.post(
                "/api/corpus",
                files={"file": ("same.txt", corpus_payload, "text/plain")},
            )
            self.assertEqual(202, corpus_b.status_code, corpus_b.text)

            with SessionLocal() as db:
                record = ExportRecord(
                    owner_key=f"用户A-{suffix}",
                    dialogue_id=dialogue["id"],
                    device_id="iphone15pro",
                    scale=3,
                    status="pending",
                )
                db.add(record)
                db.commit()
                export_id = record.id
            self.assertEqual(404, user_b.get(f"/api/exports/{export_id}").status_code)

            user_a.delete(f"/api/dialogues/{dialogue['id']}")
            user_b.delete(f"/api/dialogues/{b_dialogue['id']}")
            user_a.delete(f"/api/assets/{asset['id']}")
            user_a.delete(f"/api/corpus/{document_a['id']}")
            user_b.delete(f"/api/corpus/{corpus_b.json()['id']}")
            user_a.delete(f"/api/quick-replies/{quick_a.json()['id']}")
            user_b.delete(f"/api/quick-replies/{quick_b.json()['id']}")

    def test_quick_reply_and_sticker_libraries(self) -> None:
        """快捷消息与图片表情包应支持批量导入、查询和删除。"""
        created_reply = self.client.post(
            "/api/quick-replies",
            json={"content": "  您好，请问有什么可以帮您？  "},
        )
        self.assertEqual(201, created_reply.status_code, created_reply.text)
        reply = created_reply.json()
        self.assertEqual("您好，请问有什么可以帮您？", reply["content"])
        self.assertIn(reply["id"], [item["id"] for item in self.client.get("/api/quick-replies").json()])

        duplicate = self.client.post(
            "/api/quick-replies",
            json={"content": "您好，请问有什么可以帮您？"},
        )
        self.assertEqual(409, duplicate.status_code, duplicate.text)

        bulk = self.client.post(
            "/api/quick-replies/bulk",
            json={
                "contents": [
                    "您好，请问有什么可以帮您？",
                    "第一条批量消息",
                    "  第二条批量消息  ",
                    "第一条批量消息",
                    "   ",
                ]
            },
        )
        self.assertEqual(200, bulk.status_code, bulk.text)
        bulk_body = bulk.json()
        self.assertEqual(
            {"第一条批量消息", "第二条批量消息"},
            {item["content"] for item in bulk_body["created"]},
        )
        self.assertEqual(1, bulk_body["skipped_count"])

        sticker_buffer = io.BytesIO()
        Image.new("RGBA", (48, 48), "#22aa66").save(sticker_buffer, format="PNG")
        uploaded = self.client.post(
            "/api/assets",
            files={"file": ("sticker.png", sticker_buffer.getvalue(), "image/png")},
            data={"kind": "sticker"},
        )
        self.assertEqual(200, uploaded.status_code, uploaded.text)
        sticker = uploaded.json()
        self.assertEqual("sticker", sticker["kind"])
        sticker_list = self.client.get("/api/assets?kind=sticker")
        self.assertEqual(200, sticker_list.status_code, sticker_list.text)
        self.assertIn(sticker["id"], [item["id"] for item in sticker_list.json()])

        dialogue = self.client.post(
            "/api/dialogues",
            json={"title": "原位替换测试"},
        ).json()
        dialogue_id = dialogue["id"]
        text_message = self.client.post(
            f"/api/dialogues/{dialogue_id}/messages",
            json={
                "role": "self",
                "msg_type": "text",
                "content": "待替换文字",
                "base_revision": dialogue["revision"],
            },
        ).json()
        converted = self.client.patch(
            f"/api/messages/{text_message['id']}",
            json={
                "msg_type": "image",
                "content": sticker["url"],
                "base_revision": text_message["dialogue_revision"],
            },
        )
        self.assertEqual(200, converted.status_code, converted.text)
        converted_body = converted.json()
        self.assertEqual(text_message["id"], converted_body["id"])
        self.assertEqual("image", converted_body["msg_type"])
        self.assertEqual(sticker["url"], converted_body["content"])
        detail = self.client.get(f"/api/dialogues/{dialogue_id}").json()
        self.assertEqual(1, len(detail["messages"]))

        restored = self.client.patch(
            f"/api/messages/{text_message['id']}",
            json={
                "msg_type": "text",
                "content": reply["content"],
                "base_revision": converted_body["dialogue_revision"],
            },
        )
        self.assertEqual(200, restored.status_code, restored.text)
        self.assertEqual("text", restored.json()["msg_type"])

        self.assertEqual(204, self.client.delete(f"/api/quick-replies/{reply['id']}").status_code)
        for created in bulk_body["created"]:
            self.assertEqual(
                204,
                self.client.delete(f"/api/quick-replies/{created['id']}").status_code,
            )
        self.assertEqual(200, self.client.delete(f"/api/dialogues/{dialogue_id}").status_code)
        self.assertEqual(200, self.client.delete(f"/api/assets/{sticker['id']}").status_code)

    def test_status_bar_settings_round_trip_and_preview(self) -> None:
        """状态栏设置应持久化并同步到实时预览模板。

        Returns:
            None
        """
        dialogue = self.client.post(
            "/api/dialogues",
            json={"title": "状态栏测试", "device_id": "iphone13"},
        ).json()
        dialogue_id = dialogue["id"]
        try:
            settings = {
                "network": "5G+",
                "carrier": "中国联通",
                "wifi": False,
                "battery": 37,
            }
            updated = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={
                    "status_bar": settings,
                    "base_revision": dialogue["revision"],
                },
            )
            self.assertEqual(200, updated.status_code, updated.text)
            body = updated.json()
            self.assertEqual(settings, body["status_bar"])

            before = datetime.now(timezone.utc).astimezone(
                timezone(timedelta(hours=8))
            ).strftime("%H:%M")
            preview = self.client.get(f"/api/dialogues/{dialogue_id}/preview")
            after = datetime.now(timezone.utc).astimezone(
                timezone(timedelta(hours=8))
            ).strftime("%H:%M")
            self.assertEqual(200, preview.status_code)
            self.assertTrue(before in preview.text or after in preview.text)
            self.assertIn("5G+", preview.text)
            self.assertIn("中国联通", preview.text)
            self.assertNotIn("sb-bluetooth", preview.text)
            self.assertIn('width="7.0"', preview.text)

            wifi_enabled = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={
                    "status_bar": {**settings, "wifi": True},
                    "base_revision": body["revision"],
                },
            )
            self.assertEqual(200, wifi_enabled.status_code, wifi_enabled.text)
            wifi_preview = self.client.get(
                f"/api/dialogues/{dialogue_id}/preview"
            )
            self.assertIn('class="sb-time"', wifi_preview.text)
            self.assertIn('class="sb-wifi"', wifi_preview.text)
            self.assertIn('viewBox="0 0 18 14"', wifi_preview.text)

            retired_options = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={
                    "status_bar": {**settings, "time": "23:58", "bluetooth": True},
                    "base_revision": wifi_enabled.json()["revision"],
                },
            )
            self.assertEqual(422, retired_options.status_code)
        finally:
            self.client.delete(f"/api/dialogues/{dialogue_id}")

    def test_message_font_size_round_trip_and_preview(self) -> None:
        """消息字号应持久化，并同时进入个微和企微的同源渲染模板。

        Returns:
            None
        """
        dialogue = self.client.post(
            "/api/dialogues",
            json={"title": "字号测试", "ui_type": "wechat"},
        ).json()
        dialogue_id = dialogue["id"]
        try:
            self.assertIsNone(dialogue["message_font_size"])
            default_preview = self.client.get(
                f"/api/dialogues/{dialogue_id}/preview"
            )
            self.assertIn("--message-font-size:17px", default_preview.text)

            updated = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={
                    "message_font_size": 36,
                    "base_revision": dialogue["revision"],
                },
            )
            self.assertEqual(200, updated.status_code, updated.text)
            body = updated.json()
            self.assertEqual(36, body["message_font_size"])
            custom_preview = self.client.get(
                f"/api/dialogues/{dialogue_id}/preview"
            )
            self.assertIn("--message-font-size:36px", custom_preview.text)
            self.assertIn("font-size:var(--message-font-size)", custom_preview.text)

            invalid = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={
                    "message_font_size": 37,
                    "base_revision": body["revision"],
                },
            )
            self.assertEqual(422, invalid.status_code)
        finally:
            self.client.delete(f"/api/dialogues/{dialogue_id}")

    def test_message_font_family_round_trip_and_preview(self) -> None:
        """消息字体应持久化，并写入预览 CSS font-family。

        Returns:
            None
        """
        dialogue = self.client.post(
            "/api/dialogues",
            json={"title": "字体测试", "ui_type": "wechat"},
        ).json()
        dialogue_id = dialogue["id"]
        try:
            self.assertIsNone(dialogue["message_font_family"])
            default_preview = self.client.get(
                f"/api/dialogues/{dialogue_id}/preview"
            )
            self.assertIn("MiSans", default_preview.text)
            self.assertIn("小米兰亭 Pro", default_preview.text)
            self.assertIn(
                "font-family:var(--message-font-family)",
                default_preview.text,
            )

            updated = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={
                    "message_font_family": "kaiti",
                    "base_revision": dialogue["revision"],
                },
            )
            self.assertEqual(200, updated.status_code, updated.text)
            body = updated.json()
            self.assertEqual("kaiti", body["message_font_family"])
            custom_preview = self.client.get(
                f"/api/dialogues/{dialogue_id}/preview"
            )
            self.assertIn("Kaiti SC", custom_preview.text)
            self.assertIn("--message-font-family:", custom_preview.text)

            invalid = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={
                    "message_font_family": "comic-sans",
                    "base_revision": body["revision"],
                },
            )
            self.assertEqual(422, invalid.status_code)
        finally:
            self.client.delete(f"/api/dialogues/{dialogue_id}")

    def test_validation_rejects_invalid_message(self) -> None:
        """非法角色、空文本和任意远程素材 URL 必须返回 422。"""
        dialogue = self.client.post("/api/dialogues", json={}).json()
        dialogue_id = dialogue["id"]
        try:
            invalid_role = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={"role": "system", "content": "x"},
            )
            empty_text = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={"role": "self", "content": ""},
            )
            remote_asset = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={"self_avatar": "https://example.com/a.png"},
            )
            self.assertEqual(422, invalid_role.status_code)
            self.assertEqual(422, empty_text.status_code)
            self.assertEqual(422, remote_asset.status_code)
        finally:
            self.client.delete(f"/api/dialogues/{dialogue_id}")

    def test_wechat_and_wecom_messages_support_emoji(self) -> None:
        """个微与企微消息应完整保存并预览普通及复合 Emoji。

        Returns:
            None
        """
        original = "你好😀👍🏽❤️"
        updated = "家庭👨‍👩‍👧‍👦 庆祝🎉"
        dialogue_ids: list[int] = []
        try:
            for ui_type in ("wechat", "wecom"):
                dialogue = self.client.post(
                    "/api/dialogues",
                    json={"title": f"{ui_type} Emoji", "ui_type": ui_type},
                ).json()
                dialogue_ids.append(dialogue["id"])

                created = self.client.post(
                    f"/api/dialogues/{dialogue['id']}/messages",
                    json={
                        "role": "self",
                        "content": original,
                        "base_revision": dialogue["revision"],
                    },
                )
                self.assertEqual(200, created.status_code, created.text)
                self.assertEqual(original, created.json()["content"])

                changed = self.client.patch(
                    f"/api/messages/{created.json()['id']}",
                    json={
                        "content": updated,
                        "base_revision": created.json()["dialogue_revision"],
                    },
                )
                self.assertEqual(200, changed.status_code, changed.text)
                self.assertEqual(updated, changed.json()["content"])

                detail = self.client.get(
                    f"/api/dialogues/{dialogue['id']}"
                ).json()
                self.assertEqual(updated, detail["messages"][0]["content"])

                preview = self.client.get(
                    f"/api/dialogues/{dialogue['id']}/preview"
                )
                self.assertEqual(200, preview.status_code)
                self.assertIn(updated, preview.text)
                self.assertIn("Apple Color Emoji", preview.text)
        finally:
            for dialogue_id in dialogue_ids:
                self.client.delete(f"/api/dialogues/{dialogue_id}")

    def test_revision_review_and_export_flow(self) -> None:
        """完整编辑链路应支持冲突检测、确认锁定和快照导出。"""
        dialogue = self.client.post(
            "/api/dialogues",
            json={"title": "集成测试", "device_id": "iphone13"},
        ).json()
        dialogue_id = dialogue["id"]
        revision = dialogue["revision"]
        try:
            first = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "self",
                    "content": "第一条",
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, first.status_code)
            revision = first.json()["dialogue_revision"]
            second = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "customer",
                    "content": "第二条",
                    "quote_author": "我方",
                    "quote_content": "第一条",
                    "base_revision": revision,
                },
            )
            revision = second.json()["dialogue_revision"]

            conflict = self.client.patch(
                f"/api/messages/{first.json()['id']}",
                json={"content": "过期写入", "base_revision": 1},
            )
            self.assertEqual(409, conflict.status_code)
            self.assertEqual("REVISION_CONFLICT", conflict.json()["detail"]["code"])

            approved = self.client.post(
                f"/api/dialogues/{dialogue_id}/approve",
                json={"base_revision": revision},
            )
            self.assertEqual(200, approved.status_code)
            self.assertEqual("approved", approved.json()["review_status"])
            revision = approved.json()["revision"]

            blocked = self.client.patch(
                f"/api/messages/{first.json()['id']}",
                json={"content": "不允许", "base_revision": revision},
            )
            self.assertEqual(409, blocked.status_code)
            self.assertEqual("DIALOGUE_APPROVED", blocked.json()["detail"]["code"])

            exported = self.client.post(
                f"/api/dialogues/{dialogue_id}/export",
                json={"scale": 2},
            )
            self.assertEqual(202, exported.status_code)
            export_id = exported.json()["id"]
            result = self.client.get(f"/api/exports/{export_id}").json()
            self.assertEqual("done", result["status"], result.get("error"))
            self.assertEqual(1, len(result["urls"]))
            archive_response = self.client.get(
                f"/api/exports/{export_id}/download-all"
            )
            self.assertEqual(200, archive_response.status_code)
            self.assertEqual("application/zip", archive_response.headers["content-type"])
            with zipfile.ZipFile(io.BytesIO(archive_response.content)) as archive:
                self.assertEqual(["page_01.png"], archive.namelist())
                self.assertTrue(archive.read("page_01.png").startswith(b"\x89PNG"))
        finally:
            self.client.delete(f"/api/dialogues/{dialogue_id}")

    def test_quote_message_round_trip_and_preview(self) -> None:
        """引用回复应支持创建、编辑、详情读取和同源模板预览。

        Returns:
            None
        """
        dialogue = self.client.post(
            "/api/dialogues", json={"title": "BIG.Boom", "self_name": "梦伴"}
        ).json()
        dialogue_id = dialogue["id"]
        revision = dialogue["revision"]
        self.assertEqual("梦伴", dialogue["self_name"])
        try:
            quoted_source = (
                "是因为它具有非常丰富而独特而有生命力和丰富多彩特性所形成，"
                "并逐步建立起来了以农业科技开发作为核心技术依托于产业结构转型。"
            )
            source = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "self",
                    "content": quoted_source,
                    "base_revision": revision,
                },
            ).json()
            revision = source["dialogue_revision"]
            quoted = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "self",
                    "content": "你好",
                    "quote_message_id": source["id"],
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, quoted.status_code, quoted.text)
            quote_message = quoted.json()
            self.assertEqual("梦伴", quote_message["quote_author"])
            self.assertEqual(quoted_source, quote_message["quote_content"])
            self.assertEqual(source["id"], quote_message["quote_message_id"])

            updated_source = f"{quoted_source}内容已经修改"
            source_update = self.client.patch(
                f"/api/messages/{source['id']}",
                json={
                    "content": updated_source,
                    "base_revision": quote_message["dialogue_revision"],
                },
            )
            self.assertEqual(200, source_update.status_code, source_update.text)
            revision = source_update.json()["dialogue_revision"]

            renamed = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={"self_name": "新梦伴", "base_revision": revision},
            )
            self.assertEqual(200, renamed.status_code, renamed.text)
            revision = renamed.json()["revision"]

            invalid_pair = self.client.patch(
                f"/api/messages/{quote_message['id']}",
                json={
                    "quote_author": None,
                    "base_revision": revision,
                },
            )
            self.assertEqual(422, invalid_pair.status_code)

            preview = self.client.get(f"/api/dialogues/{dialogue_id}/preview")
            self.assertEqual(200, preview.status_code)
            self.assertIn('class="quote-strip"', preview.text)
            self.assertIn(f"新梦伴：{updated_source}", preview.text)
            self.assertIn("-webkit-line-clamp:2", preview.text)

            detail = self.client.get(f"/api/dialogues/{dialogue_id}").json()
            self.assertEqual("新梦伴", detail["messages"][-1]["quote_author"])
            self.assertEqual(updated_source, detail["messages"][-1]["quote_content"])
        finally:
            self.client.delete(f"/api/dialogues/{dialogue_id}")

    def test_media_messages_can_be_quoted_and_stay_in_sync(self) -> None:
        """图片和小程序应可被引用，摘要与作者变化应自动同步。

        Returns:
            None
        """
        managed_assets = []
        for kind, color in (
            ("message_image", "#1166aa"),
            ("card_image", "#22aa66"),
            ("message_image", "#aa5522"),
        ):
            image_buffer = io.BytesIO()
            Image.new("RGB", (24, 24), color).save(image_buffer, format="PNG")
            response = self.client.post(
                "/api/assets",
                files={"file": (f"{kind}-{color[1:]}.png", image_buffer.getvalue(), "image/png")},
                data={"kind": kind},
            )
            self.assertEqual(200, response.status_code, response.text)
            managed_assets.append(response.json())
        image_url, card_url, reply_url = [asset["url"] for asset in managed_assets]

        dialogue = self.client.post(
            "/api/dialogues",
            json={"title": "客户甲", "self_name": "我方甲"},
        ).json()
        dialogue_id = dialogue["id"]
        revision = dialogue["revision"]
        try:
            image_source = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "customer",
                    "msg_type": "image",
                    "content": image_url,
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, image_source.status_code, image_source.text)
            image_source_body = image_source.json()
            revision = image_source_body["dialogue_revision"]

            image_quote = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "self",
                    "msg_type": "text",
                    "content": "图片回复",
                    "quote_message_id": image_source_body["id"],
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, image_quote.status_code, image_quote.text)
            image_quote_body = image_quote.json()
            revision = image_quote_body["dialogue_revision"]
            self.assertEqual("客户甲", image_quote_body["quote_author"])
            self.assertEqual("[图片]", image_quote_body["quote_content"])

            card_source = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "self",
                    "msg_type": "miniprogram",
                    "content": "",
                    "card": {
                        "brand": "测试品牌",
                        "title": "初始卡片标题",
                        "image": card_url,
                        "footer": "小程序",
                    },
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, card_source.status_code, card_source.text)
            card_source_body = card_source.json()
            revision = card_source_body["dialogue_revision"]

            card_quote = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "customer",
                    "msg_type": "text",
                    "content": "小程序回复",
                    "quote_message_id": card_source_body["id"],
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, card_quote.status_code, card_quote.text)
            card_quote_body = card_quote.json()
            revision = card_quote_body["dialogue_revision"]
            self.assertEqual("我方甲", card_quote_body["quote_author"])
            self.assertEqual(
                "初始卡片标题",
                card_quote_body["quote_content"],
            )

            image_reply = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "self",
                    "msg_type": "image",
                    "content": reply_url,
                    "quote_message_id": card_source_body["id"],
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, image_reply.status_code, image_reply.text)
            image_reply_body = image_reply.json()
            revision = image_reply_body["dialogue_revision"]
            self.assertEqual("image", image_reply_body["msg_type"])
            self.assertEqual(card_source_body["id"], image_reply_body["quote_message_id"])
            self.assertEqual("我方甲", image_reply_body["quote_author"])
            self.assertEqual("初始卡片标题", image_reply_body["quote_content"])

            card_update = self.client.patch(
                f"/api/messages/{card_source_body['id']}",
                json={
                    "card": {
                        "brand": "测试品牌",
                        "title": "更新后的卡片标题",
                        "image": card_url,
                        "footer": "小程序",
                    },
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, card_update.status_code, card_update.text)
            revision = card_update.json()["dialogue_revision"]

            renamed = self.client.patch(
                f"/api/dialogues/{dialogue_id}",
                json={
                    "title": "客户乙",
                    "self_name": "我方乙",
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, renamed.status_code, renamed.text)

            detail = self.client.get(f"/api/dialogues/{dialogue_id}").json()
            messages = {message["id"]: message for message in detail["messages"]}
            updated_image_quote = messages[image_quote_body["id"]]
            updated_card_quote = messages[card_quote_body["id"]]
            updated_image_reply = messages[image_reply_body["id"]]
            self.assertEqual("客户乙", updated_image_quote["quote_author"])
            self.assertEqual("[图片]", updated_image_quote["quote_content"])
            self.assertEqual("我方乙", updated_card_quote["quote_author"])
            self.assertEqual(
                "更新后的卡片标题",
                updated_card_quote["quote_content"],
            )
            self.assertEqual("我方乙", updated_image_reply["quote_author"])
            self.assertEqual(
                "更新后的卡片标题",
                updated_image_reply["quote_content"],
            )

            preview = self.client.get(f"/api/dialogues/{dialogue_id}/preview")
            self.assertEqual(200, preview.status_code)
            self.assertIn('<span class="quote-author">客户乙：</span>', preview.text)
            self.assertIn(
                "更新后的卡片标题",
                preview.text,
            )
            self.assertIn('class="quote-strip has-media"', preview.text)
            self.assertIn('class="quote-mini-icon"', preview.text)
            self.assertIn('class="quote-thumbnail"', preview.text)
            self.assertIn(
                card_url,
                preview.text,
            )
            self.assertIn(
                reply_url,
                preview.text,
            )
        finally:
            self.client.delete(f"/api/dialogues/{dialogue_id}")
            for asset in managed_assets:
                self.client.delete(f"/api/assets/{asset['id']}")

    def test_mock_generation_honors_span(self) -> None:
        """Mock 生成应精确满足消息数和首尾跨度。"""
        response = self.client.post(
            "/api/generate",
            json={
                "direction": "测试客户咨询产品并自然回复",
                "customer_name": "测试客户",
                "self_name": "测试顾问",
                "message_count": 12,
                "time_span_minutes": 90,
                "start_at": "2026-07-21T08:00:00",
            },
        )
        self.assertEqual(202, response.status_code)
        dialogue_id = response.json()["dialogue_id"]
        try:
            detail = self.client.get(f"/api/dialogues/{dialogue_id}").json()
            self.assertEqual("done", detail["gen_status"])
            self.assertEqual("测试客户", detail["title"])
            self.assertEqual("测试顾问", detail["self_name"])
            self.assertEqual(12, len(detail["messages"]))
            first = datetime.fromisoformat(detail["messages"][0]["sent_at"])
            last = datetime.fromisoformat(detail["messages"][-1]["sent_at"])
            self.assertEqual(timedelta(minutes=90), last - first)
        finally:
            self.client.delete(f"/api/dialogues/{dialogue_id}")

    def test_image_message_round_trip_preview_and_export(self) -> None:
        """图片消息应支持上传、创建、替换、预览、引用保护和导出。

        Returns:
            None
        """
        dialogue = self.client.post(
            "/api/dialogues",
            json={"title": "图片消息测试", "device_id": "iphone13"},
        ).json()
        dialogue_id = dialogue["id"]
        revision = dialogue["revision"]
        asset_ids: list[int] = []
        try:
            first_buffer = io.BytesIO()
            Image.new("RGB", (80, 120), "#df4d4d").save(
                first_buffer, format="PNG"
            )
            first_upload = self.client.post(
                "/api/assets",
                files={
                    "file": ("first.png", first_buffer.getvalue(), "image/png")
                },
                data={"kind": "message_image"},
            )
            self.assertEqual(200, first_upload.status_code, first_upload.text)
            first_asset = first_upload.json()
            asset_ids.append(first_asset["id"])

            invalid_remote = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "customer",
                    "msg_type": "image",
                    "content": "https://example.com/not-managed.png",
                    "base_revision": revision,
                },
            )
            self.assertEqual(422, invalid_remote.status_code)

            created = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "customer",
                    "msg_type": "image",
                    "content": first_asset["url"],
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, created.status_code, created.text)
            image_message = created.json()
            revision = image_message["dialogue_revision"]
            self.assertEqual("image", image_message["msg_type"])
            self.assertEqual(first_asset["url"], image_message["content"])

            second_buffer = io.BytesIO()
            Image.new("RGB", (160, 90), "#07c160").save(
                second_buffer, format="PNG"
            )
            second_upload = self.client.post(
                "/api/assets",
                files={
                    "file": ("second.png", second_buffer.getvalue(), "image/png")
                },
                data={"kind": "message_image"},
            )
            self.assertEqual(200, second_upload.status_code, second_upload.text)
            second_asset = second_upload.json()
            asset_ids.append(second_asset["id"])

            replaced = self.client.patch(
                f"/api/messages/{image_message['id']}",
                json={
                    "content": second_asset["url"],
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, replaced.status_code, replaced.text)
            revision = replaced.json()["dialogue_revision"]
            self.assertEqual(second_asset["url"], replaced.json()["content"])

            released = self.client.delete(f"/api/assets/{first_asset['id']}")
            self.assertEqual(200, released.status_code, released.text)
            asset_ids.remove(first_asset["id"])

            text_message = self.client.post(
                f"/api/dialogues/{dialogue_id}/messages",
                json={
                    "role": "self",
                    "msg_type": "text",
                    "content": "图片已收到",
                    "base_revision": revision,
                },
            )
            self.assertEqual(200, text_message.status_code, text_message.text)
            revision = text_message.json()["dialogue_revision"]

            preview = self.client.get(f"/api/dialogues/{dialogue_id}/preview")
            self.assertEqual(200, preview.status_code)
            self.assertIn('class="image-message"', preview.text)
            self.assertIn(second_asset["url"], preview.text)

            in_use = self.client.delete(f"/api/assets/{second_asset['id']}")
            self.assertEqual(409, in_use.status_code)

            approved = self.client.post(
                f"/api/dialogues/{dialogue_id}/approve",
                json={"base_revision": revision},
            )
            self.assertEqual(200, approved.status_code, approved.text)

            exported = self.client.post(
                f"/api/dialogues/{dialogue_id}/export",
                json={"scale": 2},
            )
            self.assertEqual(202, exported.status_code, exported.text)
            export_result = self.client.get(
                f"/api/exports/{exported.json()['id']}"
            ).json()
            self.assertEqual("done", export_result["status"], export_result.get("error"))
            self.assertTrue(export_result["urls"])
        finally:
            self.client.delete(f"/api/dialogues/{dialogue_id}")
            for asset_id in asset_ids:
                self.client.delete(f"/api/assets/{asset_id}")

    def test_asset_and_corpus_validation(self) -> None:
        """图片应写入可信元数据，语料重复上传应返回 409。"""
        image_buffer = io.BytesIO()
        Image.new("RGB", (32, 24), "#07c160").save(image_buffer, format="PNG")
        uploaded = self.client.post(
            "/api/assets",
            files={"file": ("avatar.png", image_buffer.getvalue(), "image/png")},
            data={"kind": "avatar"},
        )
        self.assertEqual(200, uploaded.status_code)
        asset = uploaded.json()
        self.assertEqual(32, asset["width"])
        self.assertEqual(24, asset["height"])
        self.assertEqual("image/png", asset["mime_type"])
        self.assertEqual(64, len(asset["sha256"]))
        self.assertEqual(
            200, self.client.delete(f"/api/assets/{asset['id']}").status_code
        )

        content = "客户: 想了解产品\n顾问: 我先了解一下您的需求".encode()
        first = self.client.post(
            "/api/corpus",
            files={"file": ("sample.txt", content, "text/plain")},
        )
        self.assertEqual(202, first.status_code)
        doc = first.json()
        self.assertEqual("ready", self.client.get("/api/corpus").json()[0]["status"])

        detail = self.client.get(f"/api/corpus/{doc['id']}")
        self.assertEqual(200, detail.status_code, detail.text)
        report = detail.json()["cleaning_report"]
        self.assertEqual(2, report["input_units"])
        self.assertGreaterEqual(report["chunk_count"], 1)

        chunks = self.client.get(f"/api/corpus/{doc['id']}/chunks")
        self.assertEqual(200, chunks.status_code, chunks.text)
        self.assertTrue(chunks.json())
        self.assertEqual(1, chunks.json()[0]["source_locator"]["message_start"])
        self.assertEqual(2, chunks.json()[0]["source_locator"]["message_end"])

        searched = self.client.post(
            "/api/knowledge/search",
            json={"query": "想了解产品", "top_k": 3},
        )
        self.assertEqual(200, searched.status_code, searched.text)
        self.assertTrue(searched.json())
        self.assertEqual(doc["id"], searched.json()[0]["document_id"])
        self.assertTrue(searched.json()[0]["chunk_id"])

        reindexed = self.client.post(f"/api/corpus/{doc['id']}/reindex")
        self.assertEqual(202, reindexed.status_code, reindexed.text)
        after_reindex = self.client.get(f"/api/corpus/{doc['id']}").json()
        self.assertEqual("ready", after_reindex["status"])
        self.assertEqual(100, after_reindex["progress"])

        duplicate = self.client.post(
            "/api/corpus",
            files={"file": ("copy.txt", content, "text/plain")},
        )
        self.assertEqual(409, duplicate.status_code)
        self.assertEqual(
            200, self.client.delete(f"/api/corpus/{doc['id']}").status_code
        )

    def test_failed_corpus_can_retry_and_delete(self) -> None:
        """清洗后无有效内容的文档应失败，并允许人工重试和删除。"""
        uploaded = self.client.post(
            "/api/corpus",
            files={
                "file": (
                    "invalid-symbols.txt",
                    "😀😀😀".encode("utf-8"),
                    "text/plain",
                )
            },
        )
        self.assertEqual(202, uploaded.status_code, uploaded.text)
        document_id = uuid.UUID(uploaded.json()["id"])

        failed = self.client.get(f"/api/corpus/{document_id}")
        self.assertEqual("failed", failed.json()["status"])
        self.assertEqual("clean", failed.json()["stage"])
        self.assertTrue(failed.json()["error"])

        retried = self.client.post(f"/api/corpus/{document_id}/retry")
        self.assertEqual(202, retried.status_code, retried.text)
        self.assertEqual(
            "failed",
            self.client.get(f"/api/corpus/{document_id}").json()["status"],
        )
        self.assertEqual(
            200,
            self.client.delete(f"/api/corpus/{document_id}").status_code,
        )

    def test_worker_recovers_a_running_job_without_heartbeat(self) -> None:
        """Worker 异常退出留下的无心跳任务应重新入队并被新 Worker 领取。"""
        uploaded = self.client.post(
            "/api/corpus",
            files={
                "file": (
                    "worker-recovery.txt",
                    "客户: 需要了解恢复测试\n顾问: 可以继续处理任务".encode(),
                    "text/plain",
                )
            },
        )
        self.assertEqual(202, uploaded.status_code, uploaded.text)
        document_id = uuid.UUID(uploaded.json()["id"])
        try:
            with SessionLocal() as db:
                job = db.scalar(
                    select(KnowledgeIngestJob)
                    .where(KnowledgeIngestJob.document_id == document_id)
                    .order_by(KnowledgeIngestJob.created_at.desc())
                )
                self.assertIsNotNone(job)
                assert job is not None
                job.status = "running"
                job.heartbeat_at = None
                job.worker_id = "stopped-worker"
                job.finished_at = None
                db.commit()
                job_id = job.id

            with SessionLocal() as db:
                claimed_id = next_job_id(db, "replacement-worker")
                self.assertEqual(job_id, claimed_id)
                recovered = db.get(KnowledgeIngestJob, job_id)
                self.assertIsNotNone(recovered)
                assert recovered is not None
                self.assertEqual("running", recovered.status)
                self.assertEqual("replacement-worker", recovered.worker_id)
                recovered.status = "done"
                recovered.finished_at = datetime.now(timezone.utc)
                db.commit()
        finally:
            self.client.delete(f"/api/corpus/{document_id}")


if __name__ == "__main__":
    unittest.main()
