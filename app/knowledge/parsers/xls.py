"""旧版 XLS 二进制工作簿结构化解析器。"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from app.knowledge.domain import ParsedDocument, ParsedUnit
from app.knowledge.parsers.spreadsheet import build_structured_row, normalize_headers


def _format_cell(cell: Any, datemode: int) -> str:
    """将 xlrd 单元格值转换为稳定文本。

    Args:
        cell: ``xlrd.sheet.Cell`` 实例。
        datemode: 工作簿日期模式，0 表示 1900 系统，1 表示 1904 系统。

    Returns:
        str: 适合清洗、切片和向量化的单元格文本。
    """
    import xlrd

    if cell.ctype in {xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK}:
        return ""
    if cell.ctype == xlrd.XL_CELL_DATE:
        value = xlrd.xldate_as_datetime(cell.value, datemode)
        if value.time() == datetime.min.time():
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec="seconds")
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return "是" if bool(cell.value) else "否"
    if cell.ctype == xlrd.XL_CELL_ERROR:
        return xlrd.error_text_from_code.get(cell.value, f"错误代码 {cell.value}")
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        number = float(cell.value)
        return str(int(number)) if number.is_integer() else str(number)
    if isinstance(cell.value, (datetime, date)):
        return cell.value.isoformat()
    return str(cell.value).strip()


def parse_xls(path: Path) -> ParsedDocument:
    """逐工作表、逐行解析 Excel 97-2003 ``.xls`` 文件。

    Args:
        path: XLS 文件路径。

    Returns:
        ParsedDocument: 保留工作表名称与原始行号的结构化内容单元。
    """
    import xlrd

    workbook = xlrd.open_workbook(str(path), on_demand=True)
    units: list[ParsedUnit] = []
    warnings: list[str] = []
    try:
        for sheet_index in range(workbook.nsheets):
            worksheet = workbook.sheet_by_index(sheet_index)
            if getattr(worksheet, "visibility", 0) != 0:
                warnings.append(f"已跳过隐藏工作表：{worksheet.name}")
                continue
            headers: list[str] | None = None
            for row_index in range(worksheet.nrows):
                values = [
                    _format_cell(worksheet.cell(row_index, column_index), workbook.datemode)
                    for column_index in range(worksheet.ncols)
                ]
                if not any(values):
                    continue
                if headers is None:
                    headers = normalize_headers(values)
                    continue
                unit = build_structured_row(
                    headers,
                    values,
                    {"sheet_name": worksheet.name, "row_no": row_index + 1},
                )
                if unit is not None:
                    units.append(unit)
    finally:
        workbook.release_resources()
    return ParsedDocument(units=units, warnings=warnings)
