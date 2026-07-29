"""生成、时间轴和语料服务单元测试。"""

from __future__ import annotations

import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app.devices import get_device
from app.knowledge.chunkers.pipeline import chunk_units
from app.knowledge.cleaners.privacy import redact_text
from app.knowledge.domain import CleanUnit
from app.knowledge.parsers.csv_parser import parse_csv
from app.knowledge.parsers.docx import parse_docx
from app.knowledge.parsers.xls import parse_xls
from app.knowledge.parsers.xlsx import parse_xlsx
from app.knowledge.retrieval import RetrievalResult
from app.services.generator import _build_prompt, _build_timeline, _mock_draft
from app.services.rag import GenerationEvidence, parse_and_chunk, redact_personal_data
from app.services.renderer import (
    ScreenshotResult,
    _format_marker,
    _format_wecom_marker,
    _paginate,
    render_snapshot_html,
)


class GeneratorTests(unittest.TestCase):
    """生成服务的纯函数测试。"""

    def test_mock_count_and_time_span_are_exact(self) -> None:
        """Mock 条数和时间跨度必须精确匹配请求。"""
        for count, span in ((2, 10), (12, 60), (25, 1440), (100, 10_080)):
            draft = _mock_draft("测试方向", count)
            timeline = _build_timeline(
                draft,
                datetime(2026, 7, 21, 8, 0),
                span,
            )
            actual_span = int(
                (timeline[-1] - timeline[0]).total_seconds() // 60
            )
            self.assertEqual(count, len(draft.messages))
            self.assertEqual(span, actual_span)
            self.assertEqual(sorted(timeline), timeline)

    def test_build_prompt_includes_typed_knowledge_sections(self) -> None:
        """Prompt 必须按风格/产品/案例/片段分区注入知识库。"""
        evidence = GenerationEvidence(
            style=[
                RetrievalResult(
                    chunk_id=uuid.uuid4(),
                    document_id=uuid.uuid4(),
                    content="顾问小李沟通风格：温和有耐心；回复特点：先安抚再建议",
                    score=0.9,
                    corpus_type="style",
                    metadata={},
                )
            ],
            product=[
                RetrievalResult(
                    chunk_id=uuid.uuid4(),
                    document_id=uuid.uuid4(),
                    content="产品名称:益生碱 | 产品促单话术:调理弱碱性体质",
                    score=0.8,
                    corpus_type="product",
                    metadata={},
                )
            ],
            case=[
                RetrievalResult(
                    chunk_id=uuid.uuid4(),
                    document_id=uuid.uuid4(),
                    content="健康顾问-小李: 能理解你的担心\n客户: 那我怎么安排",
                    score=0.7,
                    corpus_type="case",
                    metadata={},
                )
            ],
            snippet=[],
        )
        messages = _build_prompt(
            direction="引导客户了解益生碱",
            evidence=evidence,
            message_count=12,
            time_span_minutes=60,
            ui_type="wechat",
            customer_name="婷婷",
            self_name="小李",
        )
        user = messages[1]["content"]
        self.assertIn("<communication_style>", user)
        self.assertIn("先安抚再建议", user)
        self.assertIn("<product_info>", user)
        self.assertIn("益生碱", user)
        self.assertIn("<chat_cases>", user)
        self.assertIn("能理解你的担心", user)
        self.assertIn("<extra_snippets>", user)


class StyleChunkTests(unittest.TestCase):
    """风格类段落应被标成 style，而不是普通 snippet。"""

    def test_style_paragraph_classified_as_style(self) -> None:
        """包含沟通风格与回复特点的段落应输出 style 切片。"""
        units = [
            CleanUnit(
                text=(
                    "顾问小李沟通风格：温和、有耐心、像朋友一样陪伴客户。"
                    "顾问小李回复特点：先安抚客户情绪，再解释原因，最后给出下一步建议。"
                ),
                unit_type="paragraph",
                source_locator={"paragraph_no": 1},
            )
        ]
        chunks = chunk_units(units)
        self.assertTrue(chunks)
        self.assertEqual("style", chunks[0].corpus_type)


