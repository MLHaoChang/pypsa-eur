"""AS-10: the intent comparison job routes (the runner is stubbed; no LP)."""

from __future__ import annotations

import threading
import time

import pytest

import routers.compare as compare_router
from services.compare import intent_jobs
from tests.test_intent_table import _result
from tests.test_worksheet_foreign_lock import same_org_other_user  # noqa: F401 (fixture)

_REAL_INTENT_INPUTS = compare_router._intent_inputs

INPUTS = {
    "link": "poc",
    "envelope": {"phases": [], "max": {}},
    "ramp_mw_per_min": 10.0,
    "sk_mva": 1000.0,
    "pst_limit": 1.0,
    "transformer_library_mva": [50.0, 100.0],
}
URL = "/api/projects/{}/intent-comparison"


def stub_project_inputs(monkeypatch):
    """The stub network has no point-of-connection values or backup battery either: those have their own tests
    on the DC template (test_intent_comparison_dc_template.py). Here the request's inputs pass through as given."""
    monkeypatch.setattr(
        "routers.compare._intent_inputs",
        lambda row, project, n, cfg, req=None, **kw: (dict(req), {}),
    )
    monkeypatch.setattr("services.compare.intent_inputs.apply_pq", lambda n, inp: inp)
    monkeypatch.setattr("routers.compare._has_backup_reserve", lambda n: True)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    # The stub network has no campus link: the input check has its own tests below.
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner._check_inputs", lambda n, inp: None
    )
    stub_project_inputs(monkeypatch)
    intent_jobs.clear()
    yield
    intent_jobs.clear()


def _post(client, name, intents, **kw):
    body = {"intents": intents, "critical_mw": 80.0, "inputs": INPUTS, **kw}
    return client.post(URL.format(name), json=body)


