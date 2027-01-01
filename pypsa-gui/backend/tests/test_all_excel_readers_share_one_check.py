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


def test_excel_readers_are_checked_or_have_an_explicit_reason():
    import ast
    from collections import Counter
    from pathlib import Path
    import re

    root = Path(__file__).resolve().parents[3]
    native_reads = {"load_workbook", "read_excel", "ExcelFile"}
    checked = {
        ("gridspine/ingest/excel_import.py", "_Sheets.__init__"): (
            "check_xlsx",
            "load_workbook",
        ),
        ("gridspine/ingest/xlsx_safe.py", "open_workbook"): (
            "check_zip",
            "load_workbook",
        ),
        ("gridspine/producers/external.py", "_read_frame"): (
            "check_excel",
            "read_excel",
        ),
        ("harness/pending_readback.py", "_file_points"): (
            "check_excel_header",
            "read_excel",
        ),
        ("harness/series_readback.py", "_expected_frame"): (
            "check_excel",
            "read_excel",
        ),
        ("services/assistant_tools.py", "inspect_import"): (
            "check_excel",
            "ExcelFile",
            "read_excel",
        ),
        ("services/assurance_artifacts.py", "parse_table"): (
            "check_excel",
            "load_workbook",
        ),
        ("services/chat_tools.py", "demand_series"): (
            "check_excel",
            "read_excel",
            "read_excel",
        ),
        ("services/chat_tools.py", "read_excel_sheet"): ("check_excel", "ExcelFile"),
        ("services/equipment_table.py", "_read_xlsx"): (
            "check_xlsx",
            "load_workbook",
            "load_workbook",
        ),
        ("services/library/series_io.py", "_rows"): ("check_xlsx", "load_workbook"),
        ("services/new_unit_fill.py", "empty_cells_xlsx"): (
            "check_excel",
            "load_workbook",
        ),
        ("services/profile_gen/load_upload.py", "_read_table"): (
            "check_xlsx",
            "ExcelFile",
        ),
        ("services/study_chain/data_request.py", "_read_answers"): (
            "check_excel",
            "load_workbook",
        ),
        ("services/user_timeseries.py", "_parse_upload"): ("check_xlsx", "read_excel"),
    }
    other = {
        ("routers/io.py", "_map_xlsx_strings"): (
            "load_workbook",
            "Only rewrites the workbook just produced by the application's Excel export.",
        ),
        ("harness/derived_export_readback.py", "_xlsx_parse"): (
            "load_workbook",
            "Reads the application's own derived export for readback.",
        ),
        ("harness/outcomes.py", "_read_file"): (
            "read_excel",
            "Delegates to GridSpine's workbook importer.",
        ),
        ("harness/report_jobs_readback.py", "_format_ok"): (
            "load_workbook",
            "Checks the format of the application's study report export.",
        ),
        ("routers/results.py", "_study_workbook_views"): (
            "load_workbook",
            "Reads the generated study workbook's About sheet.",
        ),
        ("services/excel_workbook.py", "prepare"): (
            "read_excel",
            "Delegates to GridSpine's workbook importer.",
        ),
        ("services/results_workbook/finance.py", "write_case_sheets"): (
            "load_workbook",
            "Reads the application's own generated workbook.",
        ),
        ("services/study/engine_adapter.py", "case_workbook"): (
            "load_workbook",
            "Reads the application's own generated workbook.",
        ),
        ("services/workbook_scan.py", "_xlsx"): (
            "load_workbook",
            "Runs its own bounded workbook preview and is outside this assignment.",
        ),
    }
    seen = {}

    def name(node):
        if isinstance(node, ast.Attribute):
            return node.attr
        if isinstance(node, ast.Name):
            return node.id
        return None

    def scan(body, path, prefix=""):
        for definition in body:
            if isinstance(definition, ast.ClassDef):
                scan(definition.body, path, f"{prefix}{definition.name}.")
                continue
            if not isinstance(definition, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            scope = prefix + definition.name
            calls = [
                node for node in ast.walk(definition) if isinstance(node, ast.Call)
            ]
            aliases = {}
            for node in ast.walk(definition):
                if not isinstance(node, ast.Assign) or not isinstance(
                    node.value, ast.Tuple
                ):
                    continue
                for target in node.targets:
                    if isinstance(target, ast.Tuple):
                        for key, value in zip(
                            target.elts, node.value.elts, strict=False
                        ):
                            if (
                                isinstance(value, ast.Attribute)
                                and value.attr in native_reads
                            ):
                                aliases[name(key)] = value.attr
            opens = [
                (aliases.get(name(node.func), name(node.func)), node.lineno)
                for node in calls
            ]
            opens = [
                (operation, ln) for operation, ln in opens if operation in native_reads
            ]
            if not opens:
                continue
            key = (path, scope)
            seen[key] = Counter(operation for operation, _ in opens)
            if key in checked:
                guard = checked[key][0]
                assert any(
                    name(node.func) == guard
                    and node.lineno < min(ln for _, ln in opens)
                    for node in calls
                ), key

    relevant = re.compile(r"\b(?:load_workbook|read_excel|ExcelFile)\b")
    for directory, prefix in (
        (root / "gridspine", "gridspine/"),
        (root / "pypsa-gui/backend", ""),
    ):
        for source in directory.rglob("*.py"):
            relative = source.relative_to(directory)
            if "tests" in relative.parts:
                continue
            text = source.read_text(encoding="utf-8")
            if relevant.search(text):
                scan(
                    ast.parse(text, filename=str(relative)).body,
                    prefix + relative.as_posix(),
                )
    expected = {key: Counter(operations) for key, (_, *operations) in checked.items()}
    expected.update(
        {key: Counter([operation]) for key, (operation, _) in other.items()}
    )
    assert seen == expected


@pytest.fixture
def reader_input(tmp_path):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["timestamp", "value"])
    sheet.append(["2025-01-01", 1])
    path = tmp_path / "ordinary.xlsx"
    book.save(path)
    return path, path.read_bytes()