class RagTests(unittest.TestCase):
    """语料解析与基础脱敏测试。"""

    def test_redaction(self) -> None:
        """手机号、身份证号和显式微信号必须被替换。"""
        source = "电话13800138000 身份证11010519491231002X 微信号: abc_123"
        redacted = redact_personal_data(source)
        self.assertNotIn("13800138000", redacted)
        self.assertNotIn("11010519491231002X", redacted)
        self.assertNotIn("abc_123", redacted)

    def test_plain_text_chunking(self) -> None:
        """普通文本可被解析为非空切片。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corpus.txt"
            path.write_text("客户: 你好\n顾问: 您好\n\n场景二的普通话术", encoding="utf-8")
            chunks = parse_and_chunk(path, "txt")
        self.assertTrue(chunks)
        self.assertTrue(all(chunk.strip() for chunk in chunks))

    def test_csv_parser_preserves_structured_fields_and_row_number(self) -> None:
        """CSV 问答数据应保留字段结构和原始行号。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "qa.csv"
            path.write_text(
                "产品,问题,回答\n基础方案,如何预约,请先登记需求\n",
                encoding="utf-8",
            )
            parsed = parse_csv(path)

        self.assertEqual(1, len(parsed.units))
        unit = parsed.units[0]
        self.assertEqual("qa_row", unit.unit_type)
        self.assertEqual({"row_no": 2}, unit.source_locator)
        self.assertEqual("基础方案", unit.fields["产品"])
        self.assertEqual("如何预约", unit.fields["问题"])

    def test_xlsx_parser_preserves_sheet_and_row_number(self) -> None:
        """XLSX 数据应保留工作表名称和原始行号。"""
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "products.xlsx"
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "产品资料"
            worksheet.append(["产品名称", "说明"])
            worksheet.append(["进阶方案", "适用于已完成初步沟通的客户"])
            workbook.save(path)
            workbook.close()

            parsed = parse_xlsx(path)

        self.assertEqual(1, len(parsed.units))
        unit = parsed.units[0]
        self.assertEqual("product", unit.unit_type)
        self.assertEqual(
            {"sheet_name": "产品资料", "row_no": 2},
            unit.source_locator,
        )

    def test_xls_parser_preserves_sheet_and_row_number(self) -> None:
        """旧版 XLS 数据应保留工作表名称、行号与产品字段。"""
        import xlrd

        class FakeSheet:
            """提供 parse_xls 所需的最小 xlrd 工作表接口。"""

            name = "旧版产品资料"
            visibility = 0
            rows = [
                ["产品名称", "说明"],
                ["基础方案", "适用于初次咨询的客户"],
            ]
            nrows = len(rows)
            ncols = len(rows[0])

            def cell(self, row_index: int, column_index: int) -> xlrd.sheet.Cell:
                """返回指定位置的文本单元格。"""
                return xlrd.sheet.Cell(
                    xlrd.XL_CELL_TEXT,
                    self.rows[row_index][column_index],
                )

        class FakeWorkbook:
            """提供 parse_xls 所需的最小 xlrd 工作簿接口。"""

            nsheets = 1
            datemode = 0

            def __init__(self) -> None:
                self.sheet = FakeSheet()
                self.released = False

            def sheet_by_index(self, _index: int) -> FakeSheet:
                """返回唯一的测试工作表。"""
                return self.sheet

            def release_resources(self) -> None:
                """记录解析器已释放工作簿资源。"""
                self.released = True

        workbook = FakeWorkbook()
        with patch("xlrd.open_workbook", return_value=workbook):
            parsed = parse_xls(Path("products.xls"))

        self.assertTrue(workbook.released)
        self.assertEqual(1, len(parsed.units))
        unit = parsed.units[0]
        self.assertEqual("product", unit.unit_type)
        self.assertEqual("基础方案", unit.fields["产品名称"])
        self.assertEqual(
            {"sheet_name": "旧版产品资料", "row_no": 2},
            unit.source_locator,
        )

    def test_docx_parser_preserves_paragraphs_chats_and_tables(self) -> None:
        """DOCX 应识别聊天段落，并保留表格行的来源与字段。"""
        from docx import Document

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cases.docx"
            document = Document()
            document.add_heading("完整聊天案例", level=1)
            document.add_paragraph("客户：这个产品怎么使用？")
            document.add_paragraph("顾问：建议按照说明分阶段使用。")
            table = document.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "产品名称"
            table.cell(0, 1).text = "说明"
            table.cell(1, 0).text = "进阶方案"
            table.cell(1, 1).text = "适用于已完成初步沟通的客户"
            document.save(path)

            parsed = parse_docx(path)

        chat_units = [unit for unit in parsed.units if unit.unit_type == "chat_message"]
        product_units = [unit for unit in parsed.units if unit.unit_type == "product"]
        self.assertEqual(2, len(chat_units))
        self.assertEqual("客户", chat_units[0].speaker)
        self.assertEqual({"paragraph_no": 2, "message_no": 1}, chat_units[0].source_locator)
        self.assertEqual(1, len(product_units))
        self.assertEqual("进阶方案", product_units[0].fields["产品名称"])
        self.assertEqual({"table_no": 1, "row_no": 2}, product_units[0].source_locator)

    def test_docx_parser_splits_wechat_export_messages_in_one_paragraph(self) -> None:
        """同一 Word 段落中的多条微信导出消息应分别成为聊天单元。"""
        from docx import Document

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wechat-export.docx"
            document = Document()
            document.add_paragraph(
                "完整案例\n"
                "客户甲@微信@微信联系人 2026/07/24 10:00:00\n"
                "这个产品怎么使用？\n\n"
                "健康顾问-小李 2026/07/24 10:01:00\n"
                "建议按照说明分阶段使用。"
            )
            document.save(path)

            parsed = parse_docx(path)

        chats = [unit for unit in parsed.units if unit.unit_type == "chat_message"]
        self.assertEqual(2, len(chats))
        self.assertEqual("客户甲", chats[0].speaker)
        self.assertEqual("这个产品怎么使用？", chats[0].text)
        self.assertEqual("健康顾问-小李", chats[1].speaker)
        self.assertEqual(datetime(2026, 7, 24, 10, 1), chats[1].sent_at)

    def test_privacy_cleaner_redacts_contact_and_transaction_fields(self) -> None:
        """邮箱、订单号和详细地址不得进入清洗后的知识正文。"""
        source = (
            "邮箱 user@example.com | 订单号: OD202607240001 | "
            "详细地址: 上海市浦东新区测试路88号"
        )
        redacted, stats = redact_text(source)

        self.assertNotIn("user@example.com", redacted)
        self.assertNotIn("OD202607240001", redacted)
        self.assertNotIn("测试路88号", redacted)
        self.assertEqual(1, stats["email"])
        self.assertEqual(1, stats["order_no"])
        self.assertEqual(1, stats["address"])