def _wait(client, name, status="running", timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(URL.format(name))
        if r.json()["status"] != status:
            return r.json()
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_two_intents_run_as_a_job_and_give_two_rows_with_the_intent_backup(
    client, api_project, monkeypatch
):
    name = api_project()
    seen = []

    def fake_run(network, config, inp, **kw):
        seen.append(config.envelope_floors["backup_mwh"])
        return _result()

    monkeypatch.setattr("services.adequacy.sizing_loop_runner.run_sizing", fake_run)
    r = _post(
        client, name, [{"intent": "A", "backup_autonomy_h": 6.0}, {"intent": "B"}]
    )
    assert r.status_code == 202, r.text
    done = _wait(client, name)
    assert done["status"] == "done"
    assert [x["intent"] for x in done["rows"]] == ["A", "B"]
    assert seen == [480.0, None]


def test_runs_on_the_named_projects_network_not_the_active_one(
    client, api_project, monkeypatch
):
    from services.pypsa_service import PyPSAService

    first = api_project("first")
    api_project("second")  # now the active project
    nets = []

    def fake_run(network, config, inp, **kw):
        nets.append(network)
        return _result()

    monkeypatch.setattr("services.adequacy.sizing_loop_runner.run_sizing", fake_run)
    assert _post(client, first, [{"intent": "A"}, {"intent": "B"}]).status_code == 202
    _wait(client, first)
    assert len(nets) == 2 and all(n is not PyPSAService.get_network() for n in nets)


@pytest.mark.parametrize(
    "intents",
    [
        [{"intent": "A"}],
        [{"intent": "A"}, {"intent": "A"}],
        [{"intent": "A"}, {"intent": "Z"}],
        [{"intent": x} for x in "ABCDE"] + [{"intent": "A"}],
        [{"intent": "A", "backup_autonomy_h": 0}, {"intent": "B"}],
        [{"intent": "A", "backup_autonomy_h": 1e9}, {"intent": "B"}],
        [{"intent": "A", "backup_autonomy_h": "nan"}, {"intent": "B"}],
        [{"intent": "A", "surprise": 1}, {"intent": "B"}],
    ],
)
def test_bad_intents_are_422(client, api_project, intents):
    assert _post(client, api_project(), intents).status_code == 422


def test_unknown_request_field_is_422(client, api_project):
    assert (
        _post(
            client, api_project(), [{"intent": "A"}, {"intent": "B"}], extra=1
        ).status_code
        == 422
    )


def test_a_refusal_or_exception_in_one_intent_is_that_rows_failed_status(
    client, api_project, monkeypatch
):
    from services.adequacy.sizing_loop_runner import SizingLoopRefusal

    name = api_project()
    calls = []

    def fake_run(network, config, inp, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise SizingLoopRefusal("link poc carries no AS-05 PQ tags")
        raise RuntimeError("solver crashed")

    monkeypatch.setattr("services.adequacy.sizing_loop_runner.run_sizing", fake_run)
    _post(client, name, [{"intent": "A"}, {"intent": "B"}])
    done = _wait(client, name)
    assert done["status"] == "done"
    rows = done["rows"]
    assert [r["outcome"] for r in rows] == ["failed", "failed"]
    assert "PQ tags" in rows[0]["verdict"] and "crashed" in rows[1]["verdict"]


def test_second_start_while_running_is_409_and_abort_stops_with_aborted_rows(
    client, api_project, monkeypatch
):
    name = api_project()
    started = threading.Event()

    dirs = []

    def fake_run(network, config, inp, stop_event=None, **kw):
        dirs.append(kw.get("storage_dir"))
        started.set()
        assert stop_event.wait(10)
        return {"status": "aborted", "verdict": "aborted during round 1", "final": None}

    monkeypatch.setattr("services.adequacy.sizing_loop_runner.run_sizing", fake_run)
    import pathlib

    from services.adequacy import front_runner

    snaps = []
    real = front_runner._snapshot_sidecars

    def snapshot(project_dir):
        snaps.append(real(project_dir))
        return snaps[-1]

    monkeypatch.setattr(front_runner, "_snapshot_sidecars", snapshot)
    assert _post(client, name, [{"intent": "A"}, {"intent": "B"}]).status_code == 202
    assert started.wait(10)
    assert _post(client, name, [{"intent": "A"}, {"intent": "B"}]).status_code == 409
    # C#18 (GK A C18-2): the refused start leaves no sidecar copy behind; the running one keeps its own.
    assert len(snaps) == 2 and snaps[0][0] != snaps[1][0]
    assert dirs == [snaps[0][0]]  # the loop solves on the running job's own copy
    assert pathlib.Path(snaps[0][0]).is_dir() and not pathlib.Path(snaps[1][0]).exists()
    assert client.post(URL.format(name) + "/abort").json()["aborting"] is True
    done = _wait(client, name)
    assert done["status"] == "aborted"
    assert [r["outcome"] for r in done["rows"]] == ["aborted", "aborted"]
    assert not pathlib.Path(
        snaps[0][0]
    ).exists()  # the worker removed its copy on the way out


def test_get_before_any_run_is_200_null_and_abort_is_404(client, api_project):
    name = api_project()
    r = client.get(URL.format(name))
    assert r.status_code == 200 and r.json() is None
    assert client.post(URL.format(name) + "/abort").status_code == 404


def test_bad_sizing_inputs_are_422_not_failed_rows(client, api_project, monkeypatch):
    from services.adequacy import sizing_loop_runner as slr

    monkeypatch.undo()  # use the real input check: the link is not in the network
    intent_jobs.clear()
    name = api_project()
    assert _post(client, name, [{"intent": "A"}, {"intent": "B"}]).status_code == 422
    assert client.get(URL.format(name)).json() is None  # nothing started
    bad = {**INPUTS, "nonsense": 1}
    assert (
        _post(client, name, [{"intent": "A"}, {"intent": "B"}], inputs=bad).status_code
        == 422
    )
    assert slr is not None


def test_unknown_grid_code_is_422(client, api_project):
    name = api_project()
    r = _post(
        client, name, [{"intent": "D"}, {"intent": "B"}], grid_code="no_such_code"
    )
    assert r.status_code == 422


def test_intent_d_warning_follows_the_selected_grid_codes_ride_through_key(
    client, api_project, monkeypatch
):
    name = api_project()
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing", lambda *a, **k: _result()
    )
    accepts = {"ride_through_transfer_counts": {"value": True}}
    monkeypatch.setattr(
        "services.campus_electrical_service.grid_code_profile",
        lambda project, pid: accepts if pid == "ok_code" else {},
    )
    for code, expect in (("ok_code", 0), ("strict_code", 1), (None, 1)):
        intent_jobs.clear()
        assert (
            _post(
                client, name, [{"intent": "D"}, {"intent": "B"}], grid_code=code
            ).status_code
            == 202
        )
        rows = _wait(client, name)["rows"]
        d = next(r for r in rows if r["intent"] == "D")
        assert len(d["warnings"]) == expect, code
        if code is None:
            assert "No grid code set" in d["warnings"][0]


def test_the_projects_stored_solver_config_reaches_the_runner(
    client, api_project, monkeypatch
):
    name = api_project()
    seen, modes = [], []
    monkeypatch.setattr(
        "services.reliability_goal.stored_config",
        lambda d: {
            "envelope_floors": {"power_floor_mw": 7.0},
            "not_a_field": 1,
            "import_energy_cap_mwh_per_year": 5.0,
            "mode": "lpf",
        },
    )

    def fake_run(network, config, inp, **kw):
        seen.append(dict(config.envelope_floors))
        modes.append((config.import_energy_cap_mwh_per_year, config.mode))
        return _result()

    monkeypatch.setattr("services.adequacy.sizing_loop_runner.run_sizing", fake_run)
    _post(client, name, [{"intent": "A"}, {"intent": "B"}])
    _wait(client, name)
    assert seen[0]["power_floor_mw"] == 7.0 and seen[0]["backup_mwh"] == 320.0
    assert modes[0] == (
        None,
        "lopf",
    )  # the pack-only import cap is stripped, lpf coerced


@pytest.mark.parametrize(
    "commercial, tz", [({"timezone": "Europe/Berlin"}, "Europe/Berlin"), (None, None)]
)
def test_the_smoothing_run_is_read_once_with_the_saved_configs_timezone(
    client, api_project, monkeypatch, commercial, tz
):
    """DC 07c: the smoothing run's currency is judged with the project's saved ``commercial.timezone``. Issue 77:
    one read gives the floors and the torsional rows, so the two never come from different runs."""
    from services.solver import load_smoothing_store, load_smoothing_view

    name = api_project()
    raw = {} if commercial is None else {"commercial": commercial}
    monkeypatch.setattr("services.reliability_goal.stored_config", lambda d: raw)
    seen = []

    def read(d, n, ramp, *, timezone):
        seen.append((ramp, timezone))
        return "stale", None, "inputs_changed"

    monkeypatch.setattr(load_smoothing_view, "current_manifest", read)
    monkeypatch.setattr(load_smoothing_store, "read_judged", lambda d: ([{}], None))
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing", lambda *a, **k: _result()
    )
    r = _post(client, name, [{"intent": "A"}, {"intent": "B"}])
    assert r.status_code < 300, r.text
    _wait(client, name)
    assert seen == [(INPUTS["ramp_mw_per_min"], tz)]


