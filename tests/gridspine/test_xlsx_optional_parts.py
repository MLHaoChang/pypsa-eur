# SPDX-License-Identifier: MIT
"""Small, ordinary optional worksheet parts stay bounded by the shared guard."""

from io import BytesIO
from zipfile import ZipFile

import openpyxl
from openpyxl.chart import BarChart, Reference
import pytest

from gridspine.ingest import excel_layout, xlsx_safe


def _workbook(*, merged=1, drawing=False):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["label", "value"])
    for number in range(merged):
        col = number * 2 + 3
        sheet.merge_cells(start_row=1, start_column=col, end_row=1, end_column=col + 1)
    if drawing:
        sheet.append(["Example", 1])
        chart = BarChart()
        chart.add_data(
            Reference(sheet, min_col=2, min_row=1, max_row=2), titles_from_data=True
        )
        sheet.add_chart(chart, "F3")
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def test_small_merged_cells_pass_and_lowered_limit_refuses(monkeypatch):
    data = _workbook(merged=2)
    monkeypatch.setattr(xlsx_safe, "_MAX_MERGED_RANGES", 2)
    xlsx_safe.check_xlsx(data)
    monkeypatch.setattr(xlsx_safe, "_MAX_MERGED_RANGES", 1)
    with pytest.raises(excel_layout.ImportLimitError, match="merged ranges"):
        xlsx_safe.check_xlsx(data)


def test_small_rich_text_metadata_attributes_pass_and_lowered_limit_refuses(
    monkeypatch,
):
    data = _workbook()
    monkeypatch.setattr(xlsx_safe, "_MAX_XML_ATTRIBUTES", 100_000)
    xlsx_safe.check_xlsx(data)
    monkeypatch.setattr(xlsx_safe, "_MAX_XML_ATTRIBUTES", 1)
    with pytest.raises(excel_layout.ImportLimitError, match="xml attributes"):
        xlsx_safe.check_xlsx(data)


def test_header_check_scans_the_first_sheet_once_and_ignores_unread_rows(monkeypatch):
    book = openpyxl.Workbook()
    first = book.active
    first.title = "First"
    first.append(["label", "value"])
    first.append(["not part of header", 1])
    second = book.create_sheet("Second")
    second.append(["other", "sample"])
    second.append(["not read", "by header preview"])
    out = BytesIO()
    book.save(out)
    calls = 0
    original = xlsx_safe._check_archive

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(xlsx_safe, "_check_archive", counted)
    monkeypatch.setitem(excel_layout.LIMITS, "rows", 1)
    xlsx_safe.check_excel_header(out.getvalue())
    assert calls == 1


def _without_parts(data, *missing):
    out = BytesIO()
    with ZipFile(BytesIO(data)) as book, ZipFile(out, "w") as reduced:
        for part in book.namelist():
            if part not in missing:
                reduced.writestr(part, book.read(part))
    return out.getvalue()


def test_an_ordinary_workbook_reads_without_optional_properties_theme_or_drawing():
    data = _without_parts(
        _workbook(drawing=True),
        "docProps/core.xml",
        "xl/theme/theme1.xml",
        "xl/drawings/drawing1.xml",
    )
    xlsx_safe.check_xlsx(data)
    book = openpyxl.load_workbook(BytesIO(data), read_only=True)
    try:
        assert list(book.active.values)[0][:2] == ("label", "value")
    finally:
        book.close()


@pytest.mark.parametrize("part", ["xl/workbook.xml", "xl/worksheets/sheet1.xml"])
def test_a_named_required_workbook_or_worksheet_part_must_exist(part):
    with pytest.raises(excel_layout.ImportFormatError):
        xlsx_safe.check_xlsx(_without_parts(_workbook(), part))


def test_a_named_shared_string_table_must_exist():
    data = BytesIO()
    with ZipFile(BytesIO(_workbook())) as original, ZipFile(data, "w") as changed:
        for part in original.namelist():
            content = original.read(part)
            if part == "[Content_Types].xml":
                content = content.replace(
                    b"</Types>",
                    b'<Override PartName="/xl/sharedStrings.xml" ContentType="'
                    b'application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
                    b"</Types>",
                )
            changed.writestr(part, content)
    with pytest.raises(excel_layout.ImportFormatError):
        xlsx_safe.check_xlsx(data.getvalue())
