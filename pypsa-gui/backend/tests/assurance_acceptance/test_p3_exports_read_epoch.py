"""Durable readers read the network through its context's write epoch
(assistant assurance issue 39, PR (a); test matrix A3.5).

Issue 39 (b) rolls back a chat write that changed paths it did not name. A
durable reader (a file export, the results workbook, a report's evidence, a
run's report evidence) must never capture such a write. Every one reads
through `services.network_read.ctx_read`, a seqlock on the context's
`write_epoch`: wait for an even epoch, resolve `ctx.network` inside the
window, read, and discard the read if the epoch moved.

The reader checks are deterministic: the active context's class is swapped
for a subclass whose `network` property simulates a gated write (`begin` +
`end`) at a read. One overlap must be read again and succeed; an overlap on
every read must be refused 409 `network_busy`. A reader that resolved the
network before the window, or skipped the re-check, is never refused.

Nothing bumps the epoch in production until issue 39 (b); these tests bump it
by hand.
"""

from __future__ import annotations

import copy
import io
import json
import threading
import time
import zipfile
from types import SimpleNamespace

import pytest

from services import network_read
from services.network_read import NetworkBusy, ctx_read
from services.project_context import WriteEpoch
from services.pypsa_service import PyPSAService
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401
from services import network_read


class _Overlaps:
    """How many reads of `network` a simulated gated write overlaps, and how
    many reads fell outside a `ctx_read` window."""

    def __init__(self):
        self.left = 0  # -1: every read
        self.reads = 0
        self.outside = 0


class _WindowEpoch(WriteEpoch):
    """Tracks this thread's open read windows. Each attempt of `ctx_read`
    opens one when `wait_even` returns and closes it at its one re-check
    (`value`), so a `network` read at depth 0 is outside every window."""

    def __init__(self, value):
        super().__init__()
        self._value = value
        self.depth = threading.local()

    def _depth(self):
        return getattr(self.depth, "n", 0)

    def wait_even(self, timeout):
        e0 = super().wait_even(timeout)
        if e0 is not None:
            self.depth.n = self._depth() + 1
        return e0

    @property
    def value(self):
        self.depth.n = max(self._depth() - 1, 0)
        return self._value


@pytest.fixture
def overlaps(baseline):  # noqa: F811 — the imported fixture
    ctx = PyPSAService.get_active_context()
    state = _Overlaps()
    original = type(ctx)

    def get(self):
        state.reads += 1
        if not self.write_epoch._depth():
            state.outside += 1
        if state.left:
            self.write_epoch.begin()
            self.write_epoch.end()
            state.left -= 1 if state.left > 0 else 0
        return self.__dict__["network"]

    def put(self, value):
        self.__dict__["network"] = value

    epoch = ctx.write_epoch
    ctx.write_epoch = _WindowEpoch(epoch.value)
    ctx.__class__ = type(
        "EpochSpyContext", (original,), {"network": property(get, put)}
    )
    try:
        yield state
    finally:
        ctx.__class__ = original
        ctx.write_epoch = epoch


def _user():
    return SimpleNamespace(
        id="00000000-0000-0000-0000-000000000001", email="t@example.com"
    )


# ── The durable readers ──────────────────────────────────────────────────────


def _netcdf(tmp_path, monkeypatch):
    from routers import io as io_routes

    return io_routes._export_netcdf_bytes()


def _csv(tmp_path, monkeypatch):
    from routers import io as io_routes

    return io_routes._export_csv_zip_bytes()


def _excel(tmp_path, monkeypatch):
    """The child is stubbed out (it reads the dumped file, not the network)."""
    from routers import io as io_routes

    monkeypatch.setattr(io_routes, "EXCEL_EXPORT_SECONDS", 0.01)
    monkeypatch.setattr(io_routes, "_excel_child", lambda *a: None)
    return io_routes._export_excel_bytes()


def _matpower(tmp_path, monkeypatch):
    from routers import io as io_routes

    return io_routes._export_matpower()[0]


def _workbook(tmp_path, monkeypatch):
    from routers import results

    return results.get_results_workbook(user=_user())


def _workbook_views(tmp_path, monkeypatch):
    from routers import results

    return results.get_results_workbook_views(user=_user())


