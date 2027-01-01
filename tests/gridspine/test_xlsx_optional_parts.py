# SPDX-License-Identifier: MIT
"""Small, ordinary optional worksheet parts stay bounded by the shared guard."""

from io import BytesIO

import openpyxl
import pytest

from gridspine.ingest import excel_layout, xlsx_safe


def _workbook(*, merged=1):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["label", "value"])
    for number in range(merged):
        col = number * 2 + 3
        sheet.merge_cells(start_row=1, start_column=col, end_row=1, end_column=col + 1)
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


def test_small_rich_text_metadata_attributes_pass_and_lowered_limit_refuses(monkeypatch):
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
