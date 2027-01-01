# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Generating the load profile marks the stage "Load and load-side BESS" (issue 78, PR 3b): the real route on the
data-centre template, and the battery's and the shaft-oscillation limits' answer, worked out on every read.
"""

from __future__ import annotations

import json
import pathlib
import shutil

import pandas as pd
import pytest

from services import project_meta, study_chain
from services.reports import chapters
from services.solver import load_smoothing_run as RUN
from services.solver import load_smoothing_store as S
from services.study_chain import bundle as B
from services.study_chain import load_record as L
from services.study_chain import marking
from services.study_chain import record as R

DC = {
    "phases": [{"cod": "2030-01-01", "it_mw": 40.0}],
    "utilisation": "ai_training",
    "pue_at_design": 1.25,
    "pue_temperature_slope_per_k": 0.03,
    "pue_design_temp_c": 12.0,
    "redundancy": "N+1",
    "critical_share": 0.85,
    "curtailable_share": 0.1,
    "ai_workload": {},
}
URL = "/api/campus-electrical/dc/dc-load"
REPO, NAN = pathlib.Path(__file__).resolve().parents[2], float("nan")


class Made:
    def __init__(self, client, ctx) -> None:
        self.client, self.ctx = client, ctx
        self.folder = pathlib.Path(ctx.storage_dir)

    @property
    def n(self):
        return self.ctx.network

    @property
    def unit(self) -> str:
        from services.solver.load_smoothing_view import run_unit

        return run_unit(self.n)

    def generate(self, status=200):
        r = self.client.post(f"{URL}/hires-run")
        assert r.status_code == status, r.text
        return r.json()

    def said(self) -> dict:
        r = self.client.get("/api/projects/dc/study-chain")
        assert r.status_code == 200, r.text
        return r.json()

    def load(self) -> dict:
        return next(s for s in self.said()["stages"] if s["stage"] == "load")

    def manifest(self, change=None) -> dict:
        path = self.folder / "dc_hires" / "smoothing" / "manifest.json"
        held = json.loads(path.read_text())
        if change:
            change(held)
            path.write_text(json.dumps(held))
        return held

    def in_horizon(self, held: dict) -> None:
        """The template's week does not hold the year's worst hours, so the schedule is moved into it."""
        held["schedule"] = [[self.n.snapshots[0].isoformat(), 1.0]]

    def size(self, **values) -> None:
        for column, value in values.items():
            self.n.storage_units.loc[self.unit, column] = value


@pytest.fixture
def dc(client, session_ctx):
    r = client.post(
        "/api/projects/from_template/eh_datacenter",
        params={"name": "dc"},
        json={"dc_load": DC},
    )
    assert r.status_code == 200, r.text
    made = Made(client, session_ctx(client))
    study_chain.record_stage(made.folder, "inputs")
    return made


@pytest.fixture
def ran(dc):
    dc.generate()
    return dc


# ── the record ──────────────────────────────────────────────────────────────


def test_generating_the_profile_marks_the_stage(dc):
    before = dc.load()
    assert before["status"] == "not_run"
    assert before["marking"]["where"] == marking.HERE
    assert before["next_run"] == {"runs": ["load_profile"], "text": None}
    run = dc.generate()
    row = dc.load()
    assert (row["status"], row["freshness"]) == ("done", "fresh")
    inputs = row["record"]["inputs"]
    assert inputs[R.LOAD_PINS] == {"digest": run["digest"]}
    assert inputs["network"] is None and set(inputs["basis"]) == {"poc_ramp"}
    assert [a["provenance"] for a in row["record"]["assumptions"]] == ["assumed"] * 2


def test_entered_settings_are_no_assumption(dc):
    held = dc.client.get(f"{URL}/hires-settings").json()
    smoothing = {**held["smoothing"], "soc_min_pu": 0.2, "soc_max_pu": 0.8}
    r = dc.client.put(f"{URL}/hires-settings", json={"base": held["revision"], "load": held["load"], "smoothing": smoothing})  # fmt: skip
    assert r.status_code == 200, r.text
    dc.generate()
    row = dc.load()
    assert row["status"] == "done" and row["record"]["assumptions"] == []
    assert "assumed" not in row["verdict"]["line"]


def test_what_the_run_did_not_read_leaves_it_done(ran):
    n = ran.n
    n.generators["marginal_cost"] = 99.0
    n.storage_units.loc[ran.unit, "capital_cost"] = 1.0
    S.apply_schedule(n, ran.unit, ran.manifest(ran.in_horizon))
    assert (ran.load()["status"], ran.load()["freshness"]) == ("done", "fresh")


def _ramp(dc):
    study_chain.override_criterion(dc.folder, "poc_ramp", 2.0, "from the operator")


def _settings(dc):
    held = dc.client.get(f"{URL}/hires-settings").json()
    body = {"base": held["revision"], "load": {**held["load"], "seed": 7}, "smoothing": held["smoothing"]}  # fmt: skip
    assert dc.client.put(f"{URL}/hires-settings", json=body).status_code == 200


def _efficiency(dc):
    dc.size(efficiency_store=0.5)


def _load(dc):
    r = dc.client.put(URL, json={"pue_at_design": 1.4})
    assert r.status_code == 200, r.text


def _no_battery(dc):
    dc.n.remove("StorageUnit", dc.unit)


@pytest.mark.parametrize("change", [_ramp, _settings, _efficiency, _load, _no_battery])
def test_what_the_run_read_marks_it_out_of_date(ran, change):
    change(ran)
    row = ran.load()
    assert row["status"] == "out_of_date" and R.LOAD_CODE in row["stale_because"]
    assert "verdict" not in row and row["next_run"]["runs"][-1] == "load_profile"
    ran.said()


def test_an_older_record_does_not_speak_for_a_newer_run(ran, monkeypatch):
    """The run was stored again with other settings and its record was not."""
    _settings(ran)
    monkeypatch.setattr(L, "write", lambda *a, **k: None)
    ran.generate()
    row = ran.load()
    assert row["status"] == "out_of_date" and row["stale_because"] == [R.LOAD_CODE]


def test_a_copy_without_the_run_asks_for_it(ran):
    shutil.rmtree(ran.folder / "dc_hires")
    row = ran.load()
    assert row["status"] == "out_of_date"
    assert row["stale_because"] == [R.LOAD_GONE_CODE]
    assert row["next_run"] == {"runs": ["load_profile"], "text": marking.PROFILE_AGAIN}
    ran.generate()
    assert ran.load()["status"] == "done"


def test_a_missing_window_file_asks_for_the_run(ran):
    next((ran.folder / "dc_hires").glob("*.npz")).unlink()
    assert ran.load()["stale_because"] == [R.LOAD_GONE_CODE]


@pytest.mark.parametrize("folder", ["dc_hires", "dc_hires/smoothing"])
def test_a_missing_manifest_asks_for_the_run(ran, folder):
    (ran.folder / folder / "manifest.json").unlink()
    assert ran.load()["stale_because"] == [R.LOAD_GONE_CODE]


@pytest.mark.parametrize("gone", ["ramp", "spec", "settings"])
def test_an_input_that_is_gone_makes_it_out_of_date(ran, monkeypatch, gone):
    from services import dc_hires_settings
    from services.adequacy import grid_readiness
    from services.solver import load_smoothing_view

    where, name = {
        "ramp": (grid_readiness, "ramp_in"),
        "spec": (load_smoothing_view, "project_spec"),
        "settings": (dc_hires_settings, "project_settings"),
    }[gone]
    monkeypatch.setattr(where, name, lambda *a: None)
    row = ran.load()
    assert (row["status"], row["stale_because"]) == ("out_of_date", [R.LOAD_CODE])


def test_a_ramp_limit_that_cannot_be_read_is_not_called_current(ran, monkeypatch):
    from services.adequacy import grid_readiness

    def refuse(*a):
        raise grid_readiness.RampUnreadable("no")

    monkeypatch.setattr(grid_readiness, "ramp_in", refuse)
    row = ran.load()
    assert (row["status"], row["freshness"]) == ("done", "unknown")
    assert row["verdict"] == {"state": "not_decided", "line": L.CANT_COMPARE}


def test_a_goal_changed_while_the_profile_runs_makes_it_out_of_date(ran):
    limits = study_chain.stage_limits(ran.folder, L.STAGE)
    limits[L.RAMP] = {**limits[L.RAMP], "value": 123.0}
    L.write(ran.folder, ran.manifest()["digest"], limits, defaults=True)
    row = ran.load()
    assert row["status"] == "out_of_date"
    assert row["stale_because"] == [f"basis:{L.RAMP}"]


def test_a_run_nobody_can_compare_is_not_called_current(ran, monkeypatch):
    evaluate = R.evaluate
    assert ran.load()["freshness"] == "fresh"
    monkeypatch.setattr(R, "evaluate", lambda *a, **k: evaluate(*a, **{**k, "load": None}))  # fmt: skip
    assert (ran.load()["status"], ran.load()["freshness"]) == ("done", "unknown")


def test_a_saved_copy_asks_for_the_run(ran):
    """Save As leaves the run's files behind."""
    assert ran.client.post("/api/projects/dc", params={"force": True}).status_code == 200  # fmt: skip
    assert ran.load()["status"] == "done"
    r = ran.client.post("/api/projects/copy", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    said = ran.client.get("/api/projects/copy/study-chain").json()
    row = next(s for s in said["stages"] if s["stage"] == "load")
    assert (row["status"], row["stale_because"]) == ("out_of_date", [R.LOAD_GONE_CODE])
    assert "verdict" not in row and row["next_run"]["text"] == marking.PROFILE_AGAIN


def test_a_busy_network_leaves_the_stage_done_but_not_decided(ran):
    state = study_chain.chain_state(ran.folder, study_chain.NetworkProbe())
    row = next(s for s in state["stages"] if s["stage"] == "load")
    assert (row["status"], row["freshness"]) == ("done", "unknown")
    assert row["verdict"] == {"state": "not_decided", "line": L.CANT_COMPARE}


def test_a_stage_before_it_that_is_open_asks_for_both():
    rows = {
        "stage": "load",
        "status": "out_of_date",
        "stale_because": ["upstream:inputs:out_of_date"],
    }
    mark = {"where": marking.HERE, "by": [marking.LOAD_PROFILE]}
    assert marking.next_run(rows, mark) == {
        "runs": ["optimisation", "load_profile"],
        "text": marking.SOLVE_THEN_PROFILE,
    }


# ── what goes wrong ─────────────────────────────────────────────────────────


def _raise(error):
    def fail(*a, **k):
        raise error

    return fail


@pytest.mark.parametrize(
    "error, status, reason",
    [
        (RUN.Unbuildable("x"), 422, L.NOT_BUILT),
        (OSError("x"), 500, L.NOT_STORED),
    ],
)
def test_a_run_that_failed_is_said(ran, monkeypatch, error, status, reason):
    monkeypatch.setattr(RUN, "generate_and_store", _raise(error))
    ran.generate(status)
    row = ran.load()
    assert row["status"] == "failed" and row["attempt"]["reason"] == reason
    assert row["state"] is None and row["next_run"]["runs"] == ["load_profile"]


def test_a_record_that_cannot_be_written_does_not_fail_the_run(ran, monkeypatch):
    monkeypatch.setattr(study_chain, "record_stage", _raise(OSError("full")))
    assert ran.generate()["digest"]
    row = ran.load()
    assert (row["status"], row["state"]) == ("failed", "Not finished")
    assert row["covers"] == L.NOT_RECORDED


def test_neither_written_the_run_still_answers(ran, monkeypatch):
    monkeypatch.setattr(study_chain, "record_stage", _raise(OSError("full")))
    monkeypatch.setattr(study_chain, "mark_attempt", _raise(OSError("full")))
    assert ran.generate()["digest"]


def test_limits_that_cannot_be_read_leave_no_record(ran, monkeypatch):
    monkeypatch.setattr(study_chain, "stage_limits", _raise(ValueError("x")))
    ran.generate()
    assert ran.load()["covers"] == L.NOT_RECORDED


def test_a_scenario_copy_keeps_its_own_stages(dc):
    project_meta.update_key(dc.folder, B.OVERRIDES_KEY, lambda _: {"a": 1})
    dc.generate()
    L.failed(dc.folder, L.NOT_BUILT)
    assert "load" not in study_chain.stored_records(dc.folder)
    assert dc.load()["attempt"] is None


def test_a_project_that_may_be_a_copy_is_not_marked(ran, monkeypatch):
    monkeypatch.setattr(project_meta, "read_key_checked", lambda *a: (None, "broken"))
    L.failed(ran.folder, L.NOT_BUILT)
    monkeypatch.undo()
    assert ran.load()["attempt"] is None


def test_a_run_that_is_not_the_stored_one_is_not_recorded(ran):
    L.write(ran.folder, "x", study_chain.stage_limits(ran.folder, "load"), defaults=True)  # fmt: skip
    assert ran.load()["covers"] == L.NOT_RECORDED


def test_a_scenario_copy_does_not_ask_for_a_run_that_cannot_mark_it(dc):
    project_meta.update_key(dc.folder, B.OVERRIDES_KEY, lambda _: {"a": 1})
    row = dc.load()
    assert row["marking"]["where"] == marking.NOT_YET and row["next_run"] is None


def test_a_run_that_breaks_off_is_said(ran, monkeypatch):
    monkeypatch.setattr(RUN, "generate_and_store", _raise(ValueError("x")))
    with pytest.raises(ValueError):
        ran.generate(500)
    row = ran.load()
    assert row["status"] == "failed" and row["attempt"]["reason"] == L.NOT_FINISHED


def test_a_deleted_project_is_not_brought_back(ran):
    digest = ran.manifest()["digest"]
    limits = study_chain.stage_limits(ran.folder, "load")
    meta = project_meta.meta_path(ran.folder)
    meta.unlink()
    L.write(ran.folder, digest, limits, defaults=True)
    assert not meta.exists()


def test_a_project_without_the_set_up_says_why(client, session_ctx):
    r = client.post("/api/projects/from_template/eh_datacenter", params={"name": "dc"})
    assert r.status_code == 200, r.text
    row = Made(client, session_ctx(client)).load()
    assert row["marking"]["where"] == marking.NOT_YET
    assert "this project has none" in row["marking"]["line"]
    assert row["next_run"] is None


# ── the battery ─────────────────────────────────────────────────────────────


def _needs(usable=8.0, nameplate=10.0, power=5.0, source="assumed default") -> dict:
    rows = {"power_mw": power, "energy_mwh": usable, "nameplate_mwh": nameplate}
    return {
        "requirements": [{"id": k, "value": v} for k, v in rows.items()],
        "soc_band": [0.1, 0.9],
        "soc_source": source,
    }


def _size(power, hours) -> L.Size:
    return L.Size(power, hours, power)


@pytest.mark.parametrize(
    "energy, source, state, says",
    [
        (7, "assumed default", "missed", "needs 5 MW and 10 MWh"),
        (7, "settings", "missed", "needs 5 MW and 10 MWh"),
        (9, "assumed default", "not_decided", "from 10 % to 90 %, it needs 10 MWh"),
        (9, "settings", "missed", "needs 5 MW and 10 MWh"),
        (10, "assumed default", "reached", "used from 10 % to 90 % (assumed)"),
        (10, "settings", "reached", "is large enough"),
        (10 - 1e-7, "settings", "reached", "is large enough"),
    ],
)
def test_the_batterys_energy(energy, source, state, says):
    found, line = L.battery(_needs(source=source), "b1", _size(10.0, energy / 10.0))
    assert found == state and says in line and "“b1”" in line
    assert ("assumed" in line) is (source != "settings")


@pytest.mark.parametrize("source", ["assumed default", "settings"])
def test_too_little_power_is_missed_whatever_the_band(source):
    found, line = L.battery(_needs(source=source), "b1", _size(4.0, 10.0))
    assert found == "missed" and "needs 5 MW and 10 MWh" in line


def test_a_battery_that_is_too_small_says_what_to_do(ran):
    entered = L.battery(_needs(), "b1", _size(1.0, 1.0))[1]
    assert L.ENLARGE in entered and L.SMOOTH_LESS in entered
    ran.size(p_nom_extendable=False, p_nom=0.5)
    assert L.ENLARGE in ran.load()["verdict"]["line"]
    chosen = L.battery(_needs(), "b1", _size(1.0, 1.0), optimised=True)[1]
    assert chosen.endswith(L.RAISE) and L.ENLARGE not in chosen


def test_zero_is_a_size_and_a_need():
    assert L.battery(_needs(), "b1", _size(0.0, 4.0))[0] == "missed"
    assert L.battery(_needs(0.0, 0.0, 0.0), "b1", _size(1.0, 1.0))[0] == "reached"


def test_a_battery_that_is_switched_off_does_not_count(ran):
    unit = ran.unit
    ran.size(active=False)
    assert ran.load()["status"] == "out_of_date" and "verdict" not in ran.load()
    assert ran.unit not in (unit, None)  # the template's next smoothing battery
    ran.n.storage_units["active"] = False
    assert ran.unit is None and ran.load()["status"] == "out_of_date"


@pytest.mark.parametrize("limit", [{"p_max_pu": 0.05}, {"p_min_pu": 0.0}])
@pytest.mark.parametrize("in_one_hour", [False, True])
def test_only_the_power_it_can_use_in_every_hour_counts(ran, limit, in_one_hour):
    n, unit = ran.n, ran.unit
    ran.size(p_nom_extendable=False)
    assert ran.load()["verdict"]["state"] == "reached"
    ((attr, value),) = limit.items()
    if in_one_hour:
        series = pd.Series(float(n.storage_units.at[unit, attr]), index=n.snapshots)
        series.iloc[5] = value
        n.storage_units_t[attr][unit] = series
    else:
        ran.size(**limit)
    said = ran.load()["verdict"]
    assert said["state"] == "missed" and L.LET_IT_WORK in said["line"]
    assert f"only {40 * value:g} MW of it can be used in every hour" in said["line"]


def test_too_little_usable_power_is_missed_whatever_the_band():
    size = L.Size(10.0, 0.9, 4.0)
    assert L.battery(_needs(), "b1", size._replace(usable=10.0))[0] == "not_decided"
    assert L.battery(_needs(), "b1", size)[0] == "missed"


def test_a_gap_in_what_it_may_use_is_not_large_enough(ran):
    n = ran.n
    series = pd.Series(1.0, index=n.snapshots)
    series.iloc[3] = NAN
    n.storage_units_t["p_max_pu"][ran.unit] = series
    ran.size(p_nom_extendable=False)
    assert ran.load()["verdict"]["state"] == "not_decided"


def _in_steps(ran, first, second, **unit) -> list:
    """The battery with ``first`` and then ``second`` times 40 MW more, in 2030 and 2035."""
    n = ran.n
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots[:24]], names=["period", "timestep"]))  # fmt: skip
    ran.size(p_nom_extendable=True, p_nom_opt=40.0 * (first + second), **unit)
    steps = [{"build_year": 2030 + 5 * i, "p_nom_opt": 40.0 * s, "lifetime": 100.0} for i, s in enumerate((first, second))]  # fmt: skip
    n.meta["vintage_results"] = {"StorageUnit": {ran.unit: {"capacity_field": "p_nom", "initial_capacity": 0.0, "periods": steps}}}  # fmt: skip
    return L._sizes(n, ran.unit, "p_nom_opt")