def _report_sources(tmp_path, monkeypatch):
    from services.reports import network_chapters

    return network_chapters.read_sources()


def _chart_fingerprint(tmp_path, monkeypatch):
    from services.reports import chart_snapshots

    return chart_snapshots.active_solve_fingerprint()


def _grid_risk(tmp_path, monkeypatch):
    from routers import reports

    ctx = PyPSAService.get_active_context()
    project = SimpleNamespace(uuid=ctx.project_uuid, name="P", org_id=None)
    return reports._grid_risk_source(project, tmp_path)


def _run_report(tmp_path, monkeypatch):
    """The run's report step reads fuel prices off the bound context's
    network (harness/run_report.py, `harness_source`)."""
    from harness import run_report
    from routers import report_jobs
    from services import chat_tools

    ctx = PyPSAService.get_active_context()
    pid = str(ctx.project_uuid)
    path = tmp_path / "task.json"
    path.write_text(
        json.dumps(
            {
                "task_id": "t1",
                "project_id": pid,
                "status": "running",
                "run": {
                    "profile": "eh_site@1",
                    "status": "running",
                    "stages": {"report": {"status": "running"}},
                    "runner": {"lease_owner": "a"},
                },
                "steps": [
                    {
                        "id": "report.1",
                        "tool": "generate_report",
                        "args": {},
                        "native": "report",
                        "status": "pending",
                    }
                ],
            }
        )
    )
    read = []
    monkeypatch.setattr(
        chat_tools, "_report_project", lambda: SimpleNamespace(uuid=pid)
    )
    monkeypatch.setattr(
        run_report, "harness_source", lambda *a: read.append(a[3]) or {}
    )
    monkeypatch.setattr(report_jobs, "_resolve_profile", lambda: {})
    monkeypatch.setattr(report_jobs, "_provider_or_400", lambda profile: None)
    monkeypatch.setattr(report_jobs, "_evidence_for", lambda *a, **k: ({}, {}))
    monkeypatch.setattr(report_jobs, "_start", lambda *a, **k: "r1")
    step = json.loads(path.read_text())["steps"][0]
    out = run_report.start(path, ctx, step, instance="a")
    record = json.loads(path.read_text())["steps"][0]
    if out == "network_busy":
        assert record["status"] == "pending" and "attempt_id" not in record, record
        raise NetworkBusy()  # re-pended for the runner's next scan
    assert read and read[-1] is ctx.__dict__["network"], "no network was read"
    return record


def _raw_network():
    return PyPSAService.get_active_context().__dict__["network"]


def _energy_flows_csv(tmp_path, monkeypatch):
    from routers import results

    return results.get_energy_flows_csv(period=None, from_=None, to_=None)


def _asset_xlsx_route(tmp_path, monkeypatch):
    from routers import asset_results

    name = _raw_network().generators.index[0]  # not through the spy
    return asset_results.export_asset_results_xlsx(
        "Generator",
        name,
        scope="view",
        category="summary",
        metrics="",
        source="lopf",
        from_=None,
        to=None,
        period=None,
        mode="chronological",
    )


def _asset_xlsx_chat(tmp_path, monkeypatch):
    from services.chat_dispatchers import asset_results

    name = _raw_network().generators.index[0]  # not through the spy
    return asset_results.export_asset_results("Generator", name)


READERS = {
    "netcdf": _netcdf,
    "csv": _csv,
    "excel": _excel,
    "matpower": _matpower,
    "workbook": _workbook,
    "workbook_views": _workbook_views,
    "report_sources": _report_sources,
    "chart_fingerprint": _chart_fingerprint,
    "grid_risk": _grid_risk,
    "run_report": _run_report,
    "energy_flows_csv": _energy_flows_csv,
    "asset_xlsx_route": _asset_xlsx_route,
    "asset_xlsx_chat": _asset_xlsx_chat,
}


def _outcome(name, tmp_path, monkeypatch):
    try:
        READERS[name](tmp_path, monkeypatch)
    except NetworkBusy:
        return "busy"
    except Exception:  # noqa: BLE001 — no solve yet, the stubbed Excel child: not what this checks
        return "other"
    return "ok"


