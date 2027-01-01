# SPDX-License-Identifier: MIT
"""The external dispatch reader checks an XLSX before pandas opens it."""

from io import BytesIO

import openpyxl
import pandas as pd
import pytest

from gridspine.ingest import excel_layout
from gridspine.producers import external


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
