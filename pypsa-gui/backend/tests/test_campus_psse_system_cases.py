"""DC 47 PR 3: system-event cases reach the campus run's PSS/E packs only from the job's own code.

No request, chat call, stored setting or imported file can name a case; a refused case never costs the
study or its packs; a stop is asked between packs.
"""

import io
import json
import threading
import uuid
import zipfile

import pytest
from fastapi import HTTPException

from gridspine.drivers.campus_study import SystemRequest
from gridspine.handoff.psse_pack import SUBDIR
from gridspine.handoff.psse_system_cases import SysChannel, SystemCase
from gridspine.ingest.psse_raw_parse import read_raw_text
from gridspine.static.parallel import Stopped
from services import campus_electrical_service as ce
from services import chat_tools
from services import solve_queue as sq
from services.chat_tools_schema import TOOLS
from tests import test_campus_electrical_router as _router
from tests import test_campus_electrical_service as _ces
from tests.test_campus_island_hours_run import _island_campus, _run
from tests.test_campus_island_tables import _sidecar
from tests.test_campus_psse_bundles import _tree

hub, user_and_db = _ces.hub, _ces.user_and_db
router_hub = _router.hub

NAMES = ("system", "system_cases", "dispatch_rows", "chain_fingerprint")


# --- who may name a case: nobody outside the job ------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_the_run_route_drops_the_name_before_the_service(
    client, router_hub, monkeypatch, name
):
    calls = []
    monkeypatch.setattr(
        ce,
        "enqueue_run",
        lambda project, settings, user: (
            calls.append(settings) or {"id": "j", "kind": "campus"}
        ),
    )
    resp = client.post(
        "/api/campus-electrical/Router Hub/run",
        json={"k": 2, name: [{"kind": "unit_trip"}]},
    )
    assert resp.status_code in (202, 422), resp.text
    assert all(set(s) <= set(ce.DEFAULTS) for s in calls)


@pytest.mark.parametrize("name", NAMES)
def test_the_chat_tool_takes_no_such_argument(name):
    schema = next(t for t in TOOLS if t["name"] == "campus_run_study")["input_schema"]
    assert name not in schema["properties"]
    with pytest.raises(TypeError, match=name):
        chat_tools.campus_run_study("Hub", **{name: [{"kind": "unit_trip"}]})


@pytest.mark.parametrize("name", NAMES)
def test_a_stored_setting_is_refused_when_the_job_runs(hub, monkeypatch, name):
    """A requeued job runs on its stored settings: a changed row is refused before any step."""
    ce.draft(hub)
    monkeypatch.setattr(
        ce.cs, "prepare_campus", lambda *a: pytest.fail("the run started")
    )
    job = sq.SolveJob(
        uuid.uuid4(),
        project_id=hub.name,
        project_key=f"{hub.org_id}:{hub.id}",
        storage_dir=hub.storage_path,
        solver_config_json=json.dumps({"k": 1, name: [{"kind": "unit_trip"}]}),
        kind=sq.KIND_CAMPUS,
    )
    with pytest.raises(HTTPException, match=f"unknown setting.*{name}") as exc:
        ce.run_queued(job, lambda *a: None, threading.Event())
    assert exc.value.status_code == 422


def test_the_job_itself_passes_no_cases_yet(hub, monkeypatch):
    _sidecar(hub)
    _island_campus(hub)
    seen = []
    real = ce.cs.psse_campus
    monkeypatch.setattr(
        ce.cs, "psse_campus", lambda *a, **kw: seen.append(kw) or real(*a, **kw)
    )
    _run(hub)
    assert len(seen) == 1 and "system" not in seen[0]


# --- the job's export step -----------------------------------------------------------------


@pytest.fixture
def ran(hub):
    """A finished run, its island hours, and a request on the first of them."""
    _sidecar(hub)
    _island_campus(hub)
    run = _run(hub)
    hours = ce.cs.island_hours(run)
    return (
        hub,
        run,
        hours,
        _step(_load(next((run / "psse").glob(f"*/{SUBDIR}/*.raw")).read_text())),
    )


def _step(load):
    return SystemCase(
        "step",
        "load_step",
        "p",
        "dp_p.raw",
        1.0,
        5.0,
        load,
        (SysChannel("fdev_pu", load[0]),),
        grid_corner="minimum",
        params={"step_mw": -0.1},
        other_corner_not_run="only the weak grid is asked",
    )


def _load(raw):
    """``(bus, id)`` of the RAW's first load."""
    row = read_raw_text(raw).tables["load"].iloc[0]
    return int(row["I"]), str(row["ID"]).strip(" '")


def _status(run):
    return json.loads((run / ce.PSSE_STATUS_FILE).read_text())