@pytest.mark.parametrize("name", sorted(READERS))
def test_a_write_overlapping_once_is_read_again(name, overlaps, tmp_path, monkeypatch):
    overlaps.left = 1
    assert _outcome(name, tmp_path, monkeypatch) != "busy"
    assert overlaps.left == 0, "the reader never read the network"
    assert overlaps.reads >= 2, "the overlapped read was not read again"
    assert overlaps.outside == 0, "the network was read outside the window"


@pytest.mark.parametrize("name", sorted(READERS))
def test_the_network_is_resolved_inside_the_window(
    name, overlaps, tmp_path, monkeypatch
):
    """GK B condition 2: `n` is resolved after the epoch is recorded and
    before it is re-checked; a reader that read it first is caught here."""
    _outcome(name, tmp_path, monkeypatch)
    assert overlaps.reads, "the reader never read the network"
    assert overlaps.outside == 0, f"{overlaps.outside} read(s) outside the window"


@pytest.mark.parametrize("name", sorted(READERS))
def test_a_write_overlapping_every_read_is_refused(
    name, overlaps, tmp_path, monkeypatch
):
    overlaps.left = -1
    assert _outcome(name, tmp_path, monkeypatch) == "busy"


def test_the_refusal_is_409_network_busy():
    exc = NetworkBusy()
    assert exc.status_code == 409
    assert exc.detail["error_kind"] == "network_busy"
    assert "try again in a moment" in exc.detail["message"].lower()


# ── The read protocol (GK B (78) condition 2) ────────────────────────────────


def _ctx():
    return SimpleNamespace(write_epoch=WriteEpoch(), network=object())


def test_a_stable_epoch_reads_once_without_waiting():
    ctx, calls = _ctx(), []
    t0 = time.monotonic()
    assert ctx_read(ctx, lambda n: calls.append(n) or "x") == "x"
    assert calls == [ctx.network]
    assert time.monotonic() - t0 < network_read.WAIT_S


def test_the_reader_waits_for_an_odd_epoch_to_end(monkeypatch):
    monkeypatch.setattr(network_read, "WAIT_S", 60.0)
    ctx = _ctx()
    # Begun on another thread: on its own thread a read refuses at once (39 (b)).
    writer = threading.Thread(target=ctx.write_epoch.begin)
    writer.start()
    writer.join()
    threading.Timer(0.05, ctx.write_epoch.end).start()
    t0 = time.monotonic()
    assert ctx_read(ctx, lambda n: "x") == "x"
    assert 0.04 < time.monotonic() - t0 < 30  # woken by end(), not by WAIT_S


def test_an_epoch_that_stays_odd_is_refused(monkeypatch):
    monkeypatch.setattr(network_read, "WAIT_S", 0.05)
    ctx = _ctx()
    ctx.write_epoch.begin()
    with pytest.raises(NetworkBusy):
        ctx_read(ctx, lambda n: pytest.fail("read during an odd epoch"))


def test_an_exception_while_the_epoch_moved_is_refused_not_raised():
    ctx = _ctx()

    def read(n):
        ctx.write_epoch.begin()
        ctx.write_epoch.end()
        raise KeyError("half-written")

    with pytest.raises(NetworkBusy):
        ctx_read(ctx, read)


def test_an_exception_on_a_stable_epoch_passes_through():
    with pytest.raises(KeyError):
        ctx_read(_ctx(), lambda n: {}["missing"])


def test_a_raising_write_cannot_leave_the_epoch_odd_once_ended():
    epoch = WriteEpoch()
    with pytest.raises(RuntimeError):
        epoch.begin()
        try:
            raise RuntimeError("handler")
        finally:
            epoch.end()
    assert epoch.value % 2 == 0 and epoch.wait_even(0) == epoch.value


# ── Per context (GK B (78) condition 1) ──────────────────────────────────────


def _reader_done(start, bind):
    """Run the MATPOWER export on another thread, bound to `bind`."""
    from routers import io as io_routes

    done = threading.Event()

    def run():
        PyPSAService.bind_request_context(bind)
        start.wait(10)
        io_routes._export_matpower()[0]
        done.set()

    threading.Thread(target=run, daemon=True).start()
    return done