@pytest.mark.parametrize(
    "steps, state",
    [((0.25, 0.8), "not_decided"), ((1.0, 0.1), "reached"), ((0.1, 0.1), "missed")],
)
def test_a_battery_built_in_steps_is_judged_in_every_period(ran, steps, state):
    sizes = _in_steps(ran, *steps)
    assert [s.period for s in sizes] == [2030, 2035]
    assert sizes[0].power == pytest.approx(40 * steps[0])
    assert sizes[1].power == pytest.approx(40 * sum(steps))
    found, line = L.in_every_period(ran.manifest(), "b1", sizes)
    assert found == state
    if state == "not_decided":
        assert (
            "In 2030: " in line and "has 10 MW" in line and "the load of 2030" in line
        )


def test_a_battery_is_judged_on_the_hours_of_each_period(ran):
    n, unit = ran.n, ran.unit
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots[:24]], names=["period", "timestep"]))  # fmt: skip
    series = pd.Series(1.0, index=n.snapshots)
    series.loc[2035] = 0.1
    n.storage_units_t["p_max_pu"][unit] = series
    ran.size(build_year=2030, lifetime=20.0)
    assert [s.usable for s in L._sizes(n, unit, "p_nom")] == pytest.approx([40.0, 4.0])


def test_a_battery_that_is_built_later_has_nothing_before(ran):
    n = ran.n
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots[:24]], names=["period", "timestep"]))  # fmt: skip
    ran.size(build_year=2035, lifetime=20.0)
    sizes = L._sizes(n, ran.unit, "p_nom")
    assert [s.power for s in sizes] == [0.0, 40.0]
    found, line = L.in_every_period(ran.manifest(), "b1", sizes)
    assert found == "not_decided" and "not in service in 2030" in line
    assert "build year and lifetime" in line and L.ENLARGE not in line


