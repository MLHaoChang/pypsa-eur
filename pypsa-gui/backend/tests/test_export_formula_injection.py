"""
Owner decision EXPORT-INJECT-1: the CSV bundle and the Excel export escape a
string cell that a spreadsheet would run as a formula.

Found by LC-32 (#920, LC-D20): an asset named "=HYPERLINK(1)" went into the
CSV unescaped and into the workbook as a live formula. OWASP's CSV-injection
rule: a string cell starting with = + - @ tab or CR gets a leading single
quote; a number (a negative one too) stays a number. The GUI's own imports
strip that quote again, so an export round-trips.
"""

from __future__ import annotations

import csv
import io
import zipfile
from types import SimpleNamespace

import openpyxl
import pandas as pd
import pypsa
import pytest

from routers.io import _escape_formula, _unescape_formula
from services.project_context import WriteEpoch

BAD = "=HYPERLINK(1)"


def _network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2025-01-01", periods=2, freq="h"))
    n.add("Carrier", "AC")
    n.add("Carrier", "@wind")
    n.add("Bus", BAD, v_nom=110.0)
    n.add("Bus", "B2", v_nom=110.0)
    n.add(
        "Generator",
        "+G1",
        bus=BAD,
        carrier="@wind",
        p_nom=10.0,
        p_min_pu=-0.5,
        marginal_cost=-3.0,
    )
    n.add("Line", "-L1", bus0=BAD, bus1="B2", x=0.1, s_nom=50.0)
    return n


@pytest.mark.parametrize(
    "raw", ["=1+1", "+1+cmd", "-2+3+cmd", "@SUM(A1)", "\t=1", "\r=1", "=", "-"]
)
def test_a_formula_trigger_gets_a_quote(raw):
    assert _escape_formula(raw) == "'" + raw
    assert _unescape_formula(_escape_formula(raw)) == raw


@pytest.mark.parametrize(
    "raw", ["Bus 0", "a=b", "'quoted", "", "-1.5", "+3", "-inf", "1e-3", "-1e5"]
)
def test_plain_text_and_numbers_are_left_alone(raw):
    assert _escape_formula(raw) == raw
    assert _unescape_formula(raw) == raw


def test_non_strings_are_left_alone():
    for v in (-1, -0.5, None, True):
        assert _escape_formula(v) is v


def _cells(rows):
    return [c for row in rows for c in row]


def test_csv_bundle_escapes_names_and_keeps_numbers(client, install_network):
    install_network(_network())
    r = client.get("/api/io/export/csv")
    assert r.status_code == 200, r.text
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    for member in zf.namelist():
        rows = list(csv.reader(io.StringIO(zf.read(member).decode())))
        for cell in _cells(rows):
            assert _escape_formula(cell) == cell, (member, cell)
    buses = list(csv.reader(io.StringIO(zf.read("buses.csv").decode())))
    assert "'" + BAD in _cells(buses)
    gens = list(csv.DictReader(io.StringIO(zf.read("generators.csv").decode())))
    assert gens[0]["name"] == "'+G1"
    assert gens[0]["bus"] == "'" + BAD
    assert gens[0]["carrier"] == "'@wind"
    assert float(gens[0]["p_min_pu"]) == -0.5
    assert float(gens[0]["marginal_cost"]) == -3.0


def test_excel_export_writes_no_formula(client, install_network):
    install_network(_network())
    r = client.get("/api/io/export/excel")
    assert r.status_code == 200, r.text
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    values = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", (ws.title, cell.coordinate, cell.value)
                values.append(cell.value)
                if isinstance(cell.value, str):
                    assert _escape_formula(cell.value) == cell.value, cell.value
    assert "'" + BAD in values
    assert "'+G1" in values and "'-L1" in values and "'@wind" in values
    gens = wb["generators"]
    header = [c.value for c in gens[1]]
    row = [c.value for c in gens[2]]
    assert row[header.index("p_min_pu")] == -0.5
    assert row[header.index("marginal_cost")] == -3.0


