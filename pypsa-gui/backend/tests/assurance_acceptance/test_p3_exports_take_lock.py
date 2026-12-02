"""Durable exports read the network under its context's lock (assistant
assurance issue 39, PR (a); test matrix A3.5).

Issue 39 rolls back a chat write that changed paths it did not name, under
the context's `mutation_lock`. A durable reader (a file export, the results
workbook, a report's evidence) that read `ctx.network` without that lock
could capture the write before it is rolled back. Each reader below resolves
the context, takes ITS `mutation_lock`, and reads `ctx.network` inside it.

The check is deterministic: the active context's class is swapped for a
subclass whose `network` property records, at every read, whether the
reading thread owns that context's lock. A builder that resolved the network
before taking the lock (`PyPSAService.get_network()` first) records an
unowned read and fails.
"""

from __future__ import annotations

import io
import threading
import zipfile
from types import SimpleNamespace

import pytest

from services.pypsa_service import PyPSAService
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401


@pytest.fixture
def reads(baseline):  # noqa: F811 — the imported fixture
    """Every read of the active context's `network`: (thread, lock owned)."""
    ctx = PyPSAService.get_active_context()
    seen: list[tuple[int, bool]] = []
    original = type(ctx)

    def get(self):
        seen.append((threading.get_ident(), self.mutation_lock._is_owned()))
        return self.__dict__["network"]

    def put(self, value):
        self.__dict__["network"] = value

    ctx.__class__ = type("LockSpyContext", (original,), {"network": property(get, put)})
    try:
        yield seen
    finally:
        ctx.__class__ = original


def _all_owned(seen):
    mine = [owned for thread, owned in seen if thread == threading.get_ident()]
    assert mine, "the reader never read the network"
    assert all(mine), f"{mine.count(False)} read(s) outside the context's lock"


def _user():
    return SimpleNamespace(
        id="00000000-0000-0000-0000-000000000001", email="t@example.com"
    )


# ── File exports (routers/io.py; the chat export tools call these) ───────────


def test_the_netcdf_export_reads_under_the_lock(reads):
    from routers import io as io_routes

    assert io_routes._export_netcdf_bytes()
    _all_owned(reads)


def test_the_csv_export_reads_under_the_lock(reads):
    from routers import io as io_routes

    assert io_routes._export_csv_zip_bytes()
    _all_owned(reads)


def test_the_excel_export_dumps_under_the_lock(reads, monkeypatch):
    """Only the .nc dump holds the lock; the child is stubbed (it reads the file)."""
    from routers import io as io_routes

    dumped = []
    real = PyPSAService.export_network_to_netcdf

    def dump(n, path):
        dumped.append(PyPSAService.get_active_context().mutation_lock._is_owned())
        return real(n, path)

    monkeypatch.setattr(PyPSAService, "export_network_to_netcdf", dump)
    monkeypatch.setattr(io_routes, "EXCEL_EXPORT_SECONDS", 0.01)
    with pytest.raises(Exception):  # noqa: B017 — the stubbed-out child times out
        monkeypatch.setattr(io_routes, "_excel_child", lambda *a: None)
        io_routes._export_excel_bytes()
    assert dumped == [True]
    _all_owned(reads)


def test_the_matpower_export_reads_under_the_lock(reads):
    from routers import io as io_routes

    assert "mpc" in io_routes._export_matpower_text()
    _all_owned(reads)


# ── Results workbook (routers/results.py) ────────────────────────────────────


def test_the_results_workbook_reads_under_the_lock(reads):
    from fastapi import HTTPException

    from routers import results

    try:
        results.get_results_workbook(user=_user())
    except HTTPException:
        pass  # no solve yet: refused, but only after reading under the lock
    _all_owned(reads)


def test_the_workbook_views_read_under_the_lock(reads):
    from routers import results

    try:
        results.get_results_workbook_views(user=_user())
    except Exception:  # noqa: BLE001 — a missing run record is not what this checks
        pass
    _all_owned(reads)


# ── Report evidence ──────────────────────────────────────────────────────────


def test_the_report_sources_read_under_the_lock(reads):
    from services.reports import network_chapters

    network_chapters.read_sources()
    _all_owned(reads)


def test_the_chart_fingerprint_reads_under_the_lock(reads):
    from services.reports import chart_snapshots

    chart_snapshots.active_solve_fingerprint()
    _all_owned(reads)


def test_the_grid_risk_source_reads_under_the_lock(reads, tmp_path):
    from routers import reports

    ctx = PyPSAService.get_active_context()
    project = SimpleNamespace(uuid=ctx.project_uuid, name="P", org_id=None)
    reports._grid_risk_source(project, tmp_path)
    _all_owned(reads)


# ── The context read is the context locked (GK B (78) condition 1) ───────────


def _reader_done(start, bind):
    """Run the matpower export on another thread, bound to `bind`."""
    from routers import io as io_routes

    done = threading.Event()

    def run():
        PyPSAService.bind_request_context(bind)
        start.wait(10)
        io_routes._export_matpower_text()
        done.set()

    threading.Thread(target=run, daemon=True).start()
    return done


def test_a_background_context_is_read_under_its_own_lock(baseline):  # noqa: F811
    """A reader bound to a background context waits for THAT context's
    writer, and not for the foreground's."""
    import copy

    foreground = PyPSAService.get_active_context()
    background = copy.copy(foreground)
    background.network = foreground.network.copy()
    background.mutation_lock = threading.RLock()

    start = threading.Event()
    with foreground.mutation_lock:
        done = _reader_done(start, background)
        start.set()
        assert done.wait(10), "a foreground writer blocked a background reader"

    start = threading.Event()
    with background.mutation_lock:
        done = _reader_done(start, background)
        start.set()
        assert not done.wait(0.5), "the background reader ran during its own writer"
    assert done.wait(10)


# ── No contention: the bytes are today's ─────────────────────────────────────


def test_the_exports_are_unchanged_without_contention(baseline):  # noqa: F811
    """Raw bytes for MATPOWER and NetCDF (as written by today's call on the
    same network); CSV compares each zip member's bytes, since a zip records
    each member's write time."""
    import pathlib
    import tempfile

    from routers import io as io_routes

    n = PyPSAService.get_network()
    assert io_routes._export_matpower_text() == io_routes._matpower_text(n)

    with tempfile.TemporaryDirectory() as d:
        PyPSAService.export_network_to_netcdf(n, pathlib.Path(d) / "a.nc")
        today = (pathlib.Path(d) / "a.nc").read_bytes()
    assert io_routes._export_netcdf_bytes() == today

    with tempfile.TemporaryDirectory() as d:
        n.export_to_csv_folder(d)
        io_routes._map_csv_folder(d, io_routes._escape_formula)
        expected = {
            str(p.relative_to(d)): p.read_bytes()
            for p in pathlib.Path(d).rglob("*")
            if p.is_file()
        }
    with zipfile.ZipFile(io.BytesIO(io_routes._export_csv_zip_bytes())) as zf:
        got = {name: zf.read(name) for name in zf.namelist()}
    assert got == expected
