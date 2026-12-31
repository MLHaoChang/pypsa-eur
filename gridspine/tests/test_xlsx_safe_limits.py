# SPDX-License-Identifier: MIT
"""The Excel guard checks ordinary workbooks before any reader opens them."""

from io import BytesIO
from zipfile import ZipFile

import openpyxl
import pytest

from gridspine.ingest import excel_layout as layout
from gridspine.ingest import xlsx_safe


def _workbook(sheets=1):
    book = openpyxl.Workbook()
    for index in range(sheets):
        sheet = book.active if index == 0 else book.create_sheet()
        sheet.append(["Year", "Value"])
        sheet.append([2030, 12])
        sheet.append([2040, 18])
    data = BytesIO()
    book.save(data)
    return data.getvalue()


@pytest.mark.parametrize("input_kind", ["bytes", "path"])
@pytest.mark.parametrize(
    ("limit", "sheets", "at_limit"),
    [
        ("rows", 1, 3),
        ("columns", 1, 2),
        ("cells", 1, 6),
        ("workbook_cells", 2, 12),
        ("sheets", 2, 2),
        ("zip_members", 1, None),
        ("uncompressed_bytes", 1, None),
    ],
)
def test_ordinary_workbook_at_and_above_each_limit(
    monkeypatch, tmp_path, input_kind, limit, sheets, at_limit
):
    data = _workbook(sheets)
    if at_limit is None:
        with ZipFile(BytesIO(data)) as archive:
            at_limit = (
                len(archive.infolist())
                if limit == "zip_members"
                else sum(member.file_size for member in archive.infolist())
            )
    source = data
    if input_kind == "path":
        source = tmp_path / "Example.xlsx"
        source.write_bytes(data)

    monkeypatch.setitem(layout.LIMITS, limit, at_limit)
    xlsx_safe.check_xlsx(source)
    monkeypatch.setitem(layout.LIMITS, limit, at_limit - 1)
    with pytest.raises(layout.ImportLimitError) as caught:
        xlsx_safe.check_xlsx(source)
    assert caught.value.limit == limit


def test_plain_text_is_refused_as_an_unreadable_workbook():
    with pytest.raises(layout.ImportFormatError, match="not an Excel workbook"):
        xlsx_safe.check_xlsx(b"Example plain text")


def test_formula_coordinates_survive_one_native_open(monkeypatch, tmp_path):
    from gridspine.ingest.excel_import import _Sheets

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Example"
    sheet.append(["Reading", "Example formula"])
    sheet.append([42, "=1+2"])
    path = tmp_path / "Example.xlsx"
    book.save(path)
    original = openpyxl.load_workbook
    opens = []

    def load_once(*args, **kwargs):
        opens.append(kwargs.get("data_only"))
        return original(*args, **kwargs)

    monkeypatch.setattr(openpyxl, "load_workbook", load_once)
    parsed = _Sheets(path)
    assert parsed.cell("Example", 2, 1) == 42
    assert parsed.uncached_formula("Example", 2, 2)
    assert opens == [True]