def test_an_unbuildable_saved_config_is_422_not_defaults(
    client, api_project, monkeypatch
):
    name = api_project()
    monkeypatch.setattr(
        "services.reliability_goal.stored_config", lambda d: {"envelope_floors": "oops"}
    )
    monkeypatch.setattr(
        "routers.projects._solver_config_from_dict",
        lambda raw: (_ for _ in ()).throw(ValueError("bad envelope_floors")),
    )
    r = _post(client, name, [{"intent": "A"}, {"intent": "B"}])
    assert r.status_code == 422 and "cannot be used" in r.text
    assert client.get(URL.format(name)).json() is None


def test_jobs_are_keyed_by_project_uuid_so_a_recreated_project_sees_no_old_rows():
    class S:
        intent = "A"

    intent_jobs.start("uuid-1", [S()], lambda stop, note: {"rows": [{"intent": "A"}]})
    time.sleep(0.2)
    assert intent_jobs.get("uuid-1")["rows"] == [
        {"intent": "A", "sheet_ok": None, "sheet_flags": None}
    ]
    assert intent_jobs.get("uuid-2") is None


# --- the grid code resolved from the project's own store, with nothing stubbed (GK B) ---


def _d_row(client, name, **kw):
    intent_jobs.clear()
    assert (
        _post(client, name, [{"intent": "D"}, {"intent": "B"}], **kw).status_code == 202
    )
    return next(r for r in _wait(client, name)["rows"] if r["intent"] == "D")