class RendererTests(unittest.TestCase):
    """导出画布与分页测试。"""

    def test_wecom_marker_uses_weekday_only_in_current_week(self) -> None:
        """企微昨天优先显示昨天，当前周显示星期，非当前周显示日期。"""
        now = datetime(2026, 7, 23, 4, 0)  # 北京时间星期四 12:00
        current_week = datetime(2026, 7, 20, 8, 45)  # 北京时间星期一 16:45
        yesterday = datetime(2026, 7, 22, 1, 26)  # 北京时间星期三 09:26
        previous_week = datetime(2026, 7, 19, 8, 45)  # 北京时间星期日 16:45
        previous_year = datetime(2025, 12, 31, 16, 5)  # 北京时间 2026-01-01

        self.assertEqual("星期一 16:45", _format_wecom_marker(current_week, now))
        self.assertEqual("昨天 09:26", _format_wecom_marker(yesterday, now))
        self.assertEqual("7月19日 16:45", _format_wecom_marker(previous_week, now))
        self.assertEqual("1月1日 00:05", _format_wecom_marker(previous_year, now))
        self.assertEqual("7月20日 16:45", _format_marker(current_week, now))

    def test_wecom_uses_independent_navigation_and_composer(self) -> None:
        """企微应使用专属 UI，个微仍保留原有导航和输入栏。"""
        snapshot = {
            "schema_version": "1.0",
            "dialogue": {
                "id": 9,
                "title": "客户名称",
                "self_name": "我方",
                "ui_type": "wecom",
                "device_id": "iphone13",
                "self_avatar": None,
                "customer_avatar": None,
                "status_bar": None,
                "revision": 1,
                "review_status": "draft",
            },
            "messages": [
                {
                    "id": 91,
                    "sort": 1024,
                    "role": "self",
                    "msg_type": "text",
                    "content": "企业微信消息",
                    "quote_author": None,
                    "quote_content": None,
                    "quote_message_id": None,
                    "card": None,
                    "sent_at": "2026-07-23T01:41:00",
                    "avatar_override": None,
                },
                {
                    "id": 92,
                    "sort": 2048,
                    "role": "customer",
                    "msg_type": "miniprogram",
                    "content": "",
                    "quote_author": None,
                    "quote_content": None,
                    "quote_message_id": None,
                    "card": {
                        "brand": "品牌",
                        "logo": None,
                        "title": "即刻探索",
                        "image": None,
                        "footer": "小程序",
                    },
                    "sent_at": "2026-07-23T01:42:00",
                    "avatar_override": None,
                },
                {
                    "id": 93,
                    "sort": 3072,
                    "role": "self",
                    "msg_type": "text",
                    "content": "回复内容",
                    "quote_author": "客户名称",
                    "quote_content": "即刻探索",
                    "quote_message_id": 92,
                    "card": None,
                    "sent_at": "2026-07-23T01:43:00",
                    "avatar_override": None,
                },
                {
                    "id": 94,
                    "sort": 4096,
                    "role": "customer",
                    "msg_type": "image",
                    "content": "/static/assets/33333333333333333333333333333333.png",
                    "quote_author": None,
                    "quote_content": None,
                    "quote_message_id": None,
                    "card": None,
                    "sent_at": "2026-07-23T01:44:00",
                    "avatar_override": None,
                },
                {
                    "id": 95,
                    "sort": 5120,
                    "role": "self",
                    "msg_type": "text",
                    "content": "图片引用回复",
                    "quote_author": "客户名称",
                    "quote_content": "[图片]",
                    "quote_message_id": 94,
                    "card": None,
                    "sent_at": "2026-07-23T01:45:00",
                    "avatar_override": None,
                },
                {
                    "id": 96,
                    "sort": 6144,
                    "role": "customer",
                    "msg_type": "text",
                    "content": "文字引用回复",
                    "quote_author": "我方",
                    "quote_content": "企业微信消息",
                    "quote_message_id": 91,
                    "card": None,
                    "sent_at": "2026-07-23T01:46:00",
                    "avatar_override": None,
                },
            ],
        }
        wecom_html = render_snapshot_html(snapshot)
        self.assertIn('class="navbar wecom-navbar"', wecom_html)
        self.assertIn("--bubble-self:#c3e3fa", wecom_html)
        self.assertIn('class="wecom-source">@微信', wecom_html)
        self.assertIn('class="wecom-contact-icon" viewBox="0 0 49 51"', wecom_html)
        self.assertIn('class="wecom-contact-switch"', wecom_html)
        self.assertIn('class="wecom-contact-switch-dot"', wecom_html)
        self.assertIn('class="wecom-more-icon" viewBox="0 0 56 12"', wecom_html)
        self.assertNotIn("wecom-status-identity", wecom_html)
        self.assertIn('class="wecom-composer"', wecom_html)
        self.assertIn("发消息或按住...", wecom_html)
        self.assertNotIn("发消息或按住说话...", wecom_html)
        self.assertIn("服务总结", wecom_html)
        self.assertIn('class="wecom-service-summary-icon"', wecom_html)
        self.assertNotIn("服务总结<i", wecom_html)
        self.assertIn('class="wecom-business-card-icon"', wecom_html)
        self.assertIn("企业名片", wecom_html)
        self.assertIn('class="wecom-payment-request-icon"', wecom_html)
        self.assertIn("发起收款", wecom_html)
        self.assertIn('class="wecom-customer-transfer-icon"', wecom_html)
        self.assertIn("客户转账", wecom_html)
        self.assertNotIn('class="delivery-status"', wecom_html)
        self.assertIn('class="bubble wecom-text-bubble"', wecom_html)
        self.assertIn('class="quote-strip wecom-quote-miniprogram"', wecom_html)
        self.assertIn('class="wecom-quote-program-icon"', wecom_html)
        self.assertIn('viewBox="0 0 1025 1024"', wecom_html)
        self.assertIn('rx="170" fill="#00B240"', wecom_html)
        self.assertIn('fill="#00B240"', wecom_html)
        self.assertIn("width:16px;height:16px;flex:0 0 16px", wecom_html)
        self.assertIn("transform:translate(205px,205px) scale(.6)", wecom_html)
        self.assertIn('class="wecom-quote-program-title">即刻探索', wecom_html)
        self.assertIn('class="quote-strip wecom-quote-image"', wecom_html)
        self.assertIn('class="wecom-quote-image-thumbnail"', wecom_html)
        self.assertIn('class="quote-strip wecom-quote-text"', wecom_html)
        self.assertIn("width:44px;height:44px", wecom_html)
        self.assertIn(".mp-card{width:220px", wecom_html)
        self.assertIn("width:calc(100% - 24px)", wecom_html)
        self.assertIn("color:#6f86e8", wecom_html)
        self.assertIn('class="chat wecom-chat"', wecom_html)
        self.assertIn(".wecom-chat .image-message{max-width:140px;max-height:140px", wecom_html)
        self.assertIn(".wecom-chat .image-message img{max-width:140px;max-height:140px", wecom_html)

        snapshot["dialogue"]["ui_type"] = "wechat"
        wechat_html = render_snapshot_html(snapshot)
        self.assertNotIn("wecom-navbar", wechat_html)
        self.assertNotIn("wecom-composer", wechat_html)
        self.assertNotIn("delivery-status", wechat_html)
        self.assertNotIn("wecom-quote-miniprogram", wechat_html)
        self.assertNotIn("wecom-quote-image", wechat_html)
        self.assertNotIn("wecom-quote-text", wechat_html)
        self.assertNotIn(".mp-card{width:220px", wechat_html)
        self.assertIn('class="chat wechat-chat"', wechat_html)
        self.assertNotIn('class="chat wecom-chat"', wechat_html)
        self.assertNotIn(".wecom-chat .image-message{max-width:140px;max-height:140px", wechat_html)
        self.assertIn(".wechat-chat .image-message{max-width:180px;max-height:180px", wechat_html)
        self.assertIn(".wechat-chat .image-message img{max-width:180px;max-height:180px", wechat_html)
        self.assertIn(".mp-card{width:256px", wechat_html)
        self.assertIn('class="inputbar"', wechat_html)

    def test_customer_messages_render_as_white_bubbles(self) -> None:
        """客户角色必须映射为 other 类并使用白色气泡样式。"""
        snapshot = {
            "schema_version": "1.0",
            "dialogue": {
                "id": 1,
                "title": "测试",
                "self_name": "梦伴",
                "ui_type": "wechat",
                "device_id": "chat1080x1860",
                "self_avatar": None,
                "customer_avatar": None,
                "status_bar": {
                    "network": "5GA",
                    "carrier": "中国移动",
                    "wifi": False,
                    "battery": 66,
                },
                "revision": 1,
                "review_status": "draft",
            },
            "messages": [
                {
                    "id": 1,
                    "sort": 1024,
                    "role": "customer",
                    "msg_type": "text",
                    "content": "客户消息",
                    "quote_author": "BIG.Boom",
                    "quote_content": "被引用的原消息",
                    "quote_message_id": None,
                    "card": None,
                    "sent_at": "2026-07-22T09:58:00",
                    "avatar_override": None,
                },
                {
                    "id": 2,
                    "sort": 2048,
                    "role": "self",
                    "msg_type": "miniprogram",
                    "content": None,
                    "quote_author": None,
                    "quote_content": None,
                    "quote_message_id": None,
                    "card": {
                        "brand": "测试品牌",
                        "title": "测试小程序卡片",
                        "image": "/static/assets/11111111111111111111111111111111.png",
                        "footer": "小程序",
                    },
                    "sent_at": "2026-07-22T09:59:00",
                    "avatar_override": None,
                },
                {
                    "id": 3,
                    "sort": 3072,
                    "role": "customer",
                    "msg_type": "image",
                    "content": "/static/assets/00000000000000000000000000000000.png",
                    "quote_author": None,
                    "quote_content": None,
                    "quote_message_id": None,
                    "card": None,
                    "sent_at": "2026-07-22T10:00:00",
                    "avatar_override": None,
                },
                {
                    "id": 4,
                    "sort": 4096,
                    "role": "self",
                    "msg_type": "text",
                    "content": "图片回复",
                    "quote_author": "测试客户",
                    "quote_content": "[图片]",
                    "quote_message_id": 3,
                    "card": None,
                    "sent_at": "2026-07-22T10:01:00",
                    "avatar_override": None,
                },
                {
                    "id": 5,
                    "sort": 5120,
                    "role": "customer",
                    "msg_type": "text",
                    "content": "小程序回复",
                    "quote_author": "梦伴",
                    "quote_content": "测试小程序卡片",
                    "quote_message_id": 2,
                    "card": None,
                    "sent_at": "2026-07-22T10:02:00",
                    "avatar_override": None,
                },
                {
                    "id": 6,
                    "sort": 6144,
                    "role": "self",
                    "msg_type": "image",
                    "content": "/static/assets/22222222222222222222222222222222.png",
                    "quote_author": "梦伴",
                    "quote_content": "测试小程序卡片",
                    "quote_message_id": 2,
                    "card": None,
                    "sent_at": "2026-07-22T10:03:00",
                    "avatar_override": None,
                },
            ],
        }
        html = render_snapshot_html(snapshot, "chat1080x1860")
        self.assertIn('class="msg other"', html)
        self.assertIn(".msg.other .bubble{background:var(--bubble-other);}", html)
        self.assertIn('class="quote-strip"', html)
        self.assertIn('class="quote-text"', html)
        self.assertIn("BIG.Boom：被引用的原消息", html)
        self.assertIn("max-width:calc(100% - 8px)", html)
        self.assertIn("-webkit-line-clamp:2", html)
        self.assertIn("max-height:2.9em", html)
        self.assertIn(".mp-card{width:256px", html)
        self.assertIn(".msg.self .mp-card,.msg.other .mp-card{background:#fff;}", html)
        self.assertIn("aspect-ratio:5/4", html)
        self.assertIn(".mp-foot{display:flex;align-items:center;gap:6px", html)
        self.assertIn(".mp-foot svg{width:12px;height:12px", html)
        self.assertIn('viewBox="0 0 1025 1024"', html)
        self.assertIn(".msg.self .mp-card::after{display:block", html)
        self.assertIn('class="image-message"', html)
        self.assertIn("max-width:220px;max-height:300px", html)
        self.assertIn('class="quote-strip has-media"', html)
        self.assertIn('class="quote-mini-icon"', html)
        self.assertIn('class="quote-thumbnail"', html)
        self.assertIn("width:32px;height:32px", html)
        current_time = datetime.now(timezone.utc).astimezone(
            timezone(timedelta(hours=8))
        ).strftime("%H:%M")
        self.assertIn(current_time, html)
        self.assertIn('class="sb-time"', html)
        self.assertIn("5GA", html)
        self.assertIn("中国移动", html)
        self.assertNotIn("sb-bluetooth", html)
        self.assertIn('class="sb-battery-fill"', html)
        self.assertIn('fill="#111"', html)

        snapshot["dialogue"]["status_bar"]["battery"] = 20
        low_battery_html = render_snapshot_html(snapshot)
        self.assertIn('class="sb-battery-fill"', low_battery_html)
        self.assertIn('fill="#ffcc00"', low_battery_html)

        snapshot["dialogue"]["status_bar"]["battery"] = 10
        critical_battery_html = render_snapshot_html(
            snapshot, device_id="androidgeneric"
        )
        self.assertIn('class="sb-battery-fill"', critical_battery_html)
        self.assertIn('fill="#ff3b30"', critical_battery_html)

    def test_fixed_chat_canvas_pages_are_1080x1860(self) -> None:
        """聊天长图预设的每一页都应固定为 1080×1860 像素。"""
        device = get_device("chat1080x1860")
        self.assertEqual({"width": 1080, "height": 1860}, device["output_size"])
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.png"
            Image.new("RGB", (1080, 2500), "#ededed").save(source)
            result = ScreenshotResult(source, [0, 1200, 1800, 2500])
            pages = _paginate(result, 3, output_size=device["output_size"])
            try:
                sizes = []
                for path in pages:
                    with Image.open(path) as image:
                        sizes.append(image.size)
                self.assertEqual([(1080, 1860), (1080, 1860)], sizes)
            finally:
                for path in pages:
                    path.unlink(missing_ok=True)

    def test_standard_device_long_dialogue_is_paginated_by_viewport(self) -> None:
        """普通机型超出逻辑视口高度时应输出多张完整画布。"""
        device = get_device("iphone13")
        output_size = {
            "width": device["viewport"]["width"] * 2,
            "height": device["viewport"]["height"] * 2,
        }
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.png"
            Image.new("RGB", (output_size["width"], 3000), "#ededed").save(source)
            result = ScreenshotResult(source, [0, 1500, 2800, 3000])
            pages = _paginate(result, 2, output_size=output_size)
            try:
                self.assertEqual(2, len(pages))
                sizes = []
                for path in pages:
                    with Image.open(path) as image:
                        sizes.append(image.size)
                self.assertEqual([(780, 1688), (780, 1688)], sizes)
            finally:
                for path in pages:
                    path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