def test_a_shaft_oscillation_limit_kept_in_a_part_of_the_plan_is_open():
    found = L.torsional(_bands(_row("pass_shaped")), 9.0, least=5.0)
    assert _worst(found) == "not_decided" and "a part of the plan: 5 MW" in str(found)
    assert _worst(L.torsional(_bands(_row("pass_shaped")), 9.0, least=7.0)) == "reached"


def test_the_schedule_and_the_verdict_agree_on_the_size(ran):
    """One comparison: what the app refuses to apply is never "large enough"."""
    m = ran.manifest(ran.in_horizon)
    need = {r["id"]: r["value"] for r in m["requirements"]}
    hours = need["nameplate_mwh"] / need["power_mw"]
    for share, enough in ((1.0, True), (1 - 1e-12, True), (0.99, False)):
        ran.size(p_nom_extendable=False, p_nom=need["power_mw"] * share, max_hours=hours)  # fmt: skip
        assert (ran.load()["verdict"]["state"] == "reached") is enough
        if enough:
            S.apply_schedule(ran.n, ran.unit, m)
        else:
            with pytest.raises(S.LoadSmoothingError):
                S.apply_schedule(ran.n, ran.unit, m)


def test_a_size_from_the_optimisation_counts_only_while_it_is_current(ran, monkeypatch):
    from services import workflow_tools

    ran.size(p_nom_extendable=True, p_nom=500.0, p_nom_opt=40.0, max_hours=1.0)
    row = ran.load()
    assert row["verdict"]["state"] == "not_decided"
    assert row["verdict"]["line"] == L.NO_SIZE.format(ran.unit)
    assert row["state"] == "Done, goal not decided"
    current = {"results_current": True}
    monkeypatch.setattr(workflow_tools, "solve_freshness", lambda ctx: current)
    assert "has 40 MW" in ran.load()["verdict"]["line"]
    assert ran.load()["verdict"]["state"] == "reached"
    ran.size(p_nom_opt=1.0)
    assert ran.load()["verdict"]["state"] == "missed"
    assert ran.load()["state"] == "Done, goal missed"