def test_a_foreground_write_does_not_delay_a_background_reader(baseline):  # noqa: F811
    foreground = PyPSAService.get_active_context()
    background = copy.copy(foreground)
    background.network = foreground.network.copy()
    background.write_epoch = WriteEpoch()

    start = threading.Event()
    foreground.write_epoch.begin()
    try:
        done = _reader_done(start, background)
        start.set()
        assert done.wait(2), "a foreground write delayed a background reader"
    finally:
        foreground.write_epoch.end()

    start = threading.Event()
    background.write_epoch.begin()
    try:
        done = _reader_done(start, background)
        start.set()
        assert not done.wait(0.5), "the background reader ran during its own write"
    finally:
        background.write_epoch.end()
    assert done.wait(10)


def test_the_epoch_travels_with_the_context_across_a_swap(baseline):  # noqa: F811
    epoch = PyPSAService.get_active_context().write_epoch
    PyPSAService.set_network(PyPSAService.get_network().copy())
    assert PyPSAService.get_active_context().write_epoch is epoch


# ── No contention: the bytes are today's ─────────────────────────────────────


def test_the_exports_are_unchanged_without_contention(baseline):  # noqa: F811
    """Raw bytes for MATPOWER and NetCDF (as written by today's call on the
    same network); CSV compares each zip member's bytes, since a zip records
    each member's write time."""
    import pathlib
    import tempfile

    from routers import io as io_routes

    n = PyPSAService.get_network()
    assert io_routes._export_matpower()[0] == io_routes._matpower_text(n)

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


def test_the_epoch_travels_with_the_context_across_a_reset(baseline):  # noqa: F811
    """A gated write that spans a reset (New, Reset, load_project) ends the
    epoch it began, and readers wait on that same epoch."""
    epoch = PyPSAService.get_active_context().write_epoch
    PyPSAService.reset_network()
    assert PyPSAService.get_active_context().write_epoch is epoch


# ── Review asks on #2248 (GK B (79)) ─────────────────────────────────────────


def test_a_running_solve_refuses_the_workbook_without_waiting(baseline, monkeypatch):  # noqa: F811
    """Condition 6: the quick `_solver_in_flight` 409 comes before the read
    window, so an odd epoch adds no wait to it."""
    from fastapi import HTTPException

    from routers import results

    monkeypatch.setattr(results, "_solver_in_flight", lambda: True)
    epoch = PyPSAService.get_active_context().write_epoch
    epoch.begin()
    try:
        t0 = time.monotonic()
        with pytest.raises(HTTPException) as ei:
            results.get_results_workbook(user=_user())
        assert time.monotonic() - t0 < network_read.WAIT_S
    finally:
        epoch.end()
    assert ei.value.status_code == 409
    assert ei.value.detail["error_kind"] == "results_workbook_stale"


def test_the_study_views_build_on_the_read_network_without_a_nested_read(monkeypatch):
    """Condition 1: the views' study probe builds the workbook from the `n`
    the outer read resolved; it opens no second read window."""
    from fastapi.responses import Response

    from routers import results

    built = []
    monkeypatch.setattr(results, "_solver_in_flight", lambda: False)
    monkeypatch.setattr(
        results,
        "_get_results_workbook",
        lambda n, *a: built.append(n) or Response(status_code=409),
    )
    monkeypatch.setattr(
        network_read, "ctx_read", lambda *a: pytest.fail("a nested ctx_read")
    )
    sentinel = object()
    assert results._study_workbook_views(sentinel, _user()) == set()
    assert built == [sentinel]


def test_the_stale_check_passes_busy_through(baseline, monkeypatch):  # noqa: F811
    """`_refuse_stale` answers busy, never `report_stale`, when the evidence
    read overlapped a gated write."""
    from routers import reports

    def busy(project):
        raise NetworkBusy()

    monkeypatch.setattr(reports, "_current_evidence", busy)
    ctx = PyPSAService.get_active_context()
    project = SimpleNamespace(uuid=ctx.project_uuid, name="P")
    doc = SimpleNamespace(evidence_hash="h", version=1)
    with pytest.raises(NetworkBusy):
        reports._refuse_stale(project, doc)