def test_a_profile_published_into_the_project_store_with_the_key_accepted_gives_d_no_warning(
    client, api_project, monkeypatch
):
    import yaml

    name = api_project()
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing", lambda *a, **k: _result()
    )
    base = f"/api/campus-electrical/{name}/grid-codes"
    assert (
        client.post(f"{base}/drafts", json={"profile_id": "own_code"}).status_code
        == 200
    )
    profile = yaml.safe_load(client.get(f"{base}/drafts/own_code").json()["yaml"])
    profile["ride_through_transfer_counts"] = {
        "value": True,
        "clause": "generic engineering",
        "source": "assumed",
    }
    assert (
        client.put(
            f"{base}/drafts/own_code", json={"yaml": yaml.safe_dump(profile)}
        ).status_code
        == 200
    )
    pub = client.post(
        f"{base}/drafts/own_code/publish", json={"allow_unconfirmed": True}
    )
    assert pub.status_code == 200, pub.text
    assert _d_row(client, name, grid_code="own_code")["warnings"] == []


def test_a_shipped_code_without_the_key_gives_d_the_no_ups_warning(
    client, api_project, monkeypatch
):
    name = api_project()
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing", lambda *a, **k: _result()
    )
    warnings = _d_row(client, name, grid_code="eu_rfg_dcc_ce")["warnings"]
    assert len(warnings) == 1 and "ride-through" in warnings[0]


def test_a_raw_profile_in_the_body_is_422(client, api_project):
    name = api_project()
    r = _post(
        client,
        name,
        [{"intent": "D"}, {"intent": "B"}],
        profile={"ride_through_transfer_counts": {"value": True}},
    )
    assert r.status_code == 422


def test_a_set_grid_code_that_no_longer_loads_does_not_refuse_a_body_that_names_one(
    client, api_project, monkeypatch, _auth_db
):
    """GRID-04 S2: the body's grid code is the one the comparison uses; a missing set code does not 422 it."""
    name = api_project()
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing", lambda *a, **k: _result()
    )
    base = f"/api/campus-electrical/{name}/grid-codes"
    assert (
        client.post(f"{base}/drafts", json={"profile_id": "own_code"}).status_code
        == 200
    )
    pub = client.post(
        f"{base}/drafts/own_code/publish", json={"allow_unconfirmed": True}
    )
    assert pub.status_code == 200, pub.text
    put = client.put(
        f"/api/campus-electrical/{name}/grid-code-setting", json={"profile": "own_code"}
    )
    assert put.status_code == 200, put.text
    from sqlalchemy import select

    from db.models import Project
    from services import campus_electrical_service as ce

    with _auth_db[1]() as db:
        row = db.execute(select(Project).where(Project.name == name)).scalar_one()
        (ce.grid_codes_dir(row) / "own_code.yaml").unlink()
    assert (
        client.get(f"/api/campus-electrical/{name}/grid-code-setting").json()["missing"]
        is True
    )
    # the real reader of the project's grid code; only the network-side resolution stays stubbed
    monkeypatch.setattr("routers.compare._intent_inputs", _REAL_INTENT_INPUTS)
    monkeypatch.setattr(
        "services.compare.intent_inputs.resolve", lambda n, req, **kw: (dict(req), {})
    )
    r = _post(
        client, name, [{"intent": "D"}, {"intent": "B"}], grid_code="eu_rfg_dcc_ce"
    )
    assert r.status_code == 202, r.text