def test_the_step_writes_the_jobs_cases_bound_to_the_runs_solve(ran):
    hub, run, hours, case = ran
    ce._psse_bundles(
        run, hub, system=lambda: {hours[0]: SystemRequest([case], {"p": hours[0]})}
    )
    status = _status(run)
    assert "system_cases_error" not in status and len(status["bundles"]) == len(hours)
    # the campus declares no plant, so the pack has no battery and no read-back contract: its manifest is read here
    first, *rest = (
        json.loads((run / "psse" / b / SUBDIR / "manifest.json").read_text())
        for b in status["bundles"]
    )
    assert list(first["system_cases"]) == ["step"] and not [
        m for m in rest if "system_cases" in m
    ]
    point = first["dispatch_points"]["p"]
    solved = json.loads((run / ce.cs.CAMPUS_MANIFEST).read_text())["network_sha256"]
    assert ((point["period"], point["hour"]), point["network_sha256"]) == (
        hours[0],
        solved,
    )


@pytest.mark.parametrize("what", ["case", "cap", "build", "crash"])
def test_a_refused_case_leaves_the_packs_without_cases_and_a_reason(
    ran, monkeypatch, what
):
    hub, run, hours, case = ran
    before = _tree(run / "psse")
    if what == "case":
        bad = SystemRequest([_step((9999, "9"))], {"p": hours[0]})
        system, why = lambda: {hours[0]: bad}, "step: "
    elif what == "cap":
        system = lambda: {hours[0]: SystemRequest([case] * 25, {"p": hours[0]})}  # noqa: E731
        why = "more than 24"
    elif what == "build":

        def system():
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "an unreadable series")

        why = "could not be built (UnicodeDecodeError)"
    else:
        real = ce.cs.psse_campus

        def crash(*a, **kw):
            if "system" in kw:
                raise ZeroDivisionError("a fault in the case code")
            return real(*a, **kw)

        monkeypatch.setattr(ce.cs, "psse_campus", crash)
        system, why = (
            lambda: {hours[0]: SystemRequest([case], {"p": hours[0]})},
            "could not be written (ZeroDivision",
        )
    ce._psse_bundles(run, hub, system=system)
    status = _status(run)
    assert why in status["system_cases_error"] and status["bundles"]
    assert _tree(run / "psse") == before
    listed = ce.psse_bundles(hub)
    assert (
        listed["error"] is None
        and listed["system_cases_error"] == status["system_cases_error"]
        and [b["name"] for b in listed["bundles"]] == status["bundles"]
    )


def test_a_stop_is_asked_between_packs_and_passes_through(ran):
    hub, run, hours, case = ran
    before = _tree(run / "psse")
    asked = []

    def stop():
        asked.append(1)
        return len(asked) > 1

    if len(hours) < 2:
        pytest.skip("the campus has one island hour")
    with pytest.raises(Stopped):
        ce._psse_bundles(
            run,
            hub,
            should_stop=stop,
            system=lambda: {hours[0]: SystemRequest([case], {"p": hours[0]})},
        )
    assert len(asked) == 2 and _tree(run / "psse") == before


def test_a_stop_in_the_step_aborts_the_run_and_keeps_the_study_before_it(
    ran, monkeypatch
):
    hub, run, _hours, _case = ran
    before = _tree(run)

    def stopped(*_a, **_k):
        raise Stopped("stopped")

    monkeypatch.setattr(ce.cs, "psse_campus", stopped)
    with pytest.raises(ce.CampusRunAborted, match="PSS/E bundles"):
        _run(hub)
    assert _tree(run) == before


# --- a project from elsewhere brings no pack -------------------------------------------------


def test_an_imported_bundle_brings_no_pack_and_no_series(
    client, api_project, project_storage_dir
):
    name = api_project("packs_src")
    src = io.BytesIO(client.get(f"/api/projects/{name}/bundle").content)
    planted = [
        "campus_electrical/run/psse/b/psse/manifest.json",
        "campus_electrical/run/psse_status.json",
        "campus_electrical/run/psse/b/psse/system_cases.json",
        "dc_hires/series.csv",
        "smoothing/run.json",
        "campus_electrical/run/smoothing/run.json",
    ]
    out = io.BytesIO()
    with zipfile.ZipFile(src) as old, zipfile.ZipFile(out, "w") as new:
        assert not [
            n
            for n in old.namelist()
            if n.startswith(("dc_hires", "smoothing")) or "/psse" in n
        ]
        for n in old.namelist():
            if (
                n != "manifest.json"
            ):  # without it, as an older bundle: with it the planted files are refused outright
                new.writestr(n, old.read(n))
        for n in planted:
            new.writestr(n, "{}")
    r = client.post(
        "/api/projects/import_bundle?name=packs_dst",
        files={"file": ("p.pypsaproj.zip", out.getvalue(), "application/zip")},
    )
    assert r.status_code in (200, 201), r.text
    root = project_storage_dir("packs_dst")
    assert not [
        p
        for p in root.rglob("*")
        if p.name in ("psse", "psse_status.json", "dc_hires", "smoothing")
    ]