def _island(dc, held) -> None:
    (dc.folder / "island_config.json").write_text(json.dumps(held))


@pytest.mark.parametrize(
    "held, bridges",
    [
        ({"units": {"UNIT": {"kind": "ups"}}}, True),
        ({"requirements": {"ride_through_storage": ["UNIT"]}}, True),
        ({"units": {"UNIT": {"kind": "bess"}, "other": {"kind": "ups"}}}, False),
        ({"units": {}, "requirements": {}}, False),
        ({}, False),
        ({"units": []}, True),
        ({"requirements": {"ride_through_storage": 3}}, True),
        ([], True),
    ],
)
def test_a_battery_that_also_bridges_an_outage_says_what_is_not_checked(
    ran, held, bridges
):
    _island(ran, json.loads(json.dumps(held).replace("UNIT", ran.unit)))
    said = ran.load()["verdict"]
    assert said["state"] == "reached"
    assert (L.BRIDGES in said["line"]) is bridges


def test_without_island_data_no_battery_bridges(ran):
    (ran.folder / "island_config.json").unlink()
    assert L.BRIDGES not in ran.load()["verdict"]["line"]


def test_the_templates_ups_battery_does_not_stop_at_large_enough(ran):
    assert ran.unit == "ups_battery"
    assert L.BRIDGES in ran.load()["covers"]
    ran.size(p_nom=1.0)
    assert L.BRIDGES not in ran.load()["covers"]