def _block_native_readers(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("a native reader opened a workbook over the test limit")

    monkeypatch.setattr(pd, "ExcelFile", fail)
    monkeypatch.setattr(pd, "read_excel", fail)
    monkeypatch.setattr(openpyxl, "load_workbook", fail)


def test_storage_unit_reader_checks_before_opening(monkeypatch, tmp_path):
    from services import new_unit_fill

    path = tmp_path / "storage-units.xlsx"
    book = openpyxl.Workbook()
    book.active.title = "storage_units"
    book.active.append(["name", "max_hours", "p_nom"])
    book.active.append(["Battery", None, 0])
    book.save(path)

    assert new_unit_fill.empty_cells_xlsx(path).by_unit == {"Battery": ["max_hours"]}

    monkeypatch.setitem(excel_layout.LIMITS, "columns", 2)
    _block_native_readers(monkeypatch)
    with pytest.raises(excel_layout.ImportLimitError, match="columns"):
        new_unit_fill.empty_cells_xlsx(path)


def test_readback_and_import_readers_check_before_opening(reader_input, monkeypatch):
    import base64

    from harness import pending_readback, series_readback
    from routers import io
    from services import assurance_artifacts, chat_tools, upload_service
    from services.study_chain import data_request

    path, data = reader_input
    project = SimpleNamespace(name="Example", directory=path.parent)
    monkeypatch.setattr(chat_tools, "_authorized_project", lambda _id: project)
    monkeypatch.setattr(
        upload_service,
        "get_upload_meta",
        lambda *a, **k: SimpleNamespace(filename=path.name),
    )
    monkeypatch.setattr(upload_service, "get_upload_path", lambda *a, **k: path)
    args = {"project_id": "example", "file_id": "example"}
    upload = {"filename": path.name, "csv_content_b64": base64.b64encode(data)}

    def pending():
        return pending_readback._file_points(args, ["value"])

    def series():
        return series_readback._expected_frame("upload_load_profile", upload)

    assert pending() == {"value"}
    assert series()["value"].tolist() == [1]
    io._map_xlsx_strings(path, lambda value: value)
    assert data_request._read_answers(data, []) == ([], [])
    assert assurance_artifacts.parse_table("xlsx", data)["sheets"][0]["rows"][0] == [
        "timestamp",
        "value",
    ]

    monkeypatch.setitem(excel_layout.LIMITS, "columns", 1)
    _block_native_readers(monkeypatch)
    assert pending() is None
    for read in (
        series,
        lambda: data_request._read_answers(data, []),
        lambda: assurance_artifacts.parse_table("xlsx", data),
    ):
        with pytest.raises(excel_layout.ImportLimitError, match="columns"):
            read()


def test_assistant_upload_readers_keep_ordinary_values_and_preopen_refusal(
    reader_input, monkeypatch
):
    from services import chat_tools, upload_service

    path, _ = reader_input
    meta = SimpleNamespace(
        filename=path.name,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    monkeypatch.setattr(chat_tools, "_require_active_project", lambda: "Example")
    monkeypatch.setattr(upload_service, "get_upload_meta", lambda *a, **k: meta)
    monkeypatch.setattr(upload_service, "get_upload_path", lambda *a, **k: path)
    monkeypatch.setattr(
        assistant_tools, "_file", lambda _id: (None, None, None, meta, path)
    )
    monkeypatch.setattr(assistant_tools, "get_file_delivery", lambda _id: {})
    network = SimpleNamespace(
        loads=pd.DataFrame(index=["Example load"]),
        snapshots=pd.DatetimeIndex(["2025-01-01"]),
    )
    args = {
        "file_id": "example",
        "time_col": "timestamp",
        "value_col": "value",
        "load_name": "Example load",
    }
    ctx = SimpleNamespace(network=network)
    assert chat_tools.read_excel_sheet("example")["columns"] == ["timestamp", "value"]
    assert chat_tools.demand_series(ctx, args)["series"].tolist() == [1]
    assert assistant_tools.inspect_import("example")["tables"][0]["sample_rows"] == 1

    monkeypatch.setitem(excel_layout.LIMITS, "columns", 1)
    _block_native_readers(monkeypatch)
    for read in (
        lambda: chat_tools.read_excel_sheet("example"),
        lambda: chat_tools.demand_series(ctx, args),
    ):
        with pytest.raises(HTTPException) as raised:
            read()
        assert raised.value.status_code == 400
        assert raised.value.detail["error_kind"] == "excel_parse_failed"
    with pytest.raises(excel_layout.ImportLimitError, match="columns"):
        assistant_tools.inspect_import("example")


def test_application_excel_roundtrip_for_year_of_hourly_series(tmp_path):
    import numpy as np
    import pypsa

    from gridspine.ingest.excel_import import read_excel
    from routers.io import _write_excel

    n = pypsa.Network()
    hours = pd.date_range("2025-01-01", periods=8760, freq="h")
    n.set_snapshots(hours)
    n.add("Bus", "main")
    names = [f"load {i}" for i in range(130)]
    demand = pd.DataFrame(
        np.arange(len(hours))[:, None] / 1000 + np.arange(len(names)),
        index=hours,
        columns=names,
    )
    n.add("Load", names, bus="main", p_set=demand)

    path = tmp_path / "hourly.xlsx"
    _write_excel(n, path)
    imported = read_excel(path).network
    pd.testing.assert_frame_equal(
        imported.loads_t.p_set.reindex(columns=names),
        n.loads_t.p_set,
        check_freq=False,
    )


def test_native_copy_preserves_excel_cell_types(tmp_path):
    from gridspine.ingest.excel_import import ImportReport, _native_copy, _Sheets

    original = tmp_path / "types.xlsx"
    workbook = openpyxl.Workbook()
    workbook.active.title = "network"
    worksheet = workbook.create_sheet("loads")
    worksheet.append(["name", "literal", "error", "escaped"])
    worksheet.append(["demand", "#N/A", "#N/A", "'=label"])
    worksheet["B2"].data_type = "s"
    workbook.save(original)

    destination = tmp_path / "copy.xlsx"
    report = ImportReport(source_format="excel", source_files=[original.name])
    _native_copy(_Sheets(original), destination, report)
    loaded = openpyxl.load_workbook(destination, read_only=True, data_only=False)
    try:
        row = next(loaded["loads"].iter_rows(min_row=2))
        assert [(cell.value, cell.data_type) for cell in row] == [
            ("demand", "s"),
            ("#N/A", "s"),
            ("#N/A", "e"),
            ("=label", "s"),
        ]
    finally:
        loaded.close()


def test_optional_excel_check_refuses_without_gridspine_before_native_read(
    reader_input, monkeypatch
):
    import base64
    import builtins

    from harness import pending_readback, series_readback
    from services import assurance_artifacts, chat_tools, new_unit_fill, upload_service
    from services.study_chain import data_request

    path, data = reader_input
    meta = SimpleNamespace(
        filename=path.name,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    project = SimpleNamespace(name="Example", directory=path.parent)
    monkeypatch.setattr(chat_tools, "_authorized_project", lambda _id: project)
    monkeypatch.setattr(chat_tools, "_require_active_project", lambda: project.name)
    monkeypatch.setattr(upload_service, "get_upload_meta", lambda *a, **k: meta)
    monkeypatch.setattr(upload_service, "get_upload_path", lambda *a, **k: path)
    monkeypatch.setattr(
        assistant_tools, "_file", lambda _id: (None, None, None, meta, path)
    )
    monkeypatch.setattr(assistant_tools, "get_file_delivery", lambda _id: {})
    real_import = builtins.__import__

    def optional_import(name, *args, **kwargs):
        if name.startswith("gridspine"):
            raise ModuleNotFoundError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", optional_import)
    _block_native_readers(monkeypatch)
    args = {"project_id": "example", "file_id": "example"}
    upload = {"filename": path.name, "csv_content_b64": base64.b64encode(data)}
    demand = {
        "file_id": "example",
        "time_col": "timestamp",
        "value_col": "value",
        "load_name": "Load",
    }
    ctx = SimpleNamespace(network=SimpleNamespace(loads=pd.DataFrame(index=["Load"])))
    for read in (
        lambda: series_readback._expected_frame("upload_load_profile", upload),
        lambda: pending_readback._file_points(args, ["value"]),
        lambda: assistant_tools.inspect_import("example"),
        lambda: data_request.read_answers(data, []),
        lambda: assurance_artifacts.parse_table("xlsx", data),
        lambda: assurance_artifacts._verify_table(
            {"render_spec": {"format": "xlsx"}}, data
        ),
        lambda: chat_tools.read_excel_sheet("example"),
        lambda: chat_tools.demand_series(ctx, demand),
        lambda: new_unit_fill.empty_cells_xlsx(path),
    ):
        with pytest.raises(HTTPException) as raised:
            read()
        assert raised.value.status_code == 503
        assert (
            raised.value.detail["message"]
            == "Excel import is unavailable in this build."
        )