@pytest.mark.parametrize(
    "fmt,mime",
    [
        ("csv", "application/zip"),
        ("excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ],
)
def test_an_export_imports_back_unchanged(
    client, install_network, session_ctx, fmt, mime
):
    install_network(_network())
    data = client.get(f"/api/io/export/{fmt}").content
    r = client.post(f"/api/io/import/{fmt}", files={"file": (f"x.{fmt}", data, mime)})
    assert r.status_code == 200, r.text
    n = session_ctx(client).network
    assert BAD in n.buses.index
    assert list(n.generators.index) == ["+G1"]
    assert n.generators.at["+G1", "bus"] == BAD
    assert n.generators.at["+G1", "carrier"] == "@wind"
    assert n.generators.at["+G1", "p_min_pu"] == -0.5
    assert list(n.lines.index) == ["-L1"]
    assert n.lines.at["-L1", "bus0"] == BAD
    assert "@wind" in n.carriers.index


def _with_cached_formula(
    xlsx: bytes, sheet: str, column: str, formula: str, cached: str
) -> bytes:
    """Put `formula` in the first data row of `column`, with the cached value
    Excel would have stored beside it (openpyxl writes none)."""
    wb = openpyxl.load_workbook(io.BytesIO(xlsx))
    ws = wb[sheet]
    header = [c.value for c in ws[1]]
    ws.cell(row=2, column=header.index(column) + 1).value = "=" + formula
    buf = io.BytesIO()
    wb.save(buf)
    src = zipfile.ZipFile(buf)
    out = io.BytesIO()
    patched = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item)
            old = f"<f>{formula}</f><v></v>".encode()
            patched += data.count(old)
            dst.writestr(
                item, data.replace(old, f"<f>{formula}</f><v>{cached}</v>".encode())
            )
    assert patched == 1
    return out.getvalue()


def test_an_excel_formula_imports_as_its_cached_value(
    client, install_network, session_ctx
):
    """GK B on #925: a workbook saved by Excel keeps a formula and its cached
    value; the import reads the value, as PyPSA's own reader does."""
    install_network(_network())
    data = _with_cached_formula(
        client.get("/api/io/export/excel").content, "generators", "p_nom", "10*2", "20"
    )
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    r = client.post("/api/io/import/excel", files={"file": ("x.xlsx", data, mime)})
    assert r.status_code == 200, r.text
    n = session_ctx(client).network
    assert n.generators.at["+G1", "p_nom"] == 20
    assert BAD in n.buses.index


def test_a_legacy_sheet_workbook_strips_only_the_escape_quote(client, session_ctx):
    """GK B on #925: a workbook without a `network` sheet goes through the
    legacy per-sheet reader, which strips the quote the same way."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    buses = wb.create_sheet("buses")
    buses.append(["name", "v_nom"])
    buses.append(["B1", 110.0])
    gens = wb.create_sheet("generators")
    gens.append(["name", "bus", "p_nom"])
    gens.append(["'" + BAD, "B1", 5.0])
    gens.append(["'-5", "B1", 6.0])
    buf = io.BytesIO()
    wb.save(buf)
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    r = client.post(
        "/api/io/import/excel", files={"file": ("x.xlsx", buf.getvalue(), mime)}
    )
    assert r.status_code == 200, r.text
    n = session_ctx(client).network
    assert sorted(n.generators.index) == sorted([BAD, "'-5"])
    assert n.generators.at[BAD, "p_nom"] == 5.0


@pytest.mark.parametrize(
    "raw",
    [
        "=1+1",
        "+1+cmd",
        "-2+3+cmd",
        "@SUM(A1)",
        "\t=1",
        "\r=1",
        "=",
        "-",
        "-5",
        "+3.2",
        "plain",
        "",
        7,
        -3.5,
        None,
    ],
)
def test_chat_csv_cell_escapes_like_the_io_export(raw):
    from services.chat_tools import _inert_csv_cell

    assert _inert_csv_cell(raw) == _escape_formula(raw)


def _client(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import routers.io as rio

    app = FastAPI()
    app.include_router(rio.router)
    return rio, TestClient(app)


def _use_network(monkeypatch, rio, n):
    monkeypatch.setattr(rio.PyPSAService, "get_network", staticmethod(lambda: n))
    # AA 39: the exports read the network through the context's write epoch.
    ctx = SimpleNamespace(network=n, write_epoch=WriteEpoch())
    monkeypatch.setattr(
        rio.PyPSAService, "get_active_context", staticmethod(lambda: ctx)
    )
    monkeypatch.setattr(rio.change_log_service, "log", lambda *a, **k: None)


def test_excel_export_real_child_round_trips_escaping_and_leaves_no_temp(
    monkeypatch, tmp_path
):
    """Issue 09: the real spawn child writes the workbook; EXPORT-INJECT-1 still holds."""
    import tempfile

    rio, client = _client(monkeypatch)
    _use_network(monkeypatch, rio, _network())
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    r = client.get("/export/excel")
    assert r.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    cells = {
        str(c.value)
        for ws in wb
        for row in ws.iter_rows()
        for c in row
        if c.value is not None
    }
    assert "'" + BAD in cells and BAD not in cells
    assert list(tmp_path.iterdir()) == []


def test_excel_child_failure_paths(monkeypatch, tmp_path, caplog):
    """A child that raises, a child that exits silently, and a timeout kill."""
    import multiprocessing
    import tempfile

    rio, client = _client(monkeypatch)
    _use_network(monkeypatch, rio, _network())
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    from tests import _excel_child_stubs as stubs

    for target, kind in (
        (stubs.raises, "excel_export_failed"),
        (stubs.exits, "excel_export_failed"),
    ):
        monkeypatch.setattr(rio, "_excel_child", target)
        r = client.get("/export/excel")
        assert r.status_code == 500
        d = r.json()["detail"]
        assert (
            d["error_kind"] == kind
            and "Traceback" not in d["message"]
            and "boom" not in d["message"]
        )
    assert "boom" in caplog.text
    monkeypatch.setattr(rio, "_excel_child", stubs.hangs)
    monkeypatch.setattr(rio, "EXCEL_EXPORT_SECONDS", 1.0)
    r = client.get("/export/excel")
    d = r.json()["detail"]
    assert (
        r.status_code == 500
        and d["error_kind"] == "excel_export_timeout"
        and "1 s" in d["message"]
    )
    assert [
        c for c in multiprocessing.active_children() if c.name == "excel-export"
    ] == []
    assert list(tmp_path.iterdir()) == []


def test_slow_excel_export_does_not_block_csv(monkeypatch):
    """Issue 09: a slow Excel write runs off the event loop; a concurrent CSV returns at once."""
    import threading
    import time

    rio, client = _client(monkeypatch)
    gate, started = threading.Event(), threading.Event()

    def slow_excel() -> bytes:
        started.set()
        gate.wait(10)
        return b"xlsx"

    monkeypatch.setattr(rio, "_export_excel_bytes", slow_excel)
    monkeypatch.setattr(rio, "_export_csv_zip_bytes", lambda: b"zip")
    out: dict = {}
    t = threading.Thread(target=lambda: out.update(r=client.get("/export/excel")))
    t.start()
    assert started.wait(5)
    t0 = time.monotonic()
    assert client.get("/export/csv").status_code == 200 and time.monotonic() - t0 < 2
    gate.set()
    t.join(10)
    assert out["r"].status_code == 200


def test_excel_child_reports_its_own_exception(monkeypatch, tmp_path):
    """`_excel_child` sends the failure text to the parent instead of dying silently."""
    import multiprocessing

    import routers.io as rio

    def boom(n, tmp):
        raise ValueError("boom")

    monkeypatch.setattr(rio, "_write_excel", boom)
    n = _network()
    nc = tmp_path / "n.nc"
    n.export_to_netcdf(str(nc))
    recv, send = multiprocessing.Pipe(duplex=False)
    rio._excel_child(str(nc), str(tmp_path / "o.xlsx"), send)
    assert recv.recv() == "ValueError: boom"