@pytest.mark.parametrize("size", [{"p_nom": NAN}, {"max_hours": NAN}, {"p_nom": -9.0}, {"p_nom": float("inf")}])  # fmt: skip
def test_a_size_that_is_not_a_number_is_never_large_enough(ran, size):
    ran.size(**size)
    said = ran.load()["verdict"]
    assert said["state"] == "not_decided" and "not a number" in said["line"]


def test_the_whole_battery_is_a_range():
    held = {"soc_source": "entered"}
    assert L._band({**held, "soc_band": [0, 1]}) == ("from 0 % to 100 %", False)
    for band in ([0.5, 0.5], [False, 1], [0, True]):
        with pytest.raises(ValueError):
            L._band({**held, "soc_band": band})


@pytest.mark.parametrize("band", [[NAN, NAN], [0.9, 0.1], [0.1, 2], ["a", "b"]])
def test_a_range_that_is_none_is_not_used(ran, band):
    ran.manifest(lambda held: held.update(soc_band=band))
    assert ran.load().get("verdict", {}).get("state") != "reached"


def test_a_window_name_no_file_can_have_reads_as_gone(ran):
    path = ran.folder / "dc_hires" / "manifest.json"
    held = json.loads(path.read_text())
    held["windows"][0]["file"] = "x" * 400
    path.write_text(json.dumps(held))
    assert R.LOAD_GONE_CODE in ran.load()["stale_because"]


