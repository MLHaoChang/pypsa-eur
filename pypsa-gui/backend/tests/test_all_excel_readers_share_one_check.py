# SPDX-License-Identifier: MIT
"""The external dispatch reader checks an XLSX before pandas opens it."""

from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace

import openpyxl
import pandas as pd
import pytest
from fastapi import HTTPException

from gridspine.ingest import excel_layout, xlsx_safe
from gridspine.producers import external
from services import assistant_tools


def test_external_reader_refuses_over_limit_workbook_before_pandas(
    monkeypatch, tmp_path
):
    book = openpyxl.Workbook()
    book.active.append(["timestamp", "value"])
    book.active.append(["2025-01-01", 1])
    out = BytesIO()
    book.save(out)
    path = tmp_path / "dispatch.xlsx"
    path.write_bytes(out.getvalue())
    monkeypatch.setitem(excel_layout.LIMITS, "rows", 1)

    def native_open(*args, **kwargs):
        pytest.fail("pandas opened the workbook before the shared check")

    monkeypatch.setattr(pd, "read_excel", native_open)
    with pytest.raises(external.ContractError, match="could not be read"):
        external._read_frame(path)


def test_import_inspection_keeps_its_size_diagnostic_before_opening(
    monkeypatch, tmp_path
):
    path = tmp_path / "inspection.xlsx"
    book = openpyxl.Workbook()
    book.active.append(["label", "value"])
    book.save(path)

    meta = SimpleNamespace(filename=path.name)
    monkeypatch.setattr(
        assistant_tools, "_file", lambda _id: (None, None, None, meta, path)
    )
    monkeypatch.setattr(assistant_tools, "get_file_delivery", lambda _id: {})
    info = SimpleNamespace(file_size=51 * 1024 * 1024)
    archive = SimpleNamespace(infolist=lambda: [info])
    monkeypatch.setattr(
        assistant_tools.zipfile, "ZipFile", lambda _path: nullcontext(archive)
    )

    def not_reached(*args, **kwargs):
        pytest.fail("the earlier inspection diagnostic should take precedence")

    monkeypatch.setattr(xlsx_safe, "check_excel", not_reached)
    monkeypatch.setattr(pd, "ExcelFile", not_reached)
    with pytest.raises(HTTPException) as raised:
        assistant_tools.inspect_import("example")
    assert raised.value.status_code == 413
    assert raised.value.detail["error_kind"] == "import_expansion_too_large"
