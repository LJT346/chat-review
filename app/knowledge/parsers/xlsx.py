"""XLSX 工作簿结构化解析器。"""

from __future__ import annotations

from pathlib import Path

from app.knowledge.domain import ParsedDocument, ParsedUnit
from app.knowledge.parsers.spreadsheet import build_structured_row, normalize_headers


def parse_xlsx(path: Path) -> ParsedDocument:
    """逐工作表、逐行解析 XLSX。

    Args:
        path: XLSX 文件路径。

    Returns:
        ParsedDocument: 保留工作表与行号的结构化单元。
    """
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    units: list[ParsedUnit] = []
    warnings: list[str] = []
    try:
        for worksheet in workbook.worksheets:
            if worksheet.sheet_state != "visible":
                warnings.append(f"已跳过隐藏工作表：{worksheet.title}")
                continue
            headers: list[str] | None = None
            for row_no, row in enumerate(worksheet.iter_rows(values_only=True), start=1):
                values = [str(value).strip() if value is not None else "" for value in row]
                if not any(values):
                    continue
                if headers is None:
                    headers = normalize_headers(values)
                    continue
                unit = build_structured_row(
                    headers,
                    values,
                    {"sheet_name": worksheet.title, "row_no": row_no},
                )
                if unit is not None:
                    units.append(unit)
    finally:
        workbook.close()
    return ParsedDocument(units=units, warnings=warnings)