def test_a_busy_report_step_goes_back_to_pending(overlaps, tmp_path, monkeypatch):
    """A transient overlap re-pends the run's report step for the next scan;
    the stage never fails on it."""
    overlaps.left = -1
    with pytest.raises(NetworkBusy):
        _run_report(tmp_path, monkeypatch)
    task = json.loads((tmp_path / "task.json").read_text())
    assert task["steps"][0]["status"] == "pending"
    assert task["run"]["stages"]["report"]["status"] == "running"


def test_an_export_tool_reports_network_busy_through_dispatch(overlaps, monkeypatch):
    """ERROR-KIND-KEY-1: through `loop.dispatch_tool_call`, an export that
    overlaps a gated write on every read reaches the tool_error frame and the
    collector as `network_busy`."""
    from harness import restrictions
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession
    from services import chat_service, chat_tools, dirty_state

    chat_service._reset_sessions_for_tests()
    monkeypatch.setattr(dirty_state, "mark_dirty", lambda: None)
    monkeypatch.setattr(dirty_state, "bump_revision", lambda: None)
    # No database user here: the org restriction read is not what this checks.
    monkeypatch.setattr(restrictions, "capture", lambda *a, **k: None)
    monkeypatch.setattr(restrictions, "require_allowed", lambda r, tier: None)
    overlaps.left = -1
    session = ChatSession(model="m", owner_user_id=_user().id)
    frames, collector = [], []

    ctx = PyPSAService.get_active_context()

    def run():
        # The spied context and the session's owner, as the chat route binds them.
        PyPSAService.bind_request_context(ctx)
        chat_tools.set_acting_user(_user().id)
        for f in dispatch_tool_call(
            session,
            {"id": "tu_1", "name": "export_matpower", "input": {}},
            collector,
            offered_tool_names={"export_matpower"},
        ):
            frames.append(f)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    deadline = time.monotonic() + 20
    decided = False
    while t.is_alive() and time.monotonic() < deadline:
        card = next((p for e, p in frames if e == "tool_pending_confirmation"), None)
        if card is not None and not decided:
            session.record_decision(card["confirmation_token"], "approve")
            decided = True
        time.sleep(0.01)
    t.join(5)
    assert not t.is_alive(), frames
    kinds = [p.get("error_kind") for e, p in frames if e == "tool_error"]
    assert "network_busy" in kinds, frames
    assert "network_busy" in json.dumps(collector)


def test_a_stale_busy_attempt_leaves_a_newer_claim_alone(tmp_path, monkeypatch):
    """SURVIVOR-ON-THE-FIX-1: a busy start re-pends only its own claim. When a
    newer attempt has reclaimed the step meanwhile, that claim stays running
    with its own `attempt_id`."""
    from harness import run_report
    from harness import runner as harness_runner
    from routers import report_jobs
    from services import chat_tools

    pid = "p1"
    path = tmp_path / "task.json"
    path.write_text(
        json.dumps(
            {
                "task_id": "t1",
                "project_id": pid,
                "status": "running",
                "run": {
                    "profile": "eh_site@1",
                    "status": "running",
                    "stages": {"report": {"status": "running"}},
                    "runner": {"lease_owner": "a"},
                },
                "steps": [
                    {
                        "id": "report.1",
                        "tool": "generate_report",
                        "args": {},
                        "native": "report",
                        "status": "pending",
                    }
                ],
            }
        )
    )
    monkeypatch.setattr(
        chat_tools, "_report_project", lambda: SimpleNamespace(uuid=pid)
    )
    monkeypatch.setattr(report_jobs, "_resolve_profile", lambda: {})
    monkeypatch.setattr(report_jobs, "_provider_or_400", lambda profile: None)

    def reclaimed_then_busy(ctx, fn):
        def newer(t):
            t["steps"][0].update(status="running", attempt_id="newer")

        harness_runner._update(path, newer)
        raise NetworkBusy()

    monkeypatch.setattr(run_report, "ctx_read", reclaimed_then_busy)
    ctx = SimpleNamespace(project_uuid=pid, write_epoch=WriteEpoch(), network=object())
    step = json.loads(path.read_text())["steps"][0]
    assert run_report.start(path, ctx, step, instance="a") == "network_busy"
    record = json.loads(path.read_text())["steps"][0]
    assert record["status"] == "running" and record["attempt_id"] == "newer", record