def test_the_dynamics_playback_reads_the_same_stage(ran):
    from services import emt_playback

    said = emt_playback._chain_record(ran.folder, ran.ctx)
    assert "load" not in said.get("later", {}), said


# ── the torsional limits ────────────────────────────────────────────────────


def _row(state, **over) -> dict:
    return {
        "state": state,
        "machine": "gt1",
        "mode_hz": 20.0,
        "f_lo_hz": 19.0,
        "f_hi_hz": 21.0,
        "limit_mw": 1.0,
        "assumed": [],
        "reason": "because of this.",
        **over,
    }


def _bands(*rows, floor=6.0) -> dict:
    return {"state": "current", "digest": "d", "rows": list(rows), "power_floor_mw": floor}  # fmt: skip


def _worst(found) -> str | None:
    states = [s for s, _ in found]
    return next((s for s in L._WORST_FIRST if s in states), None)


@pytest.mark.parametrize(
    "found, power, state, says",
    [
        (None, 9.0, None, ""),
        (
            {"state": "not_evaluated", "reason": "no run"},
            9.0,
            "not_decided",
            "not checked: no run",
        ),
        (_bands(_row("pass")), 9.0, "reached", "gt1 at 20 Hz (19 to 21 Hz)"),
        (_bands(_row("pass", limit_mw=None)), 9.0, "reached", "because of this"),
        (_bands(_row("pass_shaped")), 9.0, "reached", "at least 6 MW"),
        (_bands(_row("pass_shaped")), 5.0, "missed", "at least 6 MW"),
        (_bands(_row("pass_shaped")), None, "not_decided", "at least 6 MW"),
        (_bands(_row("emt")), 9.0, "not_decided", "EMT study"),
        (_bands(_row("not_evaluated")), 9.0, "not_decided", "because of this"),
        (_bands(_row("something new")), 9.0, "not_decided", "because of this"),
        (_bands(_row("fail"), _row("emt", machine="gt2")), 9.0, "missed", "gt2"),
        (
            _bands(_row("pass", assumed=["eps"])),
            9.0,
            "reached",
            "assumed values: oscillation tolerance",
        ),
    ],
)
def test_the_torsional_limits(found, power, state, says):
    answer = L.torsional(found, power)
    assert _worst(answer) == state
    assert says in " ".join(line for _, line in answer)


