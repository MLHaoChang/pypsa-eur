# SPDX-License-Identifier: MIT
"""Every XLSX upload reader applies the same bound before a native open."""

import builtins
import struct
from zipfile import ZipFile
from functools import partial
from io import BytesIO

import openpyxl
import pandas as pd
import pytest
from fastapi import HTTPException

from gridspine.ingest import excel_layout as layout
from services import equipment_table, user_timeseries
from services.library import series_io
from services.profile_gen import load_upload


@pytest.mark.parametrize(
    ("reader", "error"),
    [
        ("equipment", HTTPException),
        ("library", series_io.SeriesInputError),
        ("measured", load_upload.UploadFormatError),
        ("user", HTTPException),
    ],
)
def test_reader_refuses_ordinary_workbook_above_a_small_shared_row_limit(
    monkeypatch, reader, error
):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["timestamp", "value"])
    sheet.append(["2025-01-01 00:00", 11])
    output = BytesIO()
    book.save(output)
    data = output.getvalue()
    monkeypatch.setitem(layout.LIMITS, "rows", 1)

    def native_open(*args, **kwargs):
        pytest.fail("The worksheet reader opened the workbook before checking its size")

    monkeypatch.setattr(openpyxl, "load_workbook", native_open)
    monkeypatch.setattr(pd, "read_excel", native_open)
    with pytest.raises(error) as caught:
        if reader == "equipment":
            equipment_table._read_xlsx(data, None)
        elif reader == "library":
            series_io.parse_upload(data, "Example.xlsx")
        elif reader == "measured":
            load_upload.read_load_upload(data, "Example.xlsx", unit="MW")
        else:
            user_timeseries._parse_upload(data, "Example.xlsx")
    if isinstance(caught.value, HTTPException):
        assert caught.value.status_code == (422 if reader == "equipment" else 400)
    if reader == "library":
        assert str(caught.value) == str(layout.ImportLimitError("rows", 3))


@pytest.mark.parametrize(
    ("read", "error", "message"),
    [
        (
            series_io.parse_upload,
            series_io.SeriesInputError,
            "unreadable xlsx: BadZipFile",
        ),
        (
            partial(load_upload.read_load_upload, unit="MW"),
            load_upload.UploadFormatError,
            "could not read 'Example.xlsx': Excel file format cannot be determined, "
            "you must specify an engine manually.",
        ),
        (
            user_timeseries._parse_upload,
            HTTPException,
            "Could not parse file: Excel file format cannot be determined, "
            "you must specify an engine manually.",
        ),
    ],
    ids=["library", "measured", "user"],
)
@pytest.mark.parametrize(
    "header", [b"timestamp", b"PK meter reading"], ids=["plain", "pk-text"]
)
def test_non_zip_file_keeps_the_existing_reader_diagnostic(
    monkeypatch, read, error, message, header
):
    def native_open(*args, **kwargs):
        pytest.fail("A non-workbook reached the native Excel opener")

    monkeypatch.setattr(openpyxl, "load_workbook", native_open)
    with pytest.raises(error) as caught:
        read(header + b",value\n2025-01-01,11\n", "Example.xlsx")
    if isinstance(caught.value, HTTPException):
        assert caught.value.status_code == 400
        assert caught.value.detail == message
    else:
        assert str(caught.value) == message


def test_equipment_reports_unavailable_shared_reader_before_native_open(monkeypatch):
    workbook = openpyxl.Workbook()
    workbook.active.append(["Column"])
    data = BytesIO()
    workbook.save(data)
    import_module = builtins.__import__

    def missing_guard(name, *args, **kwargs):
        if name == "gridspine.ingest":
            raise ImportError("shared reader unavailable")
        return import_module(name, *args, **kwargs)

    def native_open(*args, **kwargs):
        pytest.fail("The equipment reader opened a file without the shared guard")

    monkeypatch.setattr(builtins, "__import__", missing_guard)
    monkeypatch.setattr(openpyxl, "load_workbook", native_open)
    with pytest.raises(HTTPException) as caught:
        equipment_table._read_xlsx(data.getvalue(), None)
    assert caught.value.status_code == 503
    assert (
        caught.value.detail["message"] == "Excel import is unavailable in this build."
    )


@pytest.mark.parametrize(
    ("read", "error", "status"),
    [
        (lambda data, _: equipment_table._read_xlsx(data, None), HTTPException, 422),
        (series_io.parse_upload, series_io.SeriesInputError, None),
        (
            partial(load_upload.read_load_upload, unit="MW"),
            load_upload.UploadFormatError,
            None,
        ),
        (user_timeseries._parse_upload, HTTPException, 400),
    ],
    ids=["equipment", "library", "measured", "user"],
)
def test_corrupt_deflate_is_rejected_before_native_open(
    monkeypatch, read, error, status
):
    workbook = openpyxl.Workbook()
    output = BytesIO()
    workbook.save(output)
    data = bytearray(output.getvalue())
    with ZipFile(output) as archive:
        start = archive.infolist()[0].header_offset
    name_length, extra_length = struct.unpack_from("<HH", data, start + 26)
    # A DEFLATE block type of binary 11 is reserved.
    data[start + 30 + name_length + extra_length] |= 0b110

    def native_open(*args, **kwargs):
        pytest.fail("A workbook with invalid DEFLATE reached the native opener")

    monkeypatch.setattr(openpyxl, "load_workbook", native_open)
    monkeypatch.setattr(pd, "read_excel", native_open)
    with pytest.raises(error) as caught:
        read(bytes(data), "Example.xlsx")
    if status is not None:
        assert caught.value.status_code == status