# ── DC 10a: picking a row keeps its control-settings sheet ───────────────────


def _sheet_run(monkeypatch, statuses=None):
    """run_sizing stubbed: each intent's result carries a real control-settings sheet when converged."""
    from tests.test_control_settings import _sheet

    order = iter(statuses or ["converged", "not_converged"])

    def fake_run(network, config, inp, **kw):
        status = next(order)
        sheet = _sheet() | {
            "ok": False,
            "flags": ["latency.fast: assumed"],
        }  # a flagged sheet
        return _result(status) | {"sheet": sheet if status == "converged" else None}

    monkeypatch.setattr("services.adequacy.sizing_loop_runner.run_sizing", fake_run)


def _dir_of(monkeypatch):
    seen = {}
    real = compare_router._load_pinned_network

    def spy(directory):
        seen["dir"] = directory
        return real(directory)

    monkeypatch.setattr(compare_router, "_load_pinned_network", spy)
    return seen


#: The polled record's keys (no stop event) and its rows' keys: the sheet never travels on the poll (GK A 10a-7).
JOB_KEYS = {
    "job_id",
    "status",
    "progress",
    "rows",
    "error",
    "started_at",
    "finished_at",
    "inputs",
    "fingerprint",
    "sidecar_digests",
    "planned_stops_read",
}
#: The polled row's keys: the sheet itself never travels on the poll (GK A 10a-7).
ROW_KEYS = {
    "intent",
    "status",
    "outcome",
    "verdict",
    "cost_eur",
    "cost_basis",
    "assets",
    "transformer_mva",
    "cost_rule",
    "load_rule",
    "loop_warnings",
    "loop_notes",
    "grid_code_warnings",
    "cost_note",
    "statcom_mvar",
    "checks",
    "failing",
    "unresolved",
    "not_run",
    "basis_note",
    "warnings",
    "backup_autonomy_h",
    "backup_energy_mwh",
    "sheet_ok",
    "sheet_flags",
}


def test_the_poll_carries_the_sheets_verdict_not_the_sheet(
    client, api_project, monkeypatch
):
    from services.compare import intent_jobs as J

    name = api_project()
    _sheet_run(monkeypatch)
    assert _post(client, name, [{"intent": "A"}, {"intent": "B"}]).status_code == 202
    done = _wait(client, name)
    assert set(done) == JOB_KEYS | {
        "sidecars_changed"
    }  # C#18: the route reads the digests' staleness
    assert [set(r) for r in done["rows"]] == [ROW_KEYS, ROW_KEYS]
    held = J.snapshot(next(iter(J._JOBS)), done["job_id"])  # the one project held
    a, b = held["rows"]
    assert (
        done["rows"][0]["sheet_ok"] is a["sheet"]["ok"]
        and done["rows"][0]["sheet_flags"] == a["sheet"]["flags"]
    )
    assert (
        b["sheet"] is None
        and done["rows"][1]["sheet_ok"] is None
        and done["rows"][1]["sheet_flags"] is None
    )


def test_choose_keeps_the_picked_rows_sheet_and_the_network_digest_the_campus_run_uses(
    client, api_project, monkeypatch
):
    from gridspine.drivers.campus_study import _sha256_file
    from services.compare import chosen_sheet

    name = api_project()
    seen = _dir_of(monkeypatch)
    _sheet_run(monkeypatch)
    _post(client, name, [{"intent": "A"}, {"intent": "B"}])
    done = _wait(client, name)
    r = client.post(
        URL.format(name) + "/choose", json={"job_id": done["job_id"], "intent": "A"}
    )
    assert r.status_code == 200, r.text
    d = seen["dir"]
    assert r.json() == chosen_sheet.read_chosen(d)
    fp = r.json()["fingerprint"]
    assert fp["network_sha256"] == _sha256_file(
        d / "network.nc"
    )  # the campus manifest's digest (10a-6)
    assert len(fp["inputs_sha256"]) == 64
    assert (d / chosen_sheet.SUBDIR / chosen_sheet.SHEET_CSV).is_file()