def test_a_missed_shaft_oscillation_limit_says_what_to_do():
    from services.solver.load_smoothing import NOT_SHAPED, STILL_ABOVE

    def line(row, **more) -> str:
        return " ".join(text for _, text in L.torsional(_bands(row), 5.0, **more))

    assert "Add battery power or smooth" in line(_row("fail", reason=STILL_ABOVE))
    unshaped = line(_row("fail", reason=NOT_SHAPED))
    assert L.SHAPE in unshaped and "Add battery power" not in unshaped
    card = REPO / "frontend/src/pages/hubDesign/loadSmoothingWords.ts"
    assert L.SHAPE.split("“")[1].split("”")[0] in card.read_text()
    short = line(_row("pass_shaped"))
    assert "the battery has 5 MW" in short and short.endswith(L.ENLARGE)
    assert line(_row("pass_shaped"), optimised=True).endswith(L.RAISE)


@pytest.mark.parametrize("whole, step", [(40.0, L.LET_IT_WORK), (4.0, L.ENLARGE)])
def test_both_sentences_give_the_same_size_and_step(whole, step):
    battery = L.battery(_needs(), "b1", L.Size(whole, 4.0, 2.0))[1]
    found = L.torsional(_bands(_row("pass_shaped")), 2.0, whole=whole)
    limits = " ".join(line for _, line in found)
    for line in (battery, limits):
        assert f"has {whole:g} MW (only 2 MW of it can be used in every hour)" in line
        assert step in line


def test_a_size_that_is_no_number_misses_no_shaft_oscillation_limit(ran, monkeypatch):
    monkeypatch.setattr(S, "_torsional", lambda *a: _bands(_row("pass_shaped")))
    monkeypatch.setattr(
        "services.solver.torsional_bands.read_judged", lambda d: ([{}], None)
    )
    ran.size(p_nom_extendable=False, p_nom=NAN)
    said = ran.load()["verdict"]
    assert said["state"] == "not_decided" and "nan" not in said["line"]
    assert "at least 6 MW" in said["line"]


@pytest.mark.parametrize(
    "in_2030, in_2035, says",
    [
        ((40.0, 40.0), (40.0, 5.0), "less in a part of the plan: 5 MW"),
        ((40.0, 2.0), (20.0, 4.0), "the battery has 20 MW (only 4 MW of it"),
    ],
    ids=["one period too small", "the period that can use the most"],
)
def test_the_limits_are_judged_on_the_plans_periods(
    ran, monkeypatch, in_2030, in_2035, says
):
    monkeypatch.setattr(S, "_torsional", lambda *a: _bands(_row("pass_shaped")))
    monkeypatch.setattr(
        "services.solver.torsional_bands.read_judged", lambda d: ([{}], None)
    )
    sizes = [
        L.Size(power, 4.0, usable, year)
        for year, (power, usable) in ((2030, in_2030), (2035, in_2035))
    ]
    monkeypatch.setattr(L, "_sizes", lambda *a: sizes)
    ran.size(p_nom_extendable=False)
    assert says in ran.load()["verdict"]["line"]


def test_the_assumed_inputs_are_named_as_on_the_card():
    from services.solver.torsional_bands import ASSUMED_INPUTS

    card = REPO / "frontend/src/pages/hubDesign/loadSmoothingWords.ts"
    line = next(x for x in card.read_text().splitlines() if "ASSUMED_WORDS:" in x)
    assert set(L._ASSUMED_WORDS) == set(ASSUMED_INPUTS)
    for key, words in L._ASSUMED_WORDS.items():
        assert f"{key}: '{words}'" in line


def test_the_page_and_the_report_give_the_same_causes():
    page = (REPO / "frontend/src/components/studyChain/stageChain.tsx").read_text()
    for code in (R.LOAD_CODE, R.LOAD_GONE_CODE):
        assert f"'{code}') return '{chapters._because_words(code, {})}'" in page
    said = chapters._because_words("upstream:load:not_applicable", {"load": "X"})
    before, after = said.split("“X”")
    assert before in page and after in page


def test_bands_the_run_holds_no_figure_for_are_not_checked(ran, monkeypatch):
    from services.solver import torsional_bands

    monkeypatch.setattr(torsional_bands, "read_judged", lambda d: ([{}], None))
    monkeypatch.setattr(S, "current_run", lambda *a, manifests, **k: manifests[0])
    ran.manifest(lambda held: held.update(torsional=[]))
    said = ran.load()["verdict"]
    assert said["state"] == "not_decided" and L.NO_FIGURE.rstrip(".") in said["line"]


def test_bands_the_run_judged_are_answered(ran, monkeypatch):
    from services.solver import torsional_bands

    monkeypatch.setattr(torsional_bands, "read_judged", lambda d: ([{}], None))
    monkeypatch.setattr(S, "current_run", lambda *a, manifests, **k: manifests[0])
    monkeypatch.setattr(S, "_rows_readable", lambda rows: True)
    ran.manifest(lambda held: held.update(torsional=[_row("pass")]))
    line = ran.load()["verdict"]["line"]
    assert "gt1 at 20 Hz" in line and L.NO_FIGURE.rstrip(".") not in line


