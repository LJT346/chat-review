"""将 Markdown 用户教程渲染为 PDF。

示例::

    python -m scripts.md_to_pdf docs/用户使用教程.md docs/用户使用教程.pdf
"""

from __future__ import annotations

import argparse
import html
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

_HEADING = re.compile(r"^(#{1,3})\s+(.+)$")
_TABLE_SEP = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
_HR = re.compile(r"^-{3,}\s*$")
_UL = re.compile(r"^[-*]\s+(.+)$")
_OL = re.compile(r"^(\d+)\.\s+(.+)$")
_EMPTY = re.compile(r"^\s*$")


def _inline(text: str) -> str:
    """转义后处理行内代码与粗体。"""
    parts: list[str] = []
    cursor = 0
    for match in re.finditer(r"`([^`]+)`|\*\*([^*]+)\*\*", text):
        parts.append(html.escape(text[cursor : match.start()]))
        if match.group(1) is not None:
            parts.append(f"<code>{html.escape(match.group(1))}</code>")
        else:
            parts.append(f"<strong>{html.escape(match.group(2))}</strong>")
        cursor = match.end()
    parts.append(html.escape(text[cursor:]))
    return "".join(parts)


def _parse_table(lines: list[str], start: int) -> tuple[str, int]:
    """从 ``start`` 解析 Markdown 表格，返回 HTML 与下一行下标。"""
    rows: list[list[str]] = []
    index = start
    while index < len(lines) and lines[index].strip().startswith("|"):
        if _TABLE_SEP.match(lines[index].strip()):
            index += 1
            continue
        cells = [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
        rows.append(cells)
        index += 1
    if not rows:
        return "", start + 1
    head, *body = rows
    thead = "".join(f"<th>{_inline(cell)}</th>" for cell in head)
    tbody_rows = []
    for row in body:
        tbody_rows.append(
            "<tr>" + "".join(f"<td>{_inline(cell)}</td>" for cell in row) + "</tr>"
        )
    table = (
        "<table><thead><tr>"
        + thead
        + "</tr></thead><tbody>"
        + "".join(tbody_rows)
        + "</tbody></table>"
    )
    return table, index


def markdown_to_html(source: str, title: str) -> str:
    """把简易 Markdown 转为可打印 HTML。

    Args:
        source: Markdown 原文。
        title: 文档标题。

    Returns:
        str: 完整 HTML 文档。
    """
    lines = source.splitlines()
    body: list[str] = []
    index = 0
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            body.append("<p>" + _inline(" ".join(paragraph)) + "</p>")
            paragraph = []

    while index < len(lines):
        line = lines[index]
        if _EMPTY.match(line):
            flush_paragraph()
            index += 1
            continue
        if _HR.match(line.strip()):
            flush_paragraph()
            body.append("<hr>")
            index += 1
            continue
        heading = _HEADING.match(line)
        if heading:
            flush_paragraph()
            level = len(heading.group(1))
            body.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            index += 1
            continue
        if line.strip().startswith("|"):
            flush_paragraph()
            table_html, index = _parse_table(lines, index)
            body.append(table_html)
            continue
        ul = _UL.match(line)
        if ul:
            flush_paragraph()
            items = [ul.group(1)]
            index += 1
            while index < len(lines):
                nxt = _UL.match(lines[index])
                if not nxt:
                    break
                items.append(nxt.group(1))
                index += 1
            body.append(
                "<ul>"
                + "".join(f"<li>{_inline(item)}</li>" for item in items)
                + "</ul>"
            )
            continue
        ol = _OL.match(line)
        if ol:
            flush_paragraph()
            items = [ol.group(2)]
            index += 1
            while index < len(lines):
                nxt = _OL.match(lines[index])
                if not nxt:
                    break
                items.append(nxt.group(2))
                index += 1
            body.append(
                "<ol>"
                + "".join(f"<li>{_inline(item)}</li>" for item in items)
                + "</ol>"
            )
            continue
        paragraph.append(line.strip())
        index += 1
    flush_paragraph()

    style = """
    @page { size: A4; margin: 18mm 16mm; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC",
        "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
      font-size: 11pt; line-height: 1.65; color: #1f2328;
    }
    h1 { font-size: 20pt; margin: 0 0 12pt; border-bottom: 2px solid #07c160; padding-bottom: 8pt; }
    h2 { font-size: 14pt; margin: 18pt 0 8pt; color: #0b5; page-break-after: avoid; }
    h3 { font-size: 12pt; margin: 14pt 0 6pt; color: #243029; page-break-after: avoid; }
    p, li { margin: 0 0 6pt; }
    ul, ol { margin: 0 0 10pt; padding-left: 1.4em; }
    table { width: 100%; border-collapse: collapse; margin: 8pt 0 12pt; font-size: 10pt; }
    th, td { border: 1px solid #d0d7de; padding: 6pt 8pt; text-align: left; vertical-align: top; }
    th { background: #f6f8fa; font-weight: 650; }
    code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.92em;
      background: #f3f5f7; padding: 1px 4px; border-radius: 3px; }
    hr { border: 0; border-top: 1px solid #e4e8eb; margin: 16pt 0; }
    strong { font-weight: 650; }
    """
    return (
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title><style>{style}</style></head>"
        f"<body>{''.join(body)}</body></html>"
    )


def render_pdf(markdown_path: Path, pdf_path: Path) -> None:
    """把 Markdown 文件打印为 PDF。

    Args:
        markdown_path: 源 Markdown。
        pdf_path: 输出 PDF 路径。

    Returns:
        None
    """
    text = markdown_path.read_text(encoding="utf-8")
    title = markdown_path.stem
    document = markdown_to_html(text, title)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_content(document, wait_until="load")
        page.pdf(
            path=str(pdf_path),
            format="A4",
            print_background=True,
            margin={
                "top": "16mm",
                "right": "14mm",
                "bottom": "16mm",
                "left": "14mm",
            },
        )
        browser.close()


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="Markdown 转 PDF")
    parser.add_argument("markdown", type=Path, help="输入 .md 路径")
    parser.add_argument("pdf", type=Path, nargs="?", help="输出 .pdf 路径")
    args = parser.parse_args()
    markdown_path = args.markdown.expanduser().resolve()
    pdf_path = (
        args.pdf.expanduser().resolve()
        if args.pdf
        else markdown_path.with_suffix(".pdf")
    )
    if not markdown_path.is_file():
        raise SystemExit(f"找不到文件：{markdown_path}")
    render_pdf(markdown_path, pdf_path)
    print(pdf_path)


if __name__ == "__main__":
    main()