@pytest.mark.parametrize(
    "body, status",
    [
        ({"job_id": "another-run", "intent": "A"}, 409),
        ({"intent": "C"}, 404),
        ({"intent": "B"}, 422),
    ],
)
def test_choose_refuses_another_run_an_intent_not_run_and_a_row_with_no_sheet(
    client, api_project, monkeypatch, body, status
):
    name = api_project()
    seen = _dir_of(monkeypatch)
    _sheet_run(monkeypatch)
    _post(client, name, [{"intent": "A"}, {"intent": "B"}])
    done = _wait(client, name)
    r = client.post(
        URL.format(name) + "/choose", json={"job_id": done["job_id"]} | body
    )
    assert r.status_code == status, r.text
    assert not (seen["dir"] / "control_settings").exists()


def test_choose_refuses_when_no_comparison_is_held(client, api_project):
    name = api_project()
    r = client.post(URL.format(name) + "/choose", json={"job_id": "x", "intent": "A"})
    assert r.status_code == 409 and "run the comparison again" in r.text


def test_a_network_saved_after_the_comparison_makes_the_picked_sheet_stale(
    client, api_project, monkeypatch
):
    """The digest is of the bytes the comparison parsed; a later save of the network reads stale, never fresh."""
    from gridspine.drivers.campus_study import _sha256_file
    from services.compare import chosen_sheet

    name = api_project()
    seen = _dir_of(monkeypatch)
    _sheet_run(monkeypatch)
    _post(client, name, [{"intent": "A"}, {"intent": "B"}])
    done = _wait(client, name)
    nc = seen["dir"] / "network.nc"
    ran = _sha256_file(nc)
    nc.write_bytes(nc.read_bytes() + b"\0")  # saved again after the comparison
    chosen = client.post(
        URL.format(name) + "/choose", json={"job_id": done["job_id"], "intent": "A"}
    ).json()
    assert chosen["fingerprint"]["network_sha256"] == ran != _sha256_file(nc)
    grid = chosen["fingerprint"]["grid_code"] or "g"
    chosen["fingerprint"]["grid_code"] = grid
    assert (
        chosen_sheet.stale(chosen, network_sha256=_sha256_file(nc), grid_code=grid)
        == chosen_sheet.STALE
    )
    assert (
        chosen_sheet.stale(chosen, network_sha256=ran, grid_code=grid)
        == chosen_sheet.FRESH
    )


def test_a_running_job_shows_every_key_with_no_finish_yet():
    class S:
        intent = "A"

    go = threading.Event()
    intent_jobs.start("uuid-run", [S()], lambda stop, note: go.wait(5) and {"rows": []})
    try:
        rec = intent_jobs.get("uuid-run")
        assert (
            set(rec) == JOB_KEYS
            and rec["status"] == "running"
            and rec["finished_at"] is None
        )
    finally:
        go.set()


def test_choose_is_refused_under_another_users_lock_and_writes_nothing(
    client,
    api_project,
    monkeypatch,
    same_org_other_user,  # noqa: F811
):
    from tests.test_worksheet_foreign_lock import _is_lock_refusal

    name = api_project()
    seen = _dir_of(monkeypatch)
    _sheet_run(monkeypatch)
    _post(client, name, [{"intent": "A"}, {"intent": "B"}])
    done = _wait(client, name)
    assert client.post(f"/api/projects/{name}/lock").status_code == 200
    r = same_org_other_user.post(
        URL.format(name) + "/choose", json={"job_id": done["job_id"], "intent": "A"}
    )
    assert _is_lock_refusal(r), (r.status_code, r.text)
    assert not (seen["dir"] / "control_settings").exists()
    assert (
        client.post(
            URL.format(name) + "/choose", json={"job_id": done["job_id"], "intent": "A"}
        ).status_code
        == 200
    )