def test_a_band_with_no_limit_is_not_called_within_it():
    text = str(L.torsional(_bands(_row("pass", limit_mw=None)), 9.0))
    assert "ithin the shaft-oscillation limit" not in text


@pytest.mark.parametrize("gap", [{"machine": ""}, {"mode_hz": 0}, {"mode_hz": None}])
def test_a_band_without_a_name_is_named_by_its_range(gap):
    text = str(L.torsional(_bands(_row("emt", **gap)), 9.0))
    assert "19 to 21 Hz" in text and "None" not in text and " at " not in text


@pytest.mark.parametrize("p_nom, state", [(40.0, "not_decided"), (0.5, "missed")])
def test_a_grid_study_whose_screen_failed_is_not_one_without_limits(ran, p_nom, state):
    from services import campus_electrical_service as ce
    from services.solver import torsional_bands as TB

    ran.size(p_nom_extendable=False, p_nom=p_nom)
    folder = TB.meta_path(ran.folder).parent
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ce.SSTI_SCREENS_ERROR).write_text('{"error": "x"}')
    said = ran.load()["verdict"]
    assert (
        said["state"] == state
        and "could not be worked out in the grid study" in said["line"]
    )


def test_bands_that_came_after_the_run_ask_for_it_again(ran, monkeypatch):
    from services.solver import torsional_bands

    monkeypatch.setattr(
        torsional_bands, "read_judged", lambda d: ([], "they cannot be read")
    )
    row = ran.load()
    assert row["verdict"]["state"] == "not_decided"
    assert "they cannot be read" in row["verdict"]["line"]


# ── stored values the app cannot read, and every reader ─────────────────────

ODD = [None, "x", True, -1, float("nan"), float("inf"), 10**400, [], {}, [[1]]]


@pytest.mark.parametrize("key", ["requirements", "soc_band", "soc_source", "value"])
def test_a_stored_value_it_cannot_read_is_never_a_reached_goal(ran, key):
    path = ran.folder / "dc_hires" / "smoothing" / "manifest.json"
    whole = path.read_text()

    def change(held):
        if key != "value":
            held[key] = odd
            return
        for row in held["requirements"]:
            row["value"] = odd

    for odd in ODD:
        path.write_text(whole)
        ran.manifest(change)
        row = ran.load()
        if (key, odd) != ("soc_source", "x"):  # any text names a source
            assert row.get("verdict", {}).get("state") != "reached", odd


def test_a_record_it_cannot_read_opens_the_page(ran):
    path = project_meta.meta_path(ran.folder)
    held = json.loads(path.read_text())
    for odd in ODD:
        held[study_chain.META_KEY]["records"]["load"]["inputs"][R.LOAD_PINS] = odd
        path.write_text(json.dumps(held))
        assert ran.load()["status"] != "done", odd


def test_every_reader_says_the_same(ran):
    said = ran.said()
    row = next(s for s in said["stages"] if s["stage"] == "load")
    assert row["covers"].startswith(row["verdict"]["line"])
    noted = chapters.study_stages_payload(said)["stages"][1]
    assert noted["note"] == " ".join(row["covers"].splitlines())
    ran.size(p_nom_extendable=True)
    flow = ran.client.get("/api/projects/dc/flow").json()
    said = ran.load()
    items = {i["code"]: i for s in flow["sections"] for i in s["items"]}
    assert said["state"] == "Done, goal not decided"
    assert "done, goal not decided" in items["study_chain_load"]["message"]


def test_the_words_of_an_out_of_date_run_are_the_reports(ran):
    shutil.rmtree(ran.folder / "dc_hires")
    noted = chapters.study_stages_payload(ran.said())["stages"][1]["note"]
    assert "not in this copy of the project" in noted
    assert noted.endswith(marking.PROFILE_AGAIN)


def test_the_poll_does_not_hash_the_network_for_this_stage(ran, monkeypatch):
    from services.provenance_graph import runs

    monkeypatch.setattr(runs, "settled_digest_set", _raise(AssertionError("hashed")))
    row = ran.load()
    assert (row["status"], row["freshness"]) == ("done", "fresh")


def test_only_the_load_stage_names_a_run():
    inputs = {"network": "f", "upstream": {}, "ledger": {}, R.LOAD_PINS: {"digest": "d"}}  # fmt: skip
    raw = {"stage": "ram", "status": "done", "ran_at": "2026-01-01T00:00:00+00:00", "inputs": inputs}  # fmt: skip
    with pytest.raises(R.StageRecordError):
        R.validate(raw)
    raw["stage"], inputs["network"] = "load", None
    assert R.validate(raw)["inputs"][R.LOAD_PINS] == {"digest": "d"}
    del inputs[R.LOAD_PINS]
    with pytest.raises(R.StageRecordError):
        R.validate(raw)