@pytest.mark.parametrize("requested", [None, "eu_rfg_dcc_ce"])
def test_the_fingerprint_names_the_requested_grid_code_else_the_projects(
    client, api_project, monkeypatch, requested
):
    from services.compare import chosen_sheet

    name = api_project()
    monkeypatch.setattr(
        "services.grid_code_setting.resolve", lambda row: {"id": "projects_own_code"}
    )
    _sheet_run(monkeypatch)
    kw = {} if requested is None else {"grid_code": requested}
    _post(client, name, [{"intent": "A"}, {"intent": "B"}], **kw)
    done = _wait(client, name)
    want = requested or "projects_own_code"
    assert done["fingerprint"]["grid_code"] == want
    chosen = client.post(
        URL.format(name) + "/choose", json={"job_id": done["job_id"], "intent": "A"}
    ).json()
    net = chosen["fingerprint"]["network_sha256"]
    assert (
        chosen_sheet.stale(chosen, network_sha256=net, grid_code=want)
        == chosen_sheet.FRESH
    )
    other = "projects_own_code" if requested else "eu_rfg_dcc_ce"
    assert (
        chosen_sheet.stale(chosen, network_sha256=net, grid_code=other)
        == chosen_sheet.STALE
    )


def test_uc_inner_is_validated_and_recorded_as_an_input(
    client, api_project, monkeypatch
):
    """DC chain 25 (GK A U3): an unknown `uc_inner` is 422; the mode run is in the job's recorded inputs, so a
    rerun in the other mode never reads as this one."""
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing", lambda *a, **k: _result()
    )
    name = api_project()
    r = _post(
        client,
        name,
        [{"intent": "A"}, {"intent": "B"}],
        inputs={**INPUTS, "uc_inner": "fast"},
    )
    assert r.status_code == 422 and "uc_inner must be one of project, relaxed" in r.text
    assert client.get(URL.format(name)).json() is None
    r = _post(
        client,
        name,
        [{"intent": "A"}, {"intent": "B"}],
        inputs={**INPUTS, "uc_inner": "relaxed"},
    )
    assert r.status_code == 202, r.text
    assert _wait(client, name)["inputs"]["values"]["uc_inner"] == "relaxed"
    intent_jobs.clear()
    assert _post(client, name, [{"intent": "A"}, {"intent": "B"}]).status_code == 202
    assert _wait(client, name)["inputs"]["values"]["uc_inner"] == "project"


def test_a_comparison_reads_its_own_projects_campus_file(
    client, api_project, monkeypatch
):
    """LOAD-PF-2: the power factors come from the compared project's campus file while another one is open."""
    from pathlib import Path

    from services import load_reactive, solve_capture
    from services.project_context import ProjectContext
    from services.pypsa_service import PyPSAService

    first, second = api_project("first"), api_project("second")  # the second stays open
    seen = {}

    def fake_run(network, config, inp, *, storage_dir=None, **kw):
        network.add("Bus", "campus", carrier="AC")
        network.add("Link", "trafo", bus0="grid", bus1="campus")
        network.add("Load", "dc", bus="campus", p_set=10.0)
        with PyPSAService.solving_context(
            ProjectContext(network=network, storage_dir=storage_dir)
        ):
            seen.update(
                {r["load"]: r["pf"] for r in load_reactive.behind(network, "trafo")[1]}
            )
        return _result()

    monkeypatch.setattr("services.adequacy.sizing_loop_runner.run_sizing", fake_run)
    held, both = _dir_of(monkeypatch), [{"intent": "A"}, {"intent": "B"}]
    for name, pf in ((first, 0.8), (second, 0.9)):
        assert (
            _post(client, name, both).status_code == 202
        )  # names the folder; no campus file yet
        _wait(client, name)
        assert seen["dc"] == 0.95
        path = Path(held["dir"]).joinpath(*load_reactive.CAMPUS_PATH)
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            "campus: {units: {DC: {kind: load, pypsa_name: dc, p_mw: {value: 10, source: project}, "
            f"pf: {{value: {pf}, source: user}}}}}}}}"
        )
    assert "/".join(load_reactive.CAMPUS_PATH) in solve_capture.sidecars()
    assert _post(client, first, both).status_code == 202
    assert _wait(client, first)["status"] == "done" and seen["dc"] == 0.8
