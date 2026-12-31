"""
I7 of the campus island plan: the frequency cuts, previewed and applied
(owner Q6: manual, with a preview; QA: one click runs the loop).

- ``get_cuts(project)``: the cuts the last campus run proposes
  (``campus_freq_cuts.csv``, gridspine), each feasible seamless one with its
  primal estimate; the applied cuts; the trials; the limit the panel states.
- ``apply_loop``: apply the proposed cuts, re-solve the hub, rerun the campus
  study, and again with the cuts the rerun proposes, until nothing fails,
  nothing more can be cut, or N = 3 trials. Every trial is kept.
- ``remove_cut`` / ``clear_cuts``: the user takes cuts back.

The solve and the rerun are injected here, so the loop is held to hand
cases; the real ones are the solve queue and the campus Run.
"""
import json
import sys
import threading
from pathlib import Path

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from gridspine.drivers import campus_study as D
from gridspine.static import frequency as F
from services import project_registry
from services.solver import held_reserves
from services.solver.island import SETTLED_RULE
from tests.test_campus_island_service import _config, project, user_and_db  # noqa: F401


NO_CUT_PROPOSED = ("no new cut is proposed for what still fails. Change the site's units or the campus file, then run the campus "
                "study again.")
NOTHING = "Nothing to apply: the last campus run proposes no new cut that the hub solve can take"


def _row(kind="inertia", required=25.0, current=12.5, hour=0, period=2030, scenario="seamless", event="E1",
         feasible=True, note=""):
    return {"period": period, "hour": hour, "scenario": scenario, "event": event, "kind": kind,
            "required": required if feasible else float("inf"), "current": current,
            "delta": (required - current) if feasible else float("inf"),
            "unit": {"inertia": "MW·s", "droop_gain": "MW/Hz"}.get(kind, "MW"),
            "binding": "transition RoCoF", "derivation": "rocof: f0·ΔP/RoCoF_max",
            "heuristic": kind != "droop_gain", "feasible": feasible, "note": note,
            "outcome": "cut" if feasible else "not_fixable"}


def _event(event="E1", hour=0, period=2030, scenario="seamless", ok=False, i_max_pu=None):
    return {"period": period, "hour": hour, "scenario": scenario, "event": event, "ok": ok, "i_max_pu": i_max_pu,
            "block": 1 if event == "E4" else None, "pickup_complete": True if event == "E4" else None}


def _propose(project, rows, events=None, bridge=(), planned=(), losses=(), tie_open=(), ups=(),  # noqa: F811
             blocks=(5.0,), fill=True, left_out=0, reserve_short=()):
    """A campus run's cuts with the frequency tables they come from, as the
    driver writes them: each cut has its failing event, an event that passes
    is always there, and (``fill``) every hour has a result in every
    scenario studied. ``blocks``: the pickup blocks of the campus file the
    run used; ``left_out``: how many hours the summary says it could not judge;
    ``reserve_short``: what the plan held too little of (E3-10)."""
    run = ce.campus_dir(project) / "run"
    run.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=list(cic.CUT_COLUMNS)).to_csv(run / cic.FREQ_CUTS_CSV, index=False)
    if events is None:
        events = [_event("E2", hour=9, ok=True)]
    given = {(e["period"], e["hour"], e["scenario"], e["event"]) for e in events if "binding" in e}
    events = [*events, *(_event(r["event"], r["hour"], r["period"], r["scenario"]) for r in rows
                         if (r["period"], r["hour"], r["scenario"], r["event"]) not in given)]
    bridge = [{"period": 2030, "scenario": "ups_bridged", "unit": "UPS1", "kind": "ups", "e_mwh": 1.0, **b} for b in bridge]
    planned = [{"period": 2030, "scenario": "planned", **r} for r in planned]
    losses = [{"period": 2030, **r} for r in losses]
    ups = [{"period": 2030, "scenario": "seamless", "event": "E2", "ups": "UPS1", **r} for r in ups]
    judged = [*events, *bridge, *planned]
    scenarios = {r["scenario"] for r in judged} | (set() if judged else {"seamless"})
    hours = sorted({(r["period"], r["hour"]) for r in (*judged, *losses)})
    for period, hour in hours if fill else ():
        for scenario in sorted(scenarios - {"planned"}):
            event = "E4" if scenario == "ups_bridged" else "E1"
            if not any((r["period"], r["hour"], r["scenario"], r["event"]) == (period, hour, scenario, event) for r in events):
                events.append(_event(event, hour, period, scenario, ok=True))
        if "planned" in scenarios and (period, hour) not in {(r["period"], r["hour"]) for r in planned}:
            planned.append({"period": period, "hour": hour, "scenario": "planned", "feasible": True})
        if (period, hour) not in {(r["period"], r["hour"]) for r in losses}:
            losses.append({"period": period, "hour": hour, "i4_viable": True})
    pcc = [{"period": p, "hour": h, "tie_open": h in tie_open} for p, h in hours]
    for name, table, columns in ((D.FREQ_EVENTS_CSV, events, F.EVENT_COLUMNS),
                                 (D.FREQ_BRIDGE_CSV, bridge, F.BRIDGE_COLUMNS),
                                 (D.FREQ_PLANNED_CSV, planned, F.PLANNED_COLUMNS),
                                 (D.FREQ_LOSSES_CSV, losses, F.LOSSES_COLUMNS),
                                 (D.FREQ_UPS_CSV, ups, F.UPS_COLUMNS),
                                 (D.PCC_CSV, pcc, ("period", "hour", "tie_open"))):
        pd.DataFrame(table, columns=list(columns)).to_csv(run / name, index=False)
    (run / D.FREQ_SUMMARY_JSON).write_text(json.dumps({
        "scenarios": sorted(scenarios), "island_hours": hours[:1], "running_rule": F.RUNNING_RULE, "event_rule": F.EVENT_RULE,
        "hours_rule": F.every_hour.HOURS_RULE, ce.PLAN_RULE_KEY: SETTLED_RULE,
        "hours_judged": len(hours) - left_out, "hours_total": len(hours), "reserve_short": list(reserve_short)}))
    (run / D.CAMPUS_YAML).write_text(json.dumps({"campus": {"island": {      # JSON is YAML
        "pickup_blocks": {"value": list(blocks), "source": "template"}}}}))
    (run / held_reserves.RUN_FILE).write_text(json.dumps({"state": held_reserves.HELD}))


@pytest.fixture
def saved(project):  # noqa: F811
    ce.save_island(project, _config())
    return project


class Script:
    """The injected solve and rerun: each rerun proposes the next scripted
    cuts; each solve returns the next objective."""

    def __init__(self, project, proposals, objectives=None):
        self.project, self.proposals = project, list(proposals)
        self.objectives = list(objectives or [1000.0 * (i + 1) for i in range(len(self.proposals))])
        self.calls = []

    def solve(self, project):
        self.calls.append(("solve", json.loads((project_registry.project_dir(project)
                                                / cic.CUTS_FILE).read_text())["cuts"]))
        return self.objectives.pop(0)

    def rerun(self, project):
        self.calls.append(("rerun",))
        _propose(project, self.proposals.pop(0))


def _loop(project, script, stop=None):
    return cic.apply_loop(project, solve=script.solve, rerun=script.rerun,
                          stop_event=stop or threading.Event())


# ── the preview ─────────────────────────────────────────────────────────────


def test_without_a_run_there_is_nothing_proposed_and_the_limit_is_stated(saved):
    out = cic.get_cuts(saved)
    assert out["proposed"] == [] and out["applied"] == [] and out["trials"] == []
    assert out["limit"] == (
        "There are no cuts for a lack of stored energy, a UPS that runs empty, a start from a dead bus or planned "
        "islanding: a cut is made only for the moment the grid opens, a load step, a unit trip or a loss of PV.")
    assert out["max_trials"] == 3


def test_a_proposed_cut_carries_its_primal_estimate(saved):
    """The hand hub: the extendable GFM BESS at 100/MW gives 1.25 MW·s per
    MW, so 25 − 12.5 MW·s is 10 MW = 1000; the fixed genset is no candidate."""
    _propose(saved, [_row()])
    (cut,) = cic.get_cuts(saved)["proposed"]
    assert cut["candidate"] == "bess"
    assert cut["estimate"] == pytest.approx(1000.0)
    assert cut["label"].startswith("estimate")


def test_a_purchase_cost_is_spread_with_the_projects_own_rate_and_life(saved):
    nc = ce._network(saved)
    n = ce.cs.load_solved_network(nc)
    n.storage_units.loc["bess", ["capital_cost", "overnight_cost"]] = [0.0, 1000.0]
    n.export_to_netcdf(nc)
    (project_registry.project_dir(saved) / ce.SOLVER_CONFIG_FILE).write_text(
        json.dumps({"discount_rate": 0.0, "default_lifetime": 10}))
    _propose(saved, [_row()])
    (cut,) = cic.get_cuts(saved)["proposed"]
    assert (cut["candidate"], cut["estimate_note"]) == ("bess", "")
    assert cut["estimate"] == pytest.approx(10.0 * 1000.0 / 10)


def test_a_cut_that_cannot_be_applied_is_shown_without_an_estimate(saved):
    _propose(saved, [_row(feasible=False, note="collapse: no grid-forming unit"),
                     _row(scenario="planned", hour=1)])
    infeasible, planned = cic.get_cuts(saved)["proposed"]
    assert infeasible["estimate"] is None and infeasible["applicable"] is False
    assert "collapse" in infeasible["reason"]
    assert planned["estimate"] is None and planned["applicable"] is False
    assert "seamless" in planned["reason"]


def test_a_cuts_file_off_the_contract_is_refused_by_name(saved):
    run = ce.campus_dir(saved) / "run"
    run.mkdir(parents=True, exist_ok=True)
    (run / cic.FREQ_CUTS_CSV).write_text("period,hour\n0,1\n")
    with pytest.raises(HTTPException) as exc:
        cic.get_cuts(saved)
    assert exc.value.status_code == 422 and cic.FREQ_CUTS_CSV in exc.value.detail


def test_a_cuts_file_of_an_earlier_run_is_read_and_its_cuts_can_be_taken_back(saved):
    """A run from before ``outcome`` has every other column."""
    _propose(saved, [_row()])
    path = ce.campus_dir(saved) / "run" / cic.FREQ_CUTS_CSV
    pd.read_csv(path).drop(columns="outcome").to_csv(path, index=False)
    (cut,) = cic.get_cuts(saved)["proposed"]
    assert cut["applicable"] and cut["outcome"] is None
    for take_back in (lambda: cic.remove_cut(saved, period=2030, hour=0, kind="inertia"), lambda: cic.clear_cuts(saved)):
        (project_registry.project_dir(saved) / cic.CUTS_FILE).write_text(json.dumps(
            {"cuts": [cic._applied(cut)], "trials": []}))
        assert len(cic.get_cuts(saved)["applied"]) == 1
        assert take_back()["applied"] == []
    pd.read_csv(path).drop(columns="note").to_csv(path, index=False)          # lacks more than that
    with pytest.raises(HTTPException) as exc:
        cic.get_cuts(saved)
    assert exc.value.status_code == 422


# ── the loop (owner QA) ─────────────────────────────────────────────────────


def test_a_rerun_without_a_frequency_check_is_no_pass(saved):
    """The campus file lost its island data since: the rerun writes none of the frequency check's files."""
    _propose(saved, [_row()])
    script = Script(saved, proposals=[])
    script.objectives = [2000.0]

    def rerun(project):
        for path in (ce.campus_dir(project) / "run").glob("campus_freq*"):
            path.unlink()

    script.rerun = rerun
    out = _loop(saved, script)
    assert out["trials"][0]["verdict"] == "not judged. This campus run has no frequency check"
    assert out["stopped"] == "this campus run has no frequency check"


def test_a_case_that_fails_once_passes_after_one_cut(saved):
    _propose(saved, [_row()])
    script = Script(saved, proposals=[[]], objectives=[2000.0])
    out = _loop(saved, script)
    assert script.calls[0] == ("solve", [{"period": 2030, "hour": 0, "scenario": "seamless",
                                          "kind": "inertia", "required": 25.0}])
    assert [c[0] for c in script.calls] == ["solve", "rerun"]
    assert out["stopped"] == "all pass"
    (trial,) = out["trials"]
    assert trial["trial"] == 1 and trial["objective"] == 2000.0 and trial["verdict"] == "pass"
    assert [c["kind"] for c in trial["added"]] == ["inertia"]
    assert [c["required"] for c in cic.get_cuts(saved)["applied"]] == [25.0]


def test_the_loop_stops_at_n_trials(saved):
    _propose(saved, [_row(required=20.0)])
    script = Script(saved, proposals=[[_row(required=30.0)], [_row(required=40.0)], [_row(required=50.0)]])
    out = _loop(saved, script)
    assert len(out["trials"]) == 3 and out["stopped"] == "all 3 trials were used"
    assert [t["verdict"] for t in out["trials"]] == ["fails in 1 hour"] * 3
    # the tightest cut per hour and kind is what the solve sees
    assert script.calls[-2] == ("solve", [{"period": 2030, "hour": 0, "scenario": "seamless",
                                           "kind": "inertia", "required": 40.0}])
    assert [c["required"] for c in cic.get_cuts(saved)["applied"]] == [40.0]


def test_the_loop_stops_when_what_still_fails_has_no_cut(saved):
    _propose(saved, [_row()])
    script = Script(saved, proposals=[[_row(feasible=False, note="collapse")]])
    out = _loop(saved, script)
    assert out["stopped"] == NO_CUT_PROPOSED
    assert out["trials"][0]["verdict"] == "fails in 1 hour. No new cut is proposed for: grid opens (E1) at hour 0 of 2030"


class After(Script):
    """One trial, after which the run's tables are the given ones."""

    def __init__(self, project, **tables):
        super().__init__(project, proposals=[[]])
        self.tables = tables

    def rerun(self, project):
        _propose(project, [], **self.tables)


@pytest.mark.parametrize("tables, named", [
    ({"events": [_event("E4", hour=5, scenario="ups_bridged")]}, "start from a dead bus (E4) at hour 5 of 2030"),
    ({"bridge": [{"hour": 5, "ok": False}]}, "stored energy of “UPS1” at hour 5 of 2030"),
    ({"planned": [{"hour": 5, "feasible": False}]}, "planned islanding (E6) at hour 5 of 2030"),
    ({"events": [_event("E6", hour=5, scenario="planned")]}, "planned islanding (E6) at hour 5 of 2030"),
])
def test_a_failure_that_gets_no_cut_is_never_all_pass(saved, tables, named):
    _propose(saved, [_row()])
    out = _loop(saved, After(saved, **tables))
    assert out["stopped"] == NO_CUT_PROPOSED
    assert out["trials"][0]["verdict"] == f"fails in 1 hour. No new cut is proposed for: {named}"


def _after(saved, **tables):
    """The loop's one trial and its end, the rerun having written ``tables``."""
    _propose(saved, [_row()])
    out = _loop(saved, After(saved, **tables))
    (trial,) = out["trials"]
    return trial["verdict"], out["stopped"]


def test_a_lost_import_without_a_cut_fails(saved):
    assert _after(saved, events=[_event("E1", hour=7)]) == (
        "fails in 1 hour. No new cut is proposed for: grid opens (E1) at hour 7 of 2030", NO_CUT_PROPOSED)


def test_the_events_have_the_panels_names():
    """The panel's word map (its ``EVENT_WORDS``) and this module's are one vocabulary."""
    import re
    from pathlib import Path

    from services import campus_island_verdict as civ

    panel = Path(__file__).resolve().parents[2] / "frontend/src/pages/CampusIslandCutsSection.tsx"
    words = dict(re.findall(r"(E[1-6]): '([^']+)'", panel.read_text()))
    assert set(words) == set(civ.EVENT_WORDS)
    for event, label in words.items():
        assert civ.EVENT_WORDS[event].lower() == f"{label.removesuffix(' (islanding)')} ({event})".lower()


def test_without_the_grid_connections_table_a_missing_load_flow_does_not_pass(saved):
    _propose(saved, [_row()])
    script = After(saved, losses=NO_FLOW)
    real = script.rerun
    script.rerun = lambda project: (real(project), (ce.campus_dir(project) / "run" / D.PCC_CSV).unlink()) and None
    out = _loop(saved, script)
    assert out["trials"][0]["verdict"].startswith(
        "not judged. The hourly table of the grid connection is missing or cannot be read")


def test_an_hour_that_fails_twice_is_one_hour(saved):
    verdict, _ = _after(saved, events=[_event("E1", hour=5), _event("E4", hour=5, scenario="ups_bridged")],
                        planned=[{"hour": 5, "feasible": False}])
    assert verdict.startswith("fails in 1 hour. No new cut is proposed for: grid opens (E1) at hour 5 of 2030 · start from")


def test_only_the_failures_without_a_cut_are_named(saved):
    """Hour 0 has a cut that applies, but its unit trip has none; hour 1's has one."""
    _propose(saved, [_row(required=20.0)])
    script = Script(saved, proposals=[[_row(required=30.0), _row("droop_gain", feasible=False, event="E3"),
                                       _row(required=30.0, hour=1)], []])
    out = _loop(saved, script)
    assert out["trials"][0]["verdict"] == "fails in 2 hours. No new cut is proposed for: unit trip (E3) at hour 0 of 2030"
    assert out["stopped"] == "all pass" and len(out["trials"]) == 2


def test_a_pickup_that_never_completes_fails(saved):
    verdict, _ = _after(saved, bridge=[{"hour": 5, "ok": True, "pickup_complete": False}])
    assert verdict == "fails in 1 hour. No new cut is proposed for: start from a dead bus (E4) at hour 5 of 2030"


# ── a start from a dead bus that stops early ─────────────────────────────────


def _blocks(oks, hour=5):
    """E4's rows, one per pickup block it reached."""
    return [{**_event("E4", hour=hour, scenario="ups_bridged", ok=ok), "block": i + 1} for i, ok in enumerate(oks)]


def test_a_dead_bus_start_that_stops_early_fails_though_every_row_it_wrote_passes(saved):
    """The engine stops at the first block that does not settle; without a UPS there is no bridge row to say so."""
    assert _after(saved, events=_blocks([True, True]), blocks=(5.0, 5.0, 5.0)) == (
        "fails in 1 hour. No new cut is proposed for: start from a dead bus (E4) stopped after block 2 of 3 at hour 5 of 2030",
        NO_CUT_PROPOSED)


def test_a_dead_bus_start_through_every_block_passes(saved):
    assert _after(saved, events=_blocks([True, True, True]), blocks=(5.0, 5.0, 5.0)) == ("pass", "all pass")


def test_an_early_stop_is_said_once(saved):
    """The last block it reached fails and the bridge says the pickup never completed: one failure, one wording."""
    verdict, _ = _after(saved, events=_blocks([True, False]), blocks=(5.0, 5.0, 5.0),
                        bridge=[{"hour": 5, "ok": True, "pickup_complete": False}])
    assert verdict == ("fails in 1 hour. No new cut is proposed for: start from a dead bus (E4) stopped after block 2 of 3 "
                       "at hour 5 of 2030")


def test_an_early_stop_does_not_rename_another_failure_of_its_hour(saved):
    verdict, _ = _after(saved, events=[*_blocks([True]), _event("E1", hour=5)], blocks=(5.0, 5.0))
    assert verdict == ("fails in 1 hour. No new cut is proposed for: start from a dead bus (E4) stopped after block 1 of 2 at hour "
                       "5 of 2030 · grid opens (E1) at hour 5 of 2030")


@pytest.mark.parametrize("asked, words", [(2, "pass"), (3, "stopped after block 2 of 3 at hour 5")])
def test_the_blocks_an_hour_reached_are_held_against_those_its_load_takes_not_the_whole_list(saved, asked, words):
    events = [{**e, "blocks": asked} for e in _blocks([True, True])]
    assert words in _after(saved, events=events, blocks=(5.0,) * 9)[0]


def test_an_hour_without_critical_load_is_no_failed_start(saved):
    na = {**_event("E4", hour=5, scenario="ups_bridged", ok=None), "block": None, "pickup_complete": None,
          "binding": F.NO_CRITICAL_LOAD}
    assert _after(saved, events=[na, _event("E1", hour=5, ok=True)], blocks=(5.0, 5.0)) == ("pass", "all pass")


def test_a_load_the_units_left_cannot_carry_is_named_as_that(saved):
    events = [{**e, "blocks": 2, "pickup_complete": False} for e in _blocks([True, False])]
    events[1]["binding"] = f"{F.NOT_CARRIED}: the gensets left carry 10 MW of the 11 MW of critical load"
    assert _after(saved, events=events, blocks=(5.0, 5.0))[0] == (
        "fails in 1 hour. No new cut is proposed for: start from a dead bus (E4), the units left do not carry the critical "
        "load at hour 5 of 2030")


def test_a_ups_that_ends_too_early_says_which_time_it_missed(saved):
    verdict, _ = _after(saved, bridge=[{"hour": 5, "ok": False, "pickup_complete": True, "needed_for": F.NEEDED_START}])
    assert "for the start of the gensets and the pickup at hour 5 of 2030" in verdict


def test_early_stops_at_different_blocks_are_named_apart(saved):
    verdict, _ = _after(saved, events=[*_blocks([True], hour=5), *_blocks([True, True], hour=6)], blocks=(5.0,) * 3)
    assert verdict == ("fails in 2 hours. No new cut is proposed for: start from a dead bus (E4) stopped after block 1 of 3 at hour "
                       "5 of 2030 · start from a dead bus (E4) stopped after block 2 of 3 at hour 6 of 2030")


def test_an_hour_without_a_dead_bus_start_is_not_judged(saved):
    verdict, _ = _after(saved, events=[_event("E1", ok=True), *_blocks([True])], fill=False)
    assert "The UPS-bridged scenario has no result at hour 0 of 2030" in verdict and verdict.startswith("not judged")


@pytest.mark.parametrize("blocks", [(), ("x",)])
def test_pickup_blocks_that_cannot_be_read_are_not_judged(saved, blocks):
    why = "the list of pickup blocks in the run's campus file is missing or cannot be read"
    assert _after(saved, events=_blocks([True]), blocks=blocks) == (f"not judged. {why[0].upper()}{why[1:]}", why)


def test_an_early_stop_is_not_blamed_on_the_ups(saved):
    """No pickup time, so the engine needs the UPS to last for ever and writes its ``ok`` False whatever it holds."""
    verdict, _ = _after(saved, events=_blocks([True, True]), blocks=(5.0, 5.0, 5.0),
                        bridge=[{"hour": 5, "ok": False, "pickup_complete": False, "needed_s": float("inf")}])
    assert verdict == ("fails in 1 hour. No new cut is proposed for: start from a dead bus (E4) stopped after block 2 of 3 "
                       "at hour 5 of 2030")


@pytest.mark.parametrize("ok", [None, False])
def test_a_ups_of_unknown_energy_is_not_judged_in_the_stored_energy_check(saved, ok):
    """gridspine leaves ``ok`` empty for it; a study from before E3-02 holds False."""
    genset = F.Unit("G", "genset", 0.0, 10.0, s_n=12.5, p_max=10.0, r=0.05, h=3.0)
    (row,) = F.e4_ups_bridged([genset], [1.0], [("UPS1", 5.0, float("nan"))]).bridge
    assert row.ok is None
    left = "Stored energy of “UPS1” not judged at hour 5 of 2030 because the energy stored in it is not known"
    assert _after(saved, bridge=[{"hour": 5, "ok": ok, "e_mwh": None}]) == (f"everything judged passes. {left}",) * 2


def test_a_last_block_that_never_settles_fails_without_a_ups(saved):
    events = [{**e, "pickup_complete": False} for e in _blocks([True, True])]
    assert _after(saved, events=events, blocks=(5.0, 5.0)) == (
        "fails in 1 hour. No new cut is proposed for: start from a dead bus (E4) did not settle after its last block at hour 5 of "
        "2030", NO_CUT_PROPOSED)


# ── a run made under an earlier rule ────────────────────────────────────────


RULES = ["running_rule", "event_rule", "hours_rule"]


def _under_an_earlier_rule(project, rule="running_rule"):
    path = ce.campus_dir(project) / "run" / D.FREQ_SUMMARY_JSON
    path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text()).items() if k != rule}))


@pytest.mark.parametrize("rule", RULES)
def test_a_run_of_an_earlier_rule_is_never_a_pass(saved, rule):
    _propose(saved, [_row()])
    script = After(saved)
    real = script.rerun
    script.rerun = lambda project: (real(project), _under_an_earlier_rule(project, rule)) and None
    out = _loop(saved, script)
    why = "n app update changed how the island is checked after this run"
    assert (out["trials"][0]["verdict"], out["stopped"]) == (f"not judged. A{why}", f"a{why}")


@pytest.mark.parametrize("rule", RULES)
def test_the_cuts_of_an_earlier_rule_are_not_applied(saved, rule):
    _propose(saved, [_row()])
    _under_an_earlier_rule(saved, rule)
    with pytest.raises(HTTPException) as exc:
        cic._cuts_to_apply(saved, [])
    assert exc.value.status_code == 422 and exc.value.detail == {
        "error_kind": "campus_cuts_out_of_date",
        "message": "The proposed cuts are out of date: an app update changed how the island is checked after this run. "
                   "Run the campus study again."}


# ── a cut met by units that do not run ──────────────────────────────────────


def _grown(unit="GEN1", was=3.0, now=6.0):
    return {"unit": unit, "field": "p_mw", "from": was, "to": now}


def _enlarging(saved, monkeypatch, responding, refreshed, rows=None, proposals=1, **tables):
    """The loop whose reruns enlarge units: ``responding`` as ``responding_mw`` answers, the cut proposed again
    each time a little higher."""
    monkeypatch.setattr(D, "responding_mw", lambda run, hours: {h: v for h, v in responding.items() if h in hours})
    _propose(saved, [_row(required=20.0, hour=5, event="E2")])
    script = Script(saved, proposals=[None] * proposals)

    def rerun(project):
        script.proposals.pop(0)
        left = len(script.proposals)
        again = [_row(required=30.0 - left, hour=5, event="E2")] if rows is None else rows
        _propose(project, again, **tables)
        return refreshed
    script.rerun = rerun
    out = _loop(saved, script)
    return out["trials"], out["stopped"]


def test_a_cut_met_by_units_that_do_not_run_ends_the_loop_and_says_so(saved, monkeypatch):
    """Off the grid 3 of GEN1's 6 MW respond before and after: buying more is no way out."""
    (trial,), stopped = _enlarging(saved, monkeypatch, {(2030, 5): {"GEN1": (3.0, 6.0), "BESS": (2.0, 2.0)}}, [_grown()])
    assert trial["verdict"] == (
        "fails in 1 hour. No new cut is proposed for: load step (E2) at hour 5 of 2030. Enlarging “GEN1” from 3 to 6 MW "
        "did not help at hour 5 of 2030: what was added does not run in that hour")
    assert stopped == (
        "the solve met the cut by enlarging “GEN1”, but what it added does not run at hour 5 of 2030, so the check "
        "still fails there. Keep a unit running in that hour or add a grid-forming battery, then run the campus study "
        "again.")


_HOW, _LEANS = "{}, 25 s after the grid is lost", "rests on the battery BESS1, with 0.0 MW to spare"


@pytest.mark.parametrize("notes, beside", [
    ([_HOW, ""], ""),
    ([_HOW, _LEANS], _LEANS),
    ([f"{_HOW}; {_LEANS}"], _LEANS)])                        # one block carries both
def test_a_start_that_passes_reads_pass_whatever_its_note_says_of_the_model(saved, notes, beside):
    """What the check takes as given stays in the table; a start that rests on a battery is told after "pass"."""
    from gridspine.static import frequency as F

    events = [{**e, "note": note.format(F.PARALLELED)} for e, note in zip(_blocks([True] * len(notes)), notes)]
    told = f". Start from a dead bus (E4) at hour {events[0]['hour']} of 2030: {beside}" if beside else ""
    assert _after(saved, events=events, blocks=(5.0,) * len(notes)) == ("pass" + told, "all pass")


def test_a_failure_beside_the_cut_met_in_vain_is_not_blamed_on_the_genset(saved, monkeypatch):
    """The start from a dead bus fails in the same hour: a genset kept running does not mend it."""
    (trial,), stopped = _enlarging(
        saved, monkeypatch, {(2030, 5): {"GEN1": (3.0, 6.0), "BESS": (2.0, 2.0)}}, [_grown()],
        events=[_event("E4", hour=5, scenario="ups_bridged", ok=False)])
    assert stopped == NO_CUT_PROPOSED
    assert "start from a dead bus (E4)" in trial["verdict"] and "Enlarging “GEN1” from 3 to 6 MW" in trial["verdict"]


def test_the_three_events_of_the_running_units_together_are_the_gensets(saved, monkeypatch):
    _, stopped = _enlarging(saved, monkeypatch, {(2030, 5): {"GEN1": (0.0, 6.0)}}, [_grown(was=None)],
                            events=[_event(e, hour=5) for e in ("E3", "E5")])
    assert stopped.startswith("the solve met the cut by enlarging “GEN1”")


def test_a_summary_that_is_no_record_says_nothing_of_the_rule(saved):
    _propose(saved, [_row()])
    run = ce.campus_dir(saved) / "run"
    (run / D.FREQ_SUMMARY_JSON).write_text("[]")
    from services import campus_island_verdict

    assert campus_island_verdict.old_rule(run) is False


def test_a_new_genset_that_does_not_run_counts_as_enlarged_from_zero(saved, monkeypatch):
    (trial,), stopped = _enlarging(saved, monkeypatch, {(2030, 5): {"GEN2": (0.0, 4.0)}}, [{"unit": "GEN2", "added": True}])
    assert "Enlarging “GEN2” from 0 to 4 MW did not help" in trial["verdict"] and "“GEN2”" in stopped


@pytest.mark.parametrize("responding, refreshed", [
    ({(2030, 5): {"GEN1": (6.0, 6.0)}}, [_grown()]),                                    # the added unit runs
    ({(2030, 5): {"GEN1": (3.0, 6.0), "BESS": (4.0, 4.0)}}, [_grown(), _grown("BESS", 2.0, 4.0)]),   # a battery grew too
    ({}, [_grown()]),                                                                  # the tie is closed there
    ({(2030, 5): {"GEN1": (3.0, 6.0)}}, []),                                           # nothing was enlarged
    ({(2030, 5): {"GEN1": (3.0, 3.0)}}, [_grown(was=6.0, now=3.0)]),                   # it was made smaller
])
def test_any_other_cut_proposed_again_is_tried_again(saved, monkeypatch, responding, refreshed):
    trials, stopped = _enlarging(saved, monkeypatch, responding, refreshed, proposals=3)
    assert len(trials) == 3 and stopped == "all 3 trials were used"
    assert [t["verdict"] for t in trials] == ["fails in 1 hour"] * 3


def test_with_another_failure_left_the_loop_ends_with_the_general_reason(saved, monkeypatch):
    (trial,), stopped = _enlarging(saved, monkeypatch, {(2030, 5): {"GEN1": (3.0, 6.0)}}, [_grown()],
                                   planned=[{"hour": 7, "feasible": False}])
    assert stopped == NO_CUT_PROPOSED
    assert "Enlarging “GEN1”" in trial["verdict"]


def test_a_hopeless_cut_is_left_out_while_another_hour_is_tried(saved, monkeypatch):
    """Trial 1 enlarges GEN1 in vain for hour 5 and leaves a new cut at hour 6; trial 2 applies only that one."""
    monkeypatch.setattr(D, "responding_mw", lambda run, hours: {(2030, 5): {"GEN1": (3.0, 6.0)}})
    five, six = _row(required=20.0, hour=5, event="E2"), _row(required=22.0, hour=6, event="E2")
    _propose(saved, [five])
    script = Script(saved, proposals=[None, None])

    def rerun(project):
        first = len(script.proposals) == 2
        script.proposals.pop(0)
        _propose(project, [{**five, "required": 30.0}, *([six] if first else [])])
        return [_grown()] if first else []
    script.rerun = rerun
    out = _loop(saved, script)
    assert [[c["hour"] for c in t["added"]] for t in out["trials"]] == [[5], [6]]
    assert out["stopped"].startswith("the solve met the cut by enlarging “GEN1”")


#: GEN1 of 2.5 MW units delivers 2 MW, so one unit runs whether 5 or 10 MW are built.
_REAL_IDLE_RUN = """
import sys
from pathlib import Path
from tests.gridspine.test_open_tie_running import D, driver_run, rows_, several, t
s = several(blocks=3.0)
units = s["campus"]["units"]
units["GEN1"].update(p_mw=t(10.0), s_mva=t(12.5))
units["BESS1"].update(p_mw=t(6.0), s_mva=t(6.6))
units["BESS1"]["island"]["droop_pct"] = t(5.0)
run = driver_run(Path(sys.argv[1]), s, rows_(load=5.0, pv=0.0, gen=2.0, bess=3.0), hours=(0,))
D.island_frequency_campus(run)
D.cuts_campus(run)
"""


def test_gridspines_own_tables_show_that_the_added_units_do_not_run(saved):
    import subprocess

    _propose(saved, [_row(kind="droop_gain", required=1.1, current=1.0, event="E2")])
    script = Script(saved, proposals=[[]])
    script.rerun = lambda project: subprocess.run(
        [sys.executable, "-c", _REAL_IDLE_RUN, str(ce.campus_dir(project) / "run")],
        cwd=Path(__file__).resolve().parents[3], check=True, capture_output=True) and [_grown(was=5.0, now=10.0)]
    out = _loop(saved, script)
    assert "Enlarging “GEN1” from 5 to 10 MW did not help at hour 0 of 2030" in out["trials"][0]["verdict"]
    assert out["stopped"].startswith("the solve met the cut by enlarging “GEN1”")


# ── a battery's bridge that the run ends before ─────────────────────────────


def _gfm(ok, until, join=125.0):
    return {"hour": 9, "scenario": "seamless", "unit": "BESS", "kind": "gfm", "ok": ok, "join_s": join,
            "until_s": until}


def test_a_bridge_counted_only_to_the_end_of_the_run_is_not_judged(saved):
    left = ("Stored energy of “BESS” not judged at hour 9 of 2030 because the simulated time ends before the gensets "
            "have joined")
    assert _after(saved, bridge=[_gfm(True, 20.0)]) == (f"everything judged passes. {left}",) * 2


def test_a_bridge_cut_short_by_a_failed_islanding_names_the_islanding_alone(saved):
    verdict, _ = _after(saved, events=[_event("E1", hour=9)], bridge=[_gfm(True, 3.0)])
    assert verdict == "fails in 1 hour. No new cut is proposed for: grid opens (E1) at hour 9 of 2030"


def test_a_bridge_that_is_empty_before_the_run_ends_fails(saved):
    verdict, _ = _after(saved, bridge=[_gfm(False, 20.0)])
    assert verdict == "fails in 1 hour. No new cut is proposed for: stored energy of “BESS” at hour 9 of 2030"


def test_a_bridge_counted_until_the_gensets_join_passes(saved):
    assert _after(saved, bridge=[_gfm(True, 15.0, join=15.0)]) == ("pass", "all pass")


# ── a UPS that runs empty during an event ───────────────────────────────────


def _ups(energy=0.5, stored=1.0, online=3.0, hour=9, **kw):
    ok = None not in (online, stored, energy) and energy <= stored
    return {"hour": hour, "energy_mwh": energy, "e_mwh": stored, "t_online_s": online, "autonomy_ok": ok, **kw}


def test_a_ups_that_runs_empty_during_an_event_fails(saved):
    for online in (3.0, None):
        cic.clear_cuts(saved)
        assert _after(saved, ups=[_ups(energy=1.2, online=online)]) == (
            "fails in 1 hour. No new cut is proposed for: UPS “UPS1” runs empty during load step (E2) at hour 9 of 2030",
            NO_CUT_PROPOSED)


def test_a_ups_still_on_battery_at_the_end_is_not_judged(saved):
    left = ("UPS “UPS1” during load step (E2) not judged at hour 9 of 2030 because it is still on battery at the end "
            "of the simulated time")
    assert _after(saved, ups=[_ups(online=None)]) == (f"everything judged passes. {left}",) * 2


def test_a_ups_whose_stored_energy_is_unknown_is_not_judged(saved):
    left = "UPS “UPS1” during load step (E2) not judged at hour 9 of 2030 because its stored energy is not known"
    for ups in ({"energy": 0.0, "stored": None}, {"energy": 1.2, "stored": None}, {"energy": None}):
        cic.clear_cuts(saved)
        assert _after(saved, ups=[_ups(**ups)]) == (
            f"everything judged passes. {left}", f"everything judged passes. {left}")


def test_a_ups_is_not_named_when_its_event_failed(saved):
    """Only for that event at that hour: the failure is the event's, the UPS follows it."""
    verdict, _ = _after(saved, events=[_event("E2", hour=5), _event("E3", hour=5, ok=True)],
                        ups=[_ups(energy=2.0, hour=5), _ups(energy=2.0, hour=5, event="E3")])
    assert verdict == ("fails in 1 hour. No new cut is proposed for: load step (E2) at hour 5 of 2030 · "
                       "UPS “UPS1” runs empty during unit trip (E3) at hour 5 of 2030")


def test_a_failing_converter_current_rerun_does_not_hide_a_ups_that_runs_empty(saved):
    verdict, _ = _after(saved, events=[_event("E2", hour=5, ok=True), _event("E2", hour=5, i_max_pu=1.1)],
                        ups=[_ups(energy=2.0, hour=5)])
    assert verdict.startswith("fails in 1 hour. No new cut is proposed for: UPS “UPS1” runs empty during load step (E2)")


# ── E3-03, E3-08: a UPS that cannot carry its load, or runs out, is never "all pass" ──


def _ups_event(why, hour=5, **kw):
    """The opening of the grid, failed (or left open) by what the UPS did, as gridspine words it."""
    return {**_event("E1", hour=hour, **kw), "binding": why}


@pytest.mark.parametrize("why, ups, named", [
    ("UPS UPS1: rated 8 MW, below its IT load of 20 MW", {"it_mw": 20.0, "rating_mw": 8.0},
     "UPS “UPS1” is rated 8 MW, below its IT load of 20 MW, during grid opens (E1) at hour 5 of 2030"),
    ("UPS UPS1: its battery runs out (1.2 MWh needed, it can give 1 MWh)", {"energy": 1.2},
     "UPS “UPS1” runs empty during grid opens (E1) at hour 5 of 2030")])
def test_the_loop_never_ends_all_pass_on_a_ups_failure_without_a_cut(saved, why, ups, named):
    """The hour's cut is applied and solves nothing: the UPS fails the same hour after it."""
    kw = {k: ups.pop(k) for k in ("energy",) if k in ups}
    verdict, stopped = _after(saved, events=[_ups_event(why)], ups=[_ups(hour=5, event="E1", **kw, **ups)])
    assert stopped == NO_CUT_PROPOSED
    assert verdict == f"fails in 1 hour. No new cut is proposed for: grid opens (E1) at hour 5 of 2030 · {named}"


def test_a_cut_for_the_same_event_does_not_hide_its_ups_failure(saved):
    _propose(saved, [_row()])
    script = Script(saved, proposals=[[_row(required=30.0, hour=5)]] * 3)
    real = script.rerun
    script.rerun = lambda project: (real(project), _propose(
        project, [_row(required=30.0, hour=5)], events=[_ups_event("UPS UPS1: its battery runs out", ok=False)],
        ups=[_ups(energy=1.2, hour=5, event="E1")])) and None
    out = _loop(saved, script)
    assert out["stopped"] != "all pass" and "UPS “UPS1” runs empty" in out["trials"][-1]["verdict"]


def test_an_event_that_had_not_settled_is_named_with_its_reason_and_is_no_pass(saved):
    why = "UPS UPS1: its IT load is not back after 600 s"
    verdict, stopped = _after(saved, events=[_ups_event(f"{F.NOT_CHECKED}: {why}", ok=None),
                                              _event("E2", hour=5, ok=True)],
                              ups=[_ups(online=None, hour=5, event="E1")])
    left = f"Grid opens (E1) not judged at hour 5 of 2030 because {why}"
    assert (verdict, stopped) == (f"everything judged passes. {left}",) * 2


def test_an_event_left_open_for_two_reasons_names_both(saved):
    """A UPS whose energy is not known, and a limit with one value in each file."""
    why = "UPS UPS1: its stored energy is not known"
    binding = f"{F.NOT_CHECKED}: {why}; {F.NOT_JUDGED}: {DIFFER}"
    verdict, _ = _after(saved, events=[_ups_event(binding, ok=None), _event("E2", hour=5, ok=True)])
    assert verdict == f"everything judged passes. Grid opens (E1) not judged at hour 5 of 2030 because {why}; {DIFFER}"


def test_a_pass_that_covers_only_the_first_minutes_says_so(saved):
    note = "judged for the first 600 s: GEN1 joins after 700 s, which was not simulated"
    verdict, stopped = _after(saved, events=[{**_event("E1", hour=5, ok=True), "note": note}])
    assert (verdict, stopped) == (f"everything judged passes. Grid opens (E1) at hour 5 of 2030: {note}",) * 2


@pytest.mark.parametrize("limited", [False, True])
def test_a_note_that_is_only_information_stands_after_the_pass(saved, limited):
    note = ("battery B1 is full before the hour is over, at the power it settles on; it must last 20 s, "
            "until the event settles")
    rerun = [{**_event("E1", hour=5, ok=False), "i_max_pu": 1.1}] if limited else []
    out = _after(saved, events=[{**_event("E3", hour=5, ok=True), "note": note}, *rerun])
    middle = "With a converter current limit of 1.1 p.u.: grid opens (E1) fails at hour 5 of 2030. " if limited else ""
    assert out == (f"pass. {middle}Unit trip (E3) at hour 5 of 2030: {note}", "all pass")


def test_a_note_on_gensets_whose_start_is_not_checked_stays_open(saved):
    note = "battery B1 is empty before the hour is over, at the power it settles on; when it ends, G1 " + F.START_NOT_CHECKED
    verdict, stopped = _after(saved, events=[{**_event("E3", hour=5, ok=True), "note": note}])
    assert (verdict, stopped) == (f"everything judged passes. Unit trip (E3) at hour 5 of 2030: {note}",) * 2


def test_the_bridge_names_a_ups_rated_below_its_load(saved):
    verdict, _ = _after(saved, bridge=[{"hour": 5, "ok": False, "pickup_complete": True, "it_mw": 20.0, "rating_mw": 8.0}])
    assert verdict == ("fails in 1 hour. No new cut is proposed for: UPS “UPS1” is rated 8 MW, below its IT load of 20 MW "
                       "at hour 5 of 2030")


def test_a_ups_that_never_dropped_passes():
    """The engine writes 0 s for it, not an empty cell, and calls it in order."""
    log = F.UpsLog(drops=[], energy_mwh=0.0, t_online_s=0.0, e_mwh=1.0)
    assert log.autonomy_ok


def test_a_ups_that_holds_out_passes(saved):
    assert _after(saved, ups=[_ups(), _ups(energy=1.0), _ups(energy=0.0, online=0.0)]) == ("pass", "all pass")


# ── not judged is never a pass, and never silent ────────────────────────────


def test_an_event_that_is_not_judged_is_named_and_no_failure(saved):
    verdict, stopped = _after(saved, events=[_event("E1", ok=None), _event("E2", ok=True)],
                              bridge=[{"hour": 0, "ok": None}])
    left = "Grid opens (E1) not judged at hour 0 of 2030. Stored energy of “UPS1” not judged at hour 0 of 2030"
    assert verdict == f"everything judged passes. {left}" and stopped == f"everything judged passes. {left}"


@pytest.mark.parametrize("ok", [True, False])
def test_a_plan_that_held_too_little_is_no_pass(saved, ok):
    """E3-10: what was judged may pass, but on losses the plan never held."""
    text = "the island's losses reach 0.03 MW, the plan held 0.02 MW: enter 0.03 MW and solve again"
    verdict, stopped = _after(saved, events=[_event("E2", ok=ok), _event("E3", ok=True)],
                              reserve_short=[{"what": "island_loss_mw", "text": text}])
    for said in (verdict, stopped) if ok else (verdict,):  # a failure stops the loop on its own words
        assert f"he plan reserves too little: {text}" in said
        assert "all pass" not in said and "everything judged passes" not in said


def test_an_ok_that_is_neither_true_nor_false_is_not_judged(saved):
    verdict, _ = _after(saved, events=[_event("E2", ok="n/a"), _event("E3", ok=True)])
    assert verdict == "everything judged passes. Load step (E2) not judged at hour 0 of 2030"


DIFFER = "the island settings and the campus file hold different values for the pickup blocks: 4 MW and 5 MW"


def test_a_result_open_because_the_two_files_differ_says_so(saved):
    """Not judged, with the reason; and a pickup that did not settle is that of one of the two values only."""
    from services.campus_island_verdict import EVENT_WORDS

    text = f"{F.NOT_JUDGED}: {DIFFER}"
    words = EVENT_WORDS["E4"]
    e4 = {**_event("E4", scenario="ups_bridged", ok=None), "binding": text, "pickup_complete": None}
    verdict, stopped = _after(saved, blocks=(5.0, 5.0), events=[
        e4, _event("E2", ok=True), {**_event("E2", ok=None, i_max_pu=1.2), "binding": text}])
    assert verdict == stopped
    assert verdict.startswith(f"everything judged passes. {words[0].upper()}{words[1:]} "
                              f"not judged at hour 0 of 2030 because {DIFFER}")
    assert f"current limit of 1.2 p.u. not judged at hour 0 of 2030 because {DIFFER}" in verdict


def _differing(saved, reasons, **tables):
    """``_after`` a rerun whose summary names ``reasons`` as what the two files hold differently."""
    _propose(saved, [_row()])
    script = After(saved, **tables)
    real = script.rerun

    def rerun(project):
        real(project)
        path = ce.campus_dir(project) / "run" / D.FREQ_SUMMARY_JSON
        path.write_text(json.dumps({**json.loads(path.read_text()),
                                    "not_judged": [f"{F.NOT_JUDGED}: {why}" for why in reasons]}))
    script.rerun = rerun
    out = _loop(saved, script)
    return out["trials"][0]["verdict"]


@pytest.mark.parametrize("energy, online", [(0.5, 3.0), (1.2, 3.0), (0.5, None)])
def test_a_ups_in_a_load_step_with_two_values_is_not_judged_whatever_it_did(saved, energy, online):
    step = {**_event("E2", ok=None), "binding": f"{F.NOT_JUDGED}: {DIFFER}"}
    verdict = _differing(saved, [DIFFER], events=[step, _event("E3", ok=True)],
                         ups=[_ups(energy=energy, online=online, hour=0, autonomy_ok=None), _ups(hour=0, event="E3")])
    assert verdict == (f"everything judged passes. Load step (E2) not judged at hour 0 of 2030 because {DIFFER}. "
                       f"UPS “UPS1” during load step (E2) not judged at hour 0 of 2030 because {DIFFER}")
    # gridspine's count of the hours reads the same tables the same way
    run = ce.campus_dir(saved) / "run"
    study = SimpleNamespace(**{k: pd.read_csv(run / name) for k, name in (
        ("events", D.FREQ_EVENTS_CSV), ("ups", D.FREQ_UPS_CSV))}, **dict.fromkeys(("bridge", "planned", "losses"), pd.DataFrame()))
    fails, left_open = F.hour_verdicts(study, {(2030, 0)}, ["seamless"], set())
    assert not any(fails.values()) and left_open == {(2030, 0): f"{F.NOT_JUDGED}: {DIFFER}"}


def test_a_ups_that_runs_empty_still_fails_where_only_a_limit_has_two_values(saved):
    """The limit does not change what the UPS did."""
    limit = "the island settings and the campus file hold different values for the transition RoCoF limit: 2 Hz/s and 1 Hz/s"
    step = {**_event("E2", ok=None), "binding": f"{F.NOT_JUDGED}: {limit}"}
    verdict = _differing(saved, [limit], events=[step, _event("E3", ok=True)], ups=[_ups(energy=1.2, hour=0)])
    assert verdict.startswith("fails in 1 hour. No new cut is proposed for: UPS “UPS1” runs empty during load step (E2)")


def test_the_stored_energy_of_a_pickup_with_two_values_gives_the_reason(saved):
    e4 = {**_event("E4", scenario="ups_bridged", ok=None), "binding": f"{F.NOT_JUDGED}: {DIFFER}", "pickup_complete": None}
    verdict = _differing(saved, [DIFFER], events=[e4, _event("E2", ok=True)], bridge=[{"hour": 0, "ok": None}])
    assert verdict.startswith("everything judged passes.")
    assert f"Stored energy of “UPS1” not judged at hour 0 of 2030 because {DIFFER}" in verdict


NO_YEAR = "the campus file gives no build year for “NEW”, which the project has in some periods only"


def test_a_period_whose_network_is_not_known_is_said_once_whatever_the_check(saved):
    text = f"{F.NOT_JUDGED}: {NO_YEAR}"
    events = [{**_event(e, ok=None), "binding": text} for e in ("E1", "E2", "E3")]
    events += [{**b, "ok": None, "binding": text} for b in _blocks([True, True], hour=0)]
    later = [_event("E2", period=2040, ok=True), *({**b, "period": 2040} for b in _blocks([True, True], hour=0))]
    kw = dict(events=[*events, *later], blocks=(5.0, 5.0),
              ups=[_ups(hour=0, autonomy_ok=None)], bridge=[{"hour": 0, "ok": None}], planned=[{"hour": 0, "feasible": None}])
    verdict = _differing(saved, [NO_YEAR], **kw)
    assert verdict == f"everything judged passes. The results that do not fail are not judged at hour 0 of 2030 because {NO_YEAR}"


def test_a_failure_in_a_period_whose_network_is_not_known_stays_one(saved):
    held = {"ok": None, "binding": f"{F.NOT_JUDGED}: {NO_YEAR}"}
    # the pickup stopped at the second of three blocks, and the load step fails
    verdict = _differing(saved, [NO_YEAR], events=[*({**b, **held} for b in _blocks([True, True], hour=0)), _event("E2")],
                         blocks=(5.0, 5.0, 5.0))
    assert verdict.startswith("fails in 1 hour. No new cut is proposed for: start from a dead bus (E4) stopped after block 2 of 3")
    assert "load step (E2)" in verdict.split("not judged")[0]


def test_a_requirement_no_check_of_the_run_uses_leaves_the_verdict_alone(saved):
    unused = "the island settings and the campus file hold different values for the genset redundancy: 1 and 2"
    assert _differing(saved, [unused], events=[_event("E2", ok=True)]) == "pass"


def test_a_run_that_judged_nothing_says_what_the_two_files_hold_differently(saved):
    """Each reason once: that of a result, and the scenario only one file has; not what nothing uses."""
    one = "the scenario “planned islanding” is in the campus file and not in the island settings"
    verdict = _differing(saved, [DIFFER, "the island settings and the campus file differ elsewhere", one],
                         events=[{**_event("E2", ok=None), "binding": f"{F.NOT_JUDGED}: {DIFFER}"}], fill=False)
    assert verdict == f"not judged. The campus run judged no event. T{DIFFER[1:]}. T{one[1:]}"


@pytest.mark.parametrize("ok, start", [(True, "not judged. The scenario"), (False, "fails in 1 hour")])
def test_a_scenario_only_one_file_holds_is_never_a_pass(saved, ok, start):
    one = "the scenario “planned” is in the campus file and not in the island settings"

    def differ(run):
        path = run / D.FREQ_SUMMARY_JSON
        path.write_text(json.dumps({**json.loads(path.read_text()), "not_judged": [f"{F.NOT_JUDGED}: {one}"]}))
        if not ok:
            events = pd.read_csv(run / D.FREQ_EVENTS_CSV).astype({"ok": object})
            events.loc[0, "ok"] = False
            events.to_csv(run / D.FREQ_EVENTS_CSV, index=False)
    verdict, _ = _broken(saved, differ)
    assert verdict.startswith(start) and one[1:] in verdict


def test_the_tie_open_is_said_once_for_all_its_hours(saved):
    na = [{**_event("E1", hour=h, ok=None), "binding": F.TIE_OPEN_NA} for h in (1, 2)]
    verdict, stopped = _after(saved, events=[*na, _event("E2", hour=1, ok=True), _event("E2", hour=2, ok=True)],
                              tie_open=(1, 2))
    assert verdict == stopped == (
        "everything judged passes. Grid opens (E1) and stored energy not judged in 2 hours, because the tie is already "
        "open")


@pytest.mark.parametrize("events", [[], [_event("E1", ok=None)]])
def test_a_run_that_judged_no_event_does_not_pass(saved, events):
    assert _after(saved, events=events, fill=False) == (
        "not judged. The campus run judged no event", "the campus run judged no event")


def _broken(saved, breaks):
    """``_after`` a passing rerun of all scenarios whose run directory ``breaks`` changed."""
    _propose(saved, [_row()])
    script = After(saved, events=[_event("E1", hour=9, ok=True)], bridge=[{"hour": 9, "ok": True}],
                   planned=[{"hour": 9, "feasible": True}])
    real = script.rerun
    script.rerun = lambda project: (real(project), breaks(ce.campus_dir(project) / "run")) and None
    out = _loop(saved, script)
    return out["trials"][0]["verdict"], out["stopped"]


def test_the_unbroken_run_passes(saved):
    assert _broken(saved, lambda run: None) == ("pass", "all pass")


@pytest.mark.parametrize("name, title", [
    (D.FREQ_EVENTS_CSV, "the table of events"),
    (D.FREQ_BRIDGE_CSV, "the stored-energy check"),
    (D.FREQ_PLANNED_CSV, "the planned-islanding check"),
    (D.FREQ_LOSSES_CSV, "the island load flow"),
    (D.FREQ_UPS_CSV, "the table of what each UPS did"),
    (D.CAMPUS_YAML, "the list of pickup blocks in the run's campus file"),
    (D.FREQ_SUMMARY_JSON, "the summary of the frequency check"),
])
@pytest.mark.parametrize("content", [None, "", "other\n1\n", "period,hour\n2030,0\n"])
def test_a_table_that_is_missing_or_unreadable_does_not_pass(saved, name, title, content):
    def breaks(run):
        (run / name).unlink() if content is None else (run / name).write_text(content)

    why = f"{title} is missing or cannot be read"
    assert _broken(saved, breaks) == (f"not judged. {why[0].upper()}{why[1:]}", why)


@pytest.mark.parametrize("content", [None, "", "other\n1\n"])
def test_without_the_plans_hours_it_does_not_pass(saved, content):
    """A grid connection's table without ``tie_open`` is one whose tie is closed, so only its hours are needed."""
    def breaks(run):
        (run / D.PCC_CSV).unlink() if content is None else (run / D.PCC_CSV).write_text(content)

    why = "the hourly table of the grid connection is missing or cannot be read"
    assert _broken(saved, breaks) == (f"not judged. {why[0].upper()}{why[1:]}", why)


def test_a_table_of_a_scenario_that_is_not_studied_is_no_gap(saved):
    _propose(saved, [_row()])
    script = After(saved, events=[_event("E4", scenario="ups_bridged", ok=True)])
    real = script.rerun

    def rerun(project):
        real(project)
        for name in (D.FREQ_PLANNED_CSV, D.FREQ_UPS_CSV):
            (ce.campus_dir(project) / "run" / name).unlink()

    script.rerun = rerun
    out = _loop(saved, script)
    assert (out["trials"][0]["verdict"], out["stopped"]) == ("pass", "all pass")


def test_a_failure_shows_beside_a_missing_table(saved):
    _propose(saved, [_row()])
    script = After(saved, events=[_event("E4", hour=5, scenario="ups_bridged")])
    real = script.rerun
    script.rerun = lambda project: (real(project), (ce.campus_dir(project) / "run" / D.FREQ_BRIDGE_CSV).unlink()) and None
    out = _loop(saved, script)
    assert out["stopped"] == NO_CUT_PROPOSED
    assert out["trials"][0]["verdict"] == ("fails in 1 hour. No new cut is proposed for: start from a dead bus (E4) at hour 5 of "
                                           "2030. The stored-energy check is missing or cannot be read")


def test_a_run_without_a_frequency_check_says_only_that(saved):
    """No island requirements, no check: one sentence, not a list of files."""
    (ce.campus_dir(saved) / "run").mkdir(parents=True, exist_ok=True)
    with pytest.raises(HTTPException) as exc:
        cic._cuts_to_apply(saved, [])
    assert exc.value.detail == NOTHING + (". It was not judged. This campus run has no frequency check. "
                                          "Run the campus study again.")


def _passes(run):
    from services import campus_island_verdict as civ

    return civ.judge(run).record["passes"]


def test_a_run_with_a_gap_or_a_failure_is_not_stored_as_passing(saved):
    """Readers take the field, not the sentence."""
    run = ce.campus_dir(saved) / "run"
    _propose(saved, [])
    assert _passes(run) is True
    (run / D.FREQ_LOSSES_CSV).unlink()                                    # a gap and nothing else
    assert _passes(run) is False
    _propose(saved, [], bridge=[{"hour": 5, "ok": False}])                # a failure and nothing else
    assert _passes(run) is False
    for path in run.iterdir():                                            # no frequency check at all
        path.unlink()
    assert _passes(run) is False


def test_an_island_load_flow_without_a_verdict_is_not_judged(saved):
    """gridspine writes True or False; an empty value is a damaged table, never a flow that holds."""
    verdict, _ = _after(saved, losses=[{"hour": 5, "i4_viable": None, "i4_reason": None}])
    assert verdict.startswith("everything judged passes. ") and "not judged at hour 5 of 2030" in verdict


def test_an_hour_without_a_load_flow_row_does_not_pass(saved):
    """gridspine writes a row for every hour; an hour left out was not checked."""
    _propose(saved, [], events=[_event("E2", hour=h, ok=True) for h in (5, 6)])
    run = ce.campus_dir(saved) / "run"
    pd.DataFrame([{"period": 2030, "hour": 5, "i4_viable": True}], columns=list(F.LOSSES_COLUMNS)).to_csv(
        run / D.FREQ_LOSSES_CSV, index=False)
    assert cic._judge(saved, [], []).verdict == "not judged. The island load flow has no result at hour 6 of 2030"


def test_a_build_without_the_engine_answers_503(saved, monkeypatch):
    """The desktop app may ship without gridspine: the refusal of every campus action, never a 500."""
    _propose(saved, [], events=[_event("E4", hour=5, scenario="ups_bridged", ok=False)])
    monkeypatch.setattr(ce, "CAMPUS_AVAILABLE", False)
    monkeypatch.setattr(ce, "CAMPUS_IMPORT_ERROR", "No module named 'gridspine'")
    with pytest.raises(HTTPException) as exc:
        cic._judge(saved, [], [])
    assert exc.value.status_code == 503 and "not available in this build" in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        cic._cuts_to_apply(saved, [])
    assert exc.value.status_code == 503


def test_a_failure_marked_as_not_run_for_the_open_tie_still_fails(saved):
    row = {**_event("E1", hour=5), "binding": F.TIE_OPEN_NA}
    assert _after(saved, events=[row])[0] == "fails in 1 hour. No new cut is proposed for: grid opens (E1) at hour 5 of 2030"


def test_a_scenario_without_a_result_at_an_hour_does_not_pass(saved):
    verdict, _ = _after(saved, events=[_event("E1", ok=True)], bridge=[{"hour": 0, "ok": True}], fill=False)
    assert verdict == ("not judged. The island load flow has no result at hour 0 of 2030. The UPS-bridged scenario has "
                       "no result at hour 0 of 2030")


def test_an_hour_where_the_opening_of_the_grid_was_not_run_does_not_pass(saved):
    """The load step alone does not cover the hour."""
    _propose(saved, [], events=[_event("E2", hour=h, ok=True) for h in (5, 6)])
    path = ce.campus_dir(saved) / "run" / D.FREQ_EVENTS_CSV
    events = pd.read_csv(path)
    events[(events["event"] != "E1") | (events["hour"] != 6)].to_csv(path, index=False)
    assert cic._judge(saved, [], []).verdict == "not judged. Grid opens (E1) has no result at hour 6 of 2030"


def test_a_run_that_could_not_judge_every_hour_does_not_pass(saved):
    verdict, stopped = _after(saved, events=[_event("E2", hour=h, ok=True) for h in range(3)], left_out=1)
    assert verdict == "everything judged passes. 2 of 3 hours judged" and stopped != "all pass"


@pytest.mark.parametrize("odd", [
    {"scenarios": []}, {"scenarios": ["other"]}, {"scenarios": "seamless"}, {"scenarios": [["seamless"]]},
    {"hours_total": float("inf")}, {"hours_judged": 0, "hours_total": 0}, {"hours_judged": 2.5}])
def test_an_odd_value_in_the_summary_does_not_pass(saved, odd):
    """An imported project can hold any value there."""
    _propose(saved, [], events=[_event("E2", hour=5, ok=True)])
    path = ce.campus_dir(saved) / "run" / D.FREQ_SUMMARY_JSON
    assert cic._judge(saved, [], []).passes
    path.write_text(json.dumps({**json.loads(path.read_text()), **odd}))
    assert not cic._judge(saved, [], []).passes


def test_an_hour_of_the_plan_that_no_table_has_does_not_pass(saved):
    """The plan's hours are the grid connection's table, whatever the check says it ran."""
    _propose(saved, [], events=[_event("E2", hour=5, ok=True)])
    path = ce.campus_dir(saved) / "run" / D.PCC_CSV
    path.write_text(path.read_text() + "2030,6,False\n")
    assert cic._judge(saved, [], []).verdict.startswith("not judged. The island load flow has no result at hour 6 of 2030")


# ── an hour whose island load flow does not hold ──────────────────────────


NO_FLOW = [{"hour": 5, "i4_viable": False, "i4_reason": "no grid-forming unit"}]


def test_no_load_flow_with_the_tie_open_fails(saved):
    assert _after(saved, losses=NO_FLOW, tie_open=(5,)) == (
        "fails in 1 hour. No new cut is proposed for: the island load flow with the tie open does not hold "
        "(no grid-forming unit) at hour 5 of 2030", NO_CUT_PROPOSED)


def test_no_load_flow_with_the_tie_closed_is_not_judged(saved):
    left = ("Load step, unit trip and PV loss (E2, E3, E5) not judged at hour 5 of 2030 because the island load flow does "
            "not hold (no grid-forming unit)")
    assert _after(saved, losses=NO_FLOW) == (f"everything judged passes. {left}",) * 2


def test_an_hour_the_engine_already_fails_for_its_load_flow_is_not_said_twice(saved):
    """The engine may write E2, E3 and E5 as failing rows at such an hour."""
    verdict, _ = _after(saved, losses=NO_FLOW, tie_open=(5,), events=[_event("E2", hour=5)])
    assert verdict == "fails in 1 hour. No new cut is proposed for: load step (E2) at hour 5 of 2030"


@pytest.mark.parametrize("note, why", [
    ("the outer loops did not settle", "the calculation did not settle"),
    ("the island load flow did not converge", "the calculation found no solution")])
def test_a_load_flow_without_a_result_fails_under_its_own_words(saved, note, why):
    """The hour counts as failing, but nothing shows the site is at fault: not under "no new cut is proposed"."""
    flow = {"losses": [{"hour": 5, "i4_viable": False, "i4_reason": note}]}
    words = f"he island load flow with the tie open gave no result ({why}) at hour 5 of 2030"
    assert _after(saved, tie_open=(5,), **flow) == (
        f"fails in 1 hour. T{words}", "the island load flow gave no result, so the site is not shown to pass")
    cic.clear_cuts(saved)
    assert _after(saved, tie_open=(5,), planned=[{"hour": 6, "feasible": False}], **flow) == (
        f"fails in 2 hours. No new cut is proposed for: planned islanding (E6) at hour 6 of 2030. T{words}", NO_CUT_PROPOSED)
    cic.clear_cuts(saved)
    left = ("Load step, unit trip and PV loss (E2, E3, E5) not judged at hour 5 of 2030 because the island load flow "
            f"gave no result ({why})")
    assert _after(saved, **flow) == (f"everything judged passes. {left}",) * 2


@pytest.mark.parametrize("tables", [
    {"planned": [{"hour": 5, "feasible": True}]},
    {"events": [_event("E4", hour=5, scenario="ups_bridged", ok=True)], "bridge": [{"hour": 5, "ok": True}]}])
def test_the_island_load_flow_counts_in_every_scenario(saved, tables):
    """gridspine writes it at every hour; without the ride-through nothing else in the tables shows it."""
    flow = [{"hour": 5, "i4_viable": False, "i4_reason": "overload: T1"}]
    tables = {"events": [], **tables, "losses": flow}
    assert _after(saved, tie_open=(5,), **tables) == (
        "fails in 1 hour. No new cut is proposed for: the island load flow with the tie open does not hold (overload: T1) at hour 5 "
        "of 2030", NO_CUT_PROPOSED)
    cic.clear_cuts(saved)
    left = ("Operation as an island was not judged at hour 5 of 2030, because the island load flow does not hold "
            "(overload: T1)")
    assert _after(saved, **tables) == (f"everything judged passes. {left}",) * 2


def test_a_load_flow_that_solves_says_nothing(saved):
    assert _after(saved, losses=[{"hour": 5, "i4_viable": True}], tie_open=(5,)) == ("pass", "all pass")


def _flow_notes():
    """Every reason ``island_flow`` gives: the whole ones, and how those that name something begin."""
    import ast
    import inspect

    from gridspine.static import island_flow

    tree = ast.parse(inspect.getsource(island_flow))
    given = [n.args[4] for n in ast.walk(tree)
             if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_result"]
    given += [n.value.elts[1] for n in ast.walk(tree) if isinstance(n, ast.Assign)
              and isinstance(n.targets[0], ast.Tuple) and isinstance(n.value, ast.Tuple)
              and [getattr(e, "id", "") for e in n.targets[0].elts] == ["viable", "reason"]]
    return ({n.value for n in given if isinstance(n, ast.Constant) and n.value is not None},
            {n.values[0].value for n in given if isinstance(n, ast.JoinedStr)})


def test_every_note_of_the_island_load_flow_has_the_users_words():
    """A note gridspine changes or adds fails here, before the user reads the engine's own words."""
    from services import campus_island_verdict as civ

    whole, named = _flow_notes()
    assert whole == {*civ.FLOW_REASONS, *civ.FLOW_NO_RESULT}
    assert named == {"voltage out of band at ", "overload: "}


@pytest.mark.parametrize("note, shown", [
    ("no reference: no grid-forming converter or genset can form the island",
     "no battery converter or genset can form the island"),
    ("every grid-forming source is at its limit: the island cannot carry the hour",
     "every unit that can form the island is at its limit"),
    ("voltage out of band at MV2", "voltage out of band at MV2"),
    ("overload: cable C1", "overload: cable C1"),
    (None, "no reason given")])
def test_why_the_island_load_flow_does_not_hold(saved, note, shown):
    verdict, _ = _after(saved, losses=[{"hour": 5, "i4_viable": False, "i4_reason": note}], tie_open=(5,))
    assert verdict == ("fails in 1 hour. No new cut is proposed for: the island load flow with the tie open does not hold "
                       f"({shown}) at hour 5 of 2030")


# ── what a trial keeps ──────────────────────────────────────────────────────


def test_a_trial_records_what_it_judged(saved):
    _after(saved, events=[_event("E1", ok=None), _event("E2", ok=True)])
    (trial,) = cic.get_cuts(saved)["trials"]
    assert trial["judged"] == {"passes": False, "results": 1,
                               "not_judged": ["grid opens (E1) not judged at hour 0 of 2030"]}


def test_an_older_pass_says_it_was_not_checked(saved):
    """It was read from the cuts alone; a trial that failed, or says what it judged, stays."""
    path = project_registry.project_dir(saved) / cic.CUTS_FILE
    trials = [{"trial": 1, "added": [], "verdict": "pass"}, {"trial": 2, "added": [], "verdict": "fails in 1 hour"},
              {"trial": 3, "added": [], "verdict": "pass", "judged": {"results": 4, "not_judged": []}},  # before ``passes``
              {"trial": 4, "added": []}]
    path.write_text(json.dumps({"cuts": [], "trials": trials}))
    assert [t.get("verdict") for t in cic.get_cuts(saved)["trials"]] == [
        "no cut proposed. Whether everything passes was not checked.", "fails in 1 hour", "pass", None]


def test_a_stored_trial_that_is_no_object_is_served_as_it_is(saved):
    """The file can come with an imported project; the other trials still read."""
    path = project_registry.project_dir(saved) / cic.CUTS_FILE
    odd = ["pass", "judged", 7, 1.5, True, None, []]
    path.write_text(json.dumps({"cuts": [], "trials": [*odd, {"trial": 1, "added": [], "verdict": "pass"}]}))
    *kept, trial = cic.get_cuts(saved)["trials"]
    assert kept == odd and trial["verdict"] == cic.NO_CUT


def test_a_failing_converter_current_rerun_is_named(saved):
    _propose(saved, [_row()])
    out = _loop(saved, After(saved, events=[_event("E1", ok=True), _event("E1", hour=5, i_max_pu=1.1)]))
    assert out["trials"][0]["verdict"] == ("pass. With a converter current limit of 1.1 p.u.: "
                                           "grid opens (E1) fails at hour 5 of 2030")
    assert out["stopped"] == "all pass"


def test_a_converter_current_rerun_is_named_only_when_it_does_not_pass(saved):
    ran = [_event("E1", hour=5, ok=True), _event("E1", hour=5, ok=True, i_max_pu=1.1)]
    assert _after(saved, events=ran) == ("pass", "all pass")
    cic.clear_cuts(saved)
    ran[1]["ok"] = None
    assert _after(saved, events=ran)[0] == (
        "everything judged passes. Grid opens (E1) with a converter current limit of 1.1 p.u. not judged at hour 5 of 2030")


def test_hours_of_two_periods_read_as_one_list(saved):
    failing = [_event("E4", hour=h, period=p, scenario="ups_bridged") for p, h in ((2030, 1), (2030, 7), (2035, 3))]
    assert _after(saved, events=failing)[0].endswith("(E4) at hours 1 and 7 of 2030 and hour 3 of 2035")
    cic.clear_cuts(saved)
    failing += [_event("E4", hour=h, period=2035, scenario="ups_bridged") for h in (4, 5, 6)]
    assert _after(saved, events=failing)[0].endswith("(E4) at hours 1, 7 of 2030, hours 3, 4, 5 of 2035 and 1 more")


def test_a_long_list_of_failures_is_cut_and_counted(saved):
    for n, end in ((5, " · stored energy of “U4” at hour 5 of 2030"),
                   (6, " · stored energy of “U4” at hour 5 of 2030 · and 1 more")):
        cic.clear_cuts(saved)
        verdict, _ = _after(saved, bridge=[{"hour": 5, "ok": False, "unit": f"U{i}"} for i in range(n)])
        assert verdict.endswith(end) and verdict.count(" · ") == n - 1


def test_a_long_list_of_hours_is_cut_and_counted(saved):
    for n, end in ((2, "hours 0 and 1 of 2030"), (5, "hours 0, 1, 2, 3 and 4 of 2030"),
                   (6, "hours 0, 1, 2, 3, 4 of 2030 and 1 more")):
        cic.clear_cuts(saved)
        _propose(saved, [_row()])
        out = _loop(saved, After(saved, events=[_event("E4", hour=h, scenario="ups_bridged") for h in range(n)]))
        assert out["trials"][0]["verdict"] == f"fails in {n} hours. No new cut is proposed for: start from a dead bus (E4) at {end}"


def test_the_refusal_with_nothing_to_apply_names_what_no_cut_fixes(saved):
    _propose(saved, [], bridge=[{"hour": 5, "ok": False}])
    with pytest.raises(HTTPException) as exc:
        _loop(saved, Script(saved, proposals=[]))
    assert exc.value.status_code == 422 and "Nothing to apply" in exc.value.detail
    assert "No new cut is proposed for: stored energy of “UPS1” at hour 5 of 2030" in exc.value.detail


#: gridspine's own frequency check and cuts, on its test campus with the
@pytest.mark.parametrize("tables, why", [
    ({"bridge": [{"hour": 5, "ok": False, "unit": "BESS"}]},
     ". It fails in 1 hour. No new cut is proposed for: stored energy of “BESS” at hour 5 of 2030. Change the site's units or the "
     "campus file, then run the campus study again."),
    ({"losses": [{"hour": 5, "i4_viable": False, "i4_reason": "the outer loops did not settle"}], "tie_open": (5,)},
     ". It fails in 1 hour. The island load flow with the tie open gave no result (the calculation did not settle) at "
     "hour 5 of 2030. This is a problem of the calculation, not proof of a fault on the site."),
    ({}, ", and nothing fails."),
    ({"events": [_event("E1", hour=5, ok=True), _event("E1", hour=5, i_max_pu=1.1)]},
     ", and nothing fails. With a converter current limit of 1.1 p.u.: grid opens (E1) fails at hour 5 of 2030."),
    ({"events": [_event("E1", ok=True), _event("E2", ok=None)]},
     ". Everything judged passes. Load step (E2) not judged at hour 0 of 2030."),
    ({"events": [_event("E2", ok=True)], "fill": False}, ". It was not judged. The island load flow has no result at "
     "hour 0 of 2030. Grid opens (E1) has no result at hour 0 of 2030. Run the campus study again.")])
def test_the_refusal_says_why_and_what_to_do_next(saved, tables, why):
    _propose(saved, [], **tables)
    with pytest.raises(HTTPException) as exc:
        cic._cuts_to_apply(saved, [])
    assert exc.value.status_code == 422 and exc.value.detail == NOTHING + why


#: UPS-bridged start alone: the UPS holds 1 MWh, 180 s of its 20 MW, and needs 600 s. It is rated 8 MW as well.
_REAL_RUN = """
import sys
from pathlib import Path
from tests.gridspine.test_campus_island_frequency_driver import D, campus_spec, write_run
run = write_run(Path(sys.argv[1]), campus_spec(("ups_bridged",)))
D.island_frequency_campus(run)
D.cuts_campus(run)
"""


def test_gridspines_own_ups_bridged_failure_is_not_all_pass(saved):
    import subprocess
    import sys
    from pathlib import Path

    _propose(saved, [_row()])
    script = Script(saved, proposals=[[]])
    script.rerun = lambda project: subprocess.run(
        [sys.executable, "-c", _REAL_RUN, str(ce.campus_dir(project) / "run")],
        cwd=Path(__file__).resolve().parents[3], check=True, capture_output=True) and None
    out = _loop(saved, script)
    assert cic.get_cuts(saved)["proposed"] == []
    assert out["stopped"] == NO_CUT_PROPOSED
    assert out["trials"][0]["verdict"] == (
        "fails in 3 hours. No new cut is proposed for: UPS “UPS1” is rated 8 MW, below its IT load of 20 MW at hours 0, 1 and 2 "
        "of 2030 · stored energy of “UPS1”, for the stated bridge time at hours 0, 1 and 2 of 2030")


def test_with_nothing_to_apply_the_loop_is_refused_before_any_solve(saved):
    for rows in ([], [_row(feasible=False)], [_row(scenario="planned")]):
        _propose(saved, rows)
        script = Script(saved, proposals=[])
        with pytest.raises(HTTPException) as exc:
            _loop(saved, script)
        assert exc.value.status_code == 422 and "Nothing to apply" in exc.value.detail
        assert script.calls == []


def test_a_cut_already_met_by_an_applied_one_is_not_added_again(saved):
    _propose(saved, [_row(required=30.0)])
    _loop(saved, Script(saved, proposals=[[]]))
    _propose(saved, [_row(required=25.0), _row(kind="droop_gain", required=9.0, current=5.0)])
    script = Script(saved, proposals=[[]])
    out = _loop(saved, script)
    assert [c["kind"] for c in out["trials"][-1]["added"]] == ["droop_gain"]
    assert sorted((c["kind"], c["required"]) for c in cic.get_cuts(saved)["applied"]) == [
        ("droop_gain", 9.0), ("inertia", 30.0)]
    assert len(cic.get_cuts(saved)["trials"]) == 2           # the earlier loop's trial is kept


def test_cuts_in_force_from_an_older_plan_ask_for_a_new_search(saved):
    """They were found for hours that the plan now covers itself (issue 49), so a search starts without them."""
    _propose(saved, [_row(required=25.0)])
    _loop(saved, Script(saved, proposals=[[]]))
    assert cic.get_cuts(saved)["new_search"] is False
    path = cic._cuts_path(saved)
    data = json.loads(path.read_text())
    data["found_for"]["rules"].pop(ce.PLAN_RULE_KEY)
    path.write_text(json.dumps(data))
    out = cic.get_cuts(saved)
    assert (out["origin"]["state"], out["origin"]["changed"], out["new_search"]) == ("earlier_site", ["rules"], True)


def test_a_stop_ends_the_loop_after_the_trial_in_hand(saved):
    _propose(saved, [_row(required=20.0)])
    stop = threading.Event()
    script = Script(saved, proposals=[[_row(required=30.0)], [_row(required=40.0)]])
    real_rerun = script.rerun
    script.rerun = lambda p: (real_rerun(p), stop.set())[0]
    out = _loop(saved, script, stop=stop)
    assert len(out["trials"]) == 1 and out["stopped"] == "stopped by the user"


# ── taking cuts back ────────────────────────────────────────────────────────


def test_a_cut_can_be_removed_and_all_cleared(saved):
    _propose(saved, [_row(), _row(kind="droop_gain", required=9.0, current=5.0, hour=1)])
    _loop(saved, Script(saved, proposals=[[]]))
    cic.remove_cut(saved, period=2030, hour=0, kind="inertia")
    assert [c["kind"] for c in cic.get_cuts(saved)["applied"]] == ["droop_gain"]
    cic.clear_cuts(saved)
    assert not (project_registry.project_dir(saved) / cic.CUTS_FILE).exists()
    assert cic.get_cuts(saved)["applied"] == [] and cic.get_cuts(saved)["trials"] == []


def test_removing_a_cut_that_is_not_applied_is_a_404(saved):
    with pytest.raises(HTTPException) as exc:
        cic.remove_cut(saved, period=2030, hour=0, kind="inertia")
    assert exc.value.status_code == 404


# ── the apply job: the loop in a thread, the solve through the queue ────────


import time  # noqa: E402
from types import SimpleNamespace  # noqa: E402


def _ready(project, island_constraints=True, settings=True):  # noqa: F811
    d = project_registry.project_dir(project)
    (d / "solver_config.json").write_text(json.dumps({"island_constraints": island_constraints}))
    if settings:
        (ce.campus_dir(project) / ce.SETTINGS_FILE).write_text(json.dumps({"k": 1, "invest": False}))


def _wait_done(project, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rec = cic.apply_status(project)
        if rec and rec["state"] != "running":
            return rec
        time.sleep(0.02)
    raise AssertionError("the apply job did not finish")


def test_the_job_is_refused_when_the_solve_would_not_read_the_cuts(saved):
    _propose(saved, [_row()])
    _ready(saved, island_constraints=False)
    with pytest.raises(HTTPException) as exc:
        cic.start_apply_job(saved, user_id=None)
    assert exc.value.status_code == 422 and "island constraints" in exc.value.detail
    assert cic.apply_status(saved) is None


def test_the_job_is_refused_without_a_campus_run_to_rerun(saved):
    _propose(saved, [_row()])
    _ready(saved, settings=False)
    with pytest.raises(HTTPException) as exc:
        cic.start_apply_job(saved, user_id=None)
    assert exc.value.status_code == 422 and "campus study" in exc.value.detail


def test_the_job_is_refused_with_nothing_to_apply(saved):
    _propose(saved, [])
    _ready(saved)
    with pytest.raises(HTTPException) as exc:
        cic.start_apply_job(saved, user_id=None)
    assert exc.value.status_code == 422 and "Nothing to apply" in exc.value.detail
    assert cic.apply_status(saved) is None
    _propose(saved, [], bridge=[{"hour": 5, "ok": False}])
    with pytest.raises(HTTPException, match="No new cut is proposed for: stored energy of “UPS1” at hour 5 of 2030"):
        cic.start_apply_job(saved, user_id=None)


def test_the_cuts_of_a_plan_from_before_a_corrected_solve_are_refused(saved, monkeypatch):
    """They fix hours that the plan of today may not fail in (issue 49). An edited input is no reason to refuse."""
    from services import saved_solve
    from services.provenance_graph import runs

    _propose(saved, [_row()])
    _ready(saved)
    monkeypatch.setattr(cic, "_queue_solve", lambda project, user_id, stop: 2000.0)
    monkeypatch.setattr(cic, "_rerun", lambda project, settings: _propose(project, []))

    def judged(reason):
        def require(*_):
            raise saved_solve.out_of_date("Site", reason)

        monkeypatch.setattr(saved_solve, "require", require)

    judged(runs.RULES_CHANGED)
    with pytest.raises(HTTPException) as exc:
        cic.start_apply_job(saved, user_id=None)
    assert exc.value.status_code == 409 and "run the campus study again" in exc.value.detail["message"]
    assert cic.apply_status(saved) is None and not cic.get_cuts(saved)["applied"]
    judged(runs.CHANGED)
    cic.start_apply_job(saved, user_id=None)
    assert _wait_done(saved)["state"] == "done"


def test_the_cuts_of_an_older_run_stay_refused_after_a_new_solve(saved):
    """The plan is up to date again; the campus run still read the one before it."""
    _propose(saved, [_row()])
    _ready(saved)
    path = ce.campus_dir(saved) / "run" / D.FREQ_SUMMARY_JSON
    summary = json.loads(path.read_text())
    for held in ({}, {ce.PLAN_RULE_KEY: "before"}):
        path.write_text(json.dumps({**{k: v for k, v in summary.items() if k != ce.PLAN_RULE_KEY}, **held}))
        with pytest.raises(HTTPException) as exc:
            cic.start_apply_job(saved, user_id=None)
        assert exc.value.status_code == 422 and exc.value.detail["error_kind"] == "campus_cuts_out_of_date"
        assert "Run the campus study again" in exc.value.detail["message"]
    # What the run itself records is taken.
    ce._record_plan_rule(path.parent)
    assert json.loads(path.read_text()) == summary
    assert cic._cuts_to_apply(saved, [])


def test_the_job_runs_the_loop_and_records_its_end(saved, monkeypatch):
    _propose(saved, [_row()])
    _ready(saved)
    reruns = []
    monkeypatch.setattr(cic, "_queue_solve", lambda project, user_id, stop: 2000.0)
    monkeypatch.setattr(cic, "_rerun", lambda project, settings: (reruns.append(settings), _propose(project, []))[0])
    rec = cic.start_apply_job(saved, user_id=None)
    assert rec["state"] == "running" and "thread" not in rec
    rec = _wait_done(saved)
    assert rec["state"] == "done" and rec["stopped"] == "all pass" and rec["trials"] == 1
    assert reruns == [{"k": 1, "invest": False}]               # the campus run's own settings
    assert cic.get_cuts(saved)["trials"][0]["objective"] == 2000.0


def test_a_second_job_for_the_project_is_a_409_while_one_runs(saved, monkeypatch):
    _propose(saved, [_row()])
    _ready(saved)
    gate, solving = threading.Event(), threading.Event()

    def solve(project, user_id, stop):
        solving.set()                            # the job has written its cuts by now
        return gate.wait(10) and 1.0

    monkeypatch.setattr(cic, "_queue_solve", solve)
    monkeypatch.setattr(cic, "_rerun", lambda project, settings: _propose(project, []))
    cic.start_apply_job(saved, user_id=None)
    assert solving.wait(10)
    try:
        with pytest.raises(HTTPException) as exc:
            cic.start_apply_job(saved, user_id=None)
        assert exc.value.status_code == 409
    finally:
        gate.set()
    _wait_done(saved)


def test_cancel_stops_the_loop_after_the_trial_in_hand(saved, monkeypatch):
    _propose(saved, [_row(required=20.0)])
    _ready(saved)
    gate = threading.Event()
    proposals = iter([[_row(required=30.0)], [_row(required=40.0)]])

    def solve(project, user_id, stop):
        gate.wait(10)
        return 1.0

    monkeypatch.setattr(cic, "_queue_solve", solve)
    monkeypatch.setattr(cic, "_rerun", lambda project, settings: _propose(project, next(proposals)))
    cic.start_apply_job(saved, user_id=None)
    cic.cancel_apply_job(saved)
    gate.set()
    rec = _wait_done(saved)
    assert rec["state"] == "cancelled" and rec["trials"] == 1


def test_a_failed_solve_fails_the_job_with_its_reason(saved, monkeypatch):
    _propose(saved, [_row()])
    _ready(saved)

    def boom(project, user_id, stop):
        raise RuntimeError("the hub solve ended failed: infeasible")

    monkeypatch.setattr(cic, "_queue_solve", boom)
    cic.start_apply_job(saved, user_id=None)
    rec = _wait_done(saved)
    assert rec["state"] == "failed" and "infeasible" in rec["error"]


@pytest.mark.parametrize("refusal, words", [
    ({"error_kind": "k", "message": "The saved results are out of date."}, "The saved results are out of date."),
    ({"error_kind": "k"}, "{'error_kind': 'k'}"),
])
def test_a_refused_study_fails_the_job_in_words(saved, monkeypatch, refusal, words):

    _propose(saved, [_row()])
    _ready(saved)

    def refuse(project, user_id, stop):
        raise HTTPException(409, refusal)

    monkeypatch.setattr(cic, "_queue_solve", refuse)
    cic.start_apply_job(saved, user_id=None)
    rec = _wait_done(saved)
    assert rec["state"] == "failed" and rec["error"] == words


def test_the_solve_goes_through_the_queue_with_the_projects_config(saved, monkeypatch):
    from services import solve_queue as sq
    from services.study import runner

    _ready(saved)
    seen = {}
    job = SimpleNamespace(status="completed", objective=1234.5, error=None)

    def enqueue_unique(name, **kw):
        seen.update(name=name, **kw)
        return job, True

    monkeypatch.setattr(sq.solve_queue, "enqueue_unique", enqueue_unique)
    monkeypatch.setattr(runner, "_wait", lambda j, stop: None)
    assert cic._queue_solve(saved, 7, threading.Event()) == 1234.5
    d = project_registry.project_dir(saved)
    assert seen["name"] == saved.name and seen["storage_dir"] == str(d)
    assert seen["project_key"] == project_registry.registry_key(saved)
    assert json.loads(seen["solver_config_json"]) == {"island_constraints": True}
    assert seen["enqueued_by_user_id"] == 7
    job.status, job.error = "failed", "infeasible"
    with pytest.raises(RuntimeError, match="infeasible"):
        cic._queue_solve(saved, 7, threading.Event())



def test_the_solve_never_waits_on_another_job_of_the_project(saved, monkeypatch):
    """#303 review: a campus job (a GFM search) holding the queue is not the
    hub solve; the trial fails with why, it never waits on that job."""
    from services import solve_queue as sq
    from services.study import runner

    _ready(saved)
    other = SimpleNamespace(kind="campus", status="running", objective=None, error=None)
    monkeypatch.setattr(sq.solve_queue, "enqueue_unique", lambda name, **kw: (other, False))
    monkeypatch.setattr(runner, "_wait", lambda j, stop: pytest.fail("never waits on another job"))
    with pytest.raises(RuntimeError, match="already has a campus job"):
        cic._queue_solve(saved, 7, threading.Event())


# ── the routes ──────────────────────────────────────────────────────────────


from db.models import Project  # noqa: E402
from tests.test_campus_island_service import hub  # noqa: E402,F401
from tests.test_worksheet_foreign_lock import _is_lock_refusal, same_org_other_user  # noqa: E402,F401

_BASE = "/api/campus-electrical/Router Hub/island/cuts"


@pytest.mark.parametrize("method, path, function, status, expected_kw", [
    ("get", "", "get_cuts", 200, {}),
    ("post", "/apply", "start_apply_job", 202, {"user_id": "user"}),
    ("get", "/apply", "apply_status", 200, {}),
    ("post", "/apply/cancel", "cancel_apply_job", 200, {}),
    ("delete", "/2030/3/inertia", "remove_cut", 200, {"period": 2030, "hour": 3, "kind": "inertia"}),
    ("delete", "", "clear_cuts", 200, {}),
])
def test_each_cut_route_calls_its_service_function_with_the_row(client, hub, seeded_identity, monkeypatch,  # noqa: F811
                                                               method, path, function, status, expected_kw):
    calls = []
    monkeypatch.setattr(cic, function, lambda *a, **kw: calls.append((a, kw)) or {"ok": function})
    resp = getattr(client, method)(f"{_BASE}{path}")
    assert resp.status_code == status, resp.text
    assert resp.json() == {"ok": function}
    (args, kw), = calls
    assert isinstance(args[0], Project) and args[0].name == "Router Hub"
    if expected_kw.get("user_id") == "user":
        expected_kw = {"user_id": seeded_identity["user_id"]}
    assert kw == expected_kw


def test_a_cut_kind_off_the_contract_is_422_before_the_service(client, hub, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cic, "remove_cut", lambda *a, **kw: pytest.fail("not reached"))
    assert client.delete(f"{_BASE}/2030/3/damping").status_code == 422


def test_the_cut_writes_are_refused_under_another_users_lock_and_the_reads_are_not(
        client, hub, same_org_other_user, monkeypatch):  # noqa: F811
    for function in ("get_cuts", "start_apply_job", "apply_status", "cancel_apply_job", "remove_cut",
                     "clear_cuts"):
        monkeypatch.setattr(cic, function, lambda *a, **kw: {"ok": True})
    assert client.post("/api/projects/Router Hub/lock").status_code == 200
    other = same_org_other_user
    for method, path in (("post", "/apply"), ("post", "/apply/cancel"), ("delete", "/2030/3/inertia"),
                         ("delete", "")):
        resp = getattr(other, method)(f"{_BASE}{path}")
        assert _is_lock_refusal(resp), (method, path, resp.status_code, resp.text)
    for path in ("", "/apply"):
        assert other.get(f"{_BASE}{path}").status_code == 200


# ── closing the mutation survivors ──────────────────────────────────────────


def test_a_proposed_cut_equal_to_an_applied_one_is_not_added_again(saved):
    _propose(saved, [_row(required=25.0)])
    _loop(saved, Script(saved, proposals=[[]]))
    _propose(saved, [_row(required=25.0)])
    with pytest.raises(HTTPException) as exc:
        _loop(saved, Script(saved, proposals=[]))
    assert "Nothing to apply" in exc.value.detail


def test_of_two_proposed_cuts_at_one_hour_and_kind_the_tighter_is_applied(saved):
    _propose(saved, [_row(required=25.0), _row(required=30.0), _row(required=20.0)])
    script = Script(saved, proposals=[[]])
    _loop(saved, script)
    assert [c["required"] for c in script.calls[0][1]] == [30.0]


def test_the_verdict_counts_hours_not_cuts(saved):
    _propose(saved, [_row()])
    script = Script(saved, proposals=[[_row(required=40.0), _row(kind="droop_gain", required=9.0, current=5.0),
                                       _row(hour=2, required=30.0)]], objectives=[1.0, 2.0])
    script.proposals.append([])
    out = cic.apply_loop(saved, solve=script.solve, rerun=script.rerun, stop_event=threading.Event())
    assert out["trials"][0]["verdict"] == "fails in 2 hours"


def test_the_cut_contract_is_gridspines():
    """pypsa-gui keeps the contract as literals (a frozen build may lack
    gridspine); they are gridspine's own."""
    from gridspine.drivers import campus_study as cs
    from gridspine.static import frequency as F
    from services.solver.island import CUT_KINDS

    assert cic.CUT_COLUMNS == F.CUT_COLUMNS
    assert cic.FREQ_CUTS_CSV == cs.FREQ_CUTS_CSV
    assert cic.FREQ_CUTS_SUMMARY_JSON == cs.FREQ_CUTS_SUMMARY_JSON
    assert set(CUT_KINDS) == set(F.CUT_KINDS)
    assert F.CUT_SCENARIOS == ("seamless",)       # the scenarios the hub LP has 0⁺ rows for


# ── a trial refreshes the campus file's ratings (owner, 2026-10-14) ─────────


import yaml  # noqa: E402

from tests.test_campus_electrical_service import hub_network  # noqa: E402


def _ext_network(bess=10.0, pv2=0.0):
    """The campus service's hub with an extendable BESS and an extendable
    second PV, solved at ``bess`` and ``pv2`` MW."""
    n = hub_network(priced=True)
    n.storage_units.loc["bess", ["p_nom_extendable", "p_nom_opt"]] = [True, bess]
    n.add("Generator", "pv2", bus="mv", carrier="solar", p_nom_extendable=True, p_nom_opt=pv2)
    return n


@pytest.fixture
def ext_hub(user_and_db):  # noqa: F811
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Refresh Hub")
    _ext_network().export_to_netcdf(str(project_registry.ensure_project_dir(row) / "network.nc"))
    ce.draft(row)
    return row


def _resolve(project, **sizes):
    """As a trial's re-solve leaves the hub: the extendables at new sizes."""
    _ext_network(**sizes).export_to_netcdf(str(project_registry.project_dir(project) / "network.nc"))


def _campus(project):
    return yaml.safe_load((ce.campus_dir(project) / ce.CAMPUS_FILE).read_text())["campus"]


def test_a_refresh_copies_the_resolved_ratings_into_the_campus_file(ext_hub):
    _resolve(ext_hub, bess=20.0)
    refreshed = cic.refresh_ratings(ext_hub)
    bess = _campus(ext_hub)["units"]["BESS"]
    assert bess["p_mw"]["value"] == pytest.approx(20.0)
    assert bess["e_mwh"]["value"] == pytest.approx(40.0)          # max_hours 2
    assert bess["s_mva"]["value"] == pytest.approx(20.0 / 0.95)
    assert {(r["unit"], r["field"]) for r in refreshed} == {("BESS", "p_mw"), ("BESS", "e_mwh"), ("BESS", "s_mva")}
    p_mw = next(r for r in refreshed if r["field"] == "p_mw")
    assert (p_mw["from"], p_mw["to"]) == (pytest.approx(10.0), pytest.approx(20.0))


def test_a_lumped_unit_the_user_renamed_is_still_refreshed_by_its_pypsa_name(ext_hub):
    """DC 14b: one unit on each side is matched by pypsa_name, as before;
    only an element split over several units is matched by campus id."""
    spec = yaml.safe_load((ce.campus_dir(ext_hub) / ce.CAMPUS_FILE).read_text())
    units = spec["campus"]["units"]
    units["STORE_A"] = units.pop("BESS")
    ce.save_campus(ext_hub, yaml.safe_dump(spec, sort_keys=False))
    _resolve(ext_hub, bess=20.0)
    refreshed = cic.refresh_ratings(ext_hub)
    after = _campus(ext_hub)["units"]
    assert "BESS" not in after and after["STORE_A"]["p_mw"]["value"] == pytest.approx(20.0)
    assert {r["unit"] for r in refreshed} == {"STORE_A"}

def test_a_unit_the_solve_newly_builds_is_added(ext_hub):
    assert "PV2" not in _campus(ext_hub)["units"]                  # built at 0 MW in the first draft
    _resolve(ext_hub, pv2=5.0)
    refreshed = cic.refresh_ratings(ext_hub)
    pv2 = _campus(ext_hub)["units"]["PV2"]
    assert pv2["pypsa_name"] == "pv2" and pv2["p_mw"]["value"] == pytest.approx(5.0)
    assert {"unit": "PV2", "added": True} in [{k: r[k] for k in ("unit", "added")} for r in refreshed]


@pytest.mark.parametrize("mw", [0.0, 1.4e-14])
def test_a_unit_the_new_solve_does_not_build_is_named_and_kept(ext_hub, mw):
    """E6-09: its data stays for a later solve; the study counts it out of service (``campus_hourly``)."""
    before = _campus(ext_hub)["units"]["BESS"]
    _resolve(ext_hub, bess=mw)
    refreshed = cic.refresh_ratings(ext_hub)
    assert refreshed == [{"unit": "BESS", "built": False,
                          "reason": "this solve does not build bess, so the study counts it out of service"}]
    assert _campus(ext_hub)["units"]["BESS"] == before


def test_a_remainder_of_the_solver_adds_no_unit(ext_hub):
    _resolve(ext_hub, pv2=1.4e-14)
    assert cic.refresh_ratings(ext_hub) == []
    assert "PV2" not in _campus(ext_hub)["units"]


def test_the_users_own_edits_survive_a_refresh(ext_hub):
    """A relay the user added, a transformer value and a BESS fault-current
    value they set from a datasheet: none is a rating, so all stay."""
    spec = yaml.safe_load((ce.campus_dir(ext_hub) / ce.CAMPUS_FILE).read_text())
    campus = spec["campus"]
    trafo = next(iter(campus["transformers"]))
    campus["transformers"][trafo]["vk_percent"] = {"value": 10.0, "source": "datasheet"}
    campus["units"]["BESS"]["k_sc"] = {"value": 1.5, "source": "datasheet"}
    campus["relays"] = [{"name": "R1", "branch": trafo, "fault_bus": "MV", "timing": "time_delayed",
                         "i_pickup_ka": {"value": 0.5, "source": "datasheet"}}]
    ce.save_campus(ext_hub, yaml.safe_dump(spec, sort_keys=False))
    _resolve(ext_hub, bess=20.0)
    cic.refresh_ratings(ext_hub)
    after = _campus(ext_hub)
    assert after["transformers"][trafo]["vk_percent"] == {"value": 10.0, "source": "datasheet"}
    assert after["units"]["BESS"]["k_sc"] == {"value": 1.5, "source": "datasheet"}
    assert after["relays"] == campus["relays"]
    assert after["units"]["BESS"]["p_mw"]["value"] == pytest.approx(20.0)


def test_an_unchanged_hub_refreshes_nothing_and_leaves_the_file_as_it_was(ext_hub):
    before = (ce.campus_dir(ext_hub) / ce.CAMPUS_FILE).read_text()
    assert cic.refresh_ratings(ext_hub) == []
    assert (ce.campus_dir(ext_hub) / ce.CAMPUS_FILE).read_text() == before


def test_a_trial_records_what_it_refreshed(saved):
    _propose(saved, [_row()])
    script = Script(saved, proposals=[[]])
    real = script.rerun
    script.rerun = lambda p: (real(p), [{"unit": "BESS", "field": "p_mw", "from": 10.0, "to": 20.0}])[1]
    out = _loop(saved, script)
    assert out["trials"][0]["refreshed"] == [{"unit": "BESS", "field": "p_mw", "from": 10.0, "to": 20.0}]


NO_FLOW_HOURS = [{"why": "the island load flow does not hold: did not settle", "hours": 2, "first": [2030, 1]}]
NO_FLOW_SAID = ("2 hours were not fully checked because the island load flow does not hold (did not settle), first at hour 1 of 2030."
                " Fix the island load flow first, then run the campus study again.")


@pytest.mark.parametrize("summary, said", [
    ({"hours_complete": 3, "hours_total": 3, "not_checked": []}, ""),
    ({"hours_complete": 1, "hours_total": 3, "not_checked": NO_FLOW_HOURS},
     f"Every event was judged at 1 of 3 hours, so more cuts may be needed. {NO_FLOW_SAID}"),
    ({"hours_complete": 1, "hours_total": 3},
     "Every event was judged at 1 of 3 hours, so more cuts may be needed. "
     "Why the other hours were not fully checked is not recorded."),
    ({"hours_complete": 0, "hours_total": 2, "not_checked": NO_FLOW_HOURS},
     f"At no hour was every event judged, so whether the cuts are enough is not known. {NO_FLOW_SAID}")])
def test_the_cuts_say_at_which_hours_one_may_be_missing(saved, summary, said):
    _propose(saved, [])
    (ce.campus_dir(saved) / "run" / cic.FREQ_CUTS_SUMMARY_JSON).write_text(json.dumps(summary))
    assert cic.get_cuts(saved)["hours_note"] == said


@pytest.mark.parametrize("text", [None, "{", "[]", "{}", '{"hours_complete": 4, "hours_total": 3}',
                                  '{"hours_complete": true, "hours_total": 1}', '{"hours_complete": 1, "hours_total": true}', '{"hours_complete": 0, "hours_total": 0}'])
def test_cuts_without_a_readable_summary_say_that_the_hours_are_not_recorded(saved, text):
    _propose(saved, [])
    if text is not None:
        (ce.campus_dir(saved) / "run" / cic.FREQ_CUTS_SUMMARY_JSON).write_text(text)
    assert cic.get_cuts(saved)["hours_note"].startswith("At how many hours every event was judged is not recorded")


def test_no_campus_run_has_no_note_on_the_hours(saved):
    assert cic.get_cuts(saved)["hours_note"] == ""


def test_what_ran_without_a_flow_is_not_judged_with_its_reason(saved):
    note = f"{F.NOT_CHECKED}: {F.NOT_VIABLE_CLOSED}: did not settle"
    verdict, _ = _after(saved, planned=[{"hour": 5, "feasible": None, "note": note}],
                        bridge=[{"hour": 5, "ok": None, "e_mwh": 1.0, "note": note}])
    assert not verdict.startswith("pass")
    assert "Planned islanding (E6) not judged" in verdict
    assert verdict.count("because the island load flow does not hold (did not settle)") >= 2


def test_a_result_that_is_empty_without_a_reason_is_not_judged(saved):
    verdict, _ = _after(saved, planned=[{"hour": 5, "feasible": None}])
    assert "lanned islanding (E6) not judged at hour 5 of 2030" in verdict and "because" not in verdict


def test_the_words_load_in_a_build_without_the_engine():
    """Their patterns must not read gridspine as the module loads: ``judge`` answers 503 there."""
    import subprocess
    import sys

    code = ("import sys; sys.modules['gridspine'] = None\n"
            "from services import campus_island_verdict as v\n"
            "assert v.F is None\n"
            "assert 'not recorded' in v.not_checked_words([{'why': 'w', 'hours': 1, 'first': [2030, 0]}])")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).parents[1])
    assert run.returncode == 0, run.stderr
# with "ups_bridged" studied, whose restart (E4) judges the time after it
@pytest.mark.parametrize("mark, told", [
    ({"state": "not_held", "why": "x"}, f". {held_reserves.NOT_HELD_TEXT} Why: X"),
    (None, f". {held_reserves.UNKNOWN_TEXT.rstrip('.')}")])
@pytest.mark.parametrize("ok, head", [(True, "pass"), (False, "fails in 1 hour. No new cut is proposed for: load step (E2) at hour 5 of 2030")])
def test_the_verdict_says_when_the_hours_it_judged_are_run_without_the_reserves(saved, mark, told, ok, head):
    """FIXED-RESERVES-1. It opens and fails nothing: the hours are judged as they are run."""
    from services import campus_island_verdict

    _propose(saved, [], events=[_event("E2", hour=5, ok=ok), _event("E4", hour=5, scenario="ups_bridged", ok=True)])
    run = ce.campus_dir(saved) / "run"
    (run / held_reserves.RUN_FILE).write_text(json.dumps(mark))
    found = campus_island_verdict.judge(run)
    assert found.verdict == head + told
    assert found.passes is ok


def _with_time(project, mark, fuel=None, **kw):
    """The verdict of a run whose plan has ``mark``, for 24 h without the grid."""
    from services import campus_island_verdict

    _propose(project, [], **kw)
    run = ce.campus_dir(project) / "run"
    (run / held_reserves.RUN_FILE).write_text(json.dumps(mark))
    settings = _config()
    settings["requirements"]["sustained_h"]["value"] = 24.0
    if fuel is not None:
        settings["requirements"]["fuel_autonomy_h"] = {"value": fuel, "source": "assumed"}
    (run / "island_config.json").write_text(json.dumps(settings))
    return campus_island_verdict.judge(run)


SEAMLESS = {"events": [_event("E1", hour=5, ok=True)]}
PLANNED = {"events": [], "planned": [{"hour": 5, "feasible": True}]}
OPEN_TIME = "whether the site can run without the grid for the 24 h asked is not checked"
SWITCH_ON = (". To have the time checked, switch on “Island limits in the optimisation” (Solver settings › Off-grid "
             "constraints, in Expert), then run the optimisation and this check again")


@pytest.mark.parametrize("kw", [SEAMLESS, PLANNED])
@pytest.mark.parametrize("mark", [{"state": "not_held", "why": "x"}, {"state": "wrong_settings"}, {"state": "off"}, None])
def test_how_long_the_site_runs_without_the_grid_is_left_open_without_the_reserves(saved, mark, kw):
    """No event of these scenarios asks for it, and nothing in the plan holds it."""
    found = _with_time(saved, mark, **kw)
    # what helps: the switch only where it is off
    told = OPEN_TIME + (SWITCH_ON if mark == {"state": "off"} else "")
    assert not found.passes and found.unjudged == [told] and not found.fails
    assert not found.verdict.startswith("pass") and told[1:] in found.verdict
    assert found.record["not_judged"] == [told]


def test_the_open_time_names_the_fuel_store(saved):
    found = _with_time(saved, None, fuel=48.0, **SEAMLESS)
    assert found.unjudged == ["whether the site can run without the grid for the 24 h asked, and whether its fuel lasts "
                              "for the 48 h asked, is not checked. This check does not look at the fuel; Readiness › Grid "
                              "readiness says what is known about it"]


def test_the_open_time_is_said_without_hours_where_the_runs_settings_cannot_be_read(saved):
    from services import campus_island_verdict

    _with_time(saved, None, **SEAMLESS)
    run = ce.campus_dir(saved) / "run"
    for write in (lambda p: p.write_text("{"), lambda p: p.unlink()):
        write(run / "island_config.json")
        assert campus_island_verdict.judge(run).unjudged == [
            "whether the site can run without the grid for the time asked is not checked"]


@pytest.mark.parametrize("mark, kw", [
    ({"state": "held"}, SEAMLESS), ({"state": "held"}, PLANNED),
    ({"state": "not_held", "why": "x"},
     {"events": [_event("E1", hour=5, ok=True), _event("E4", hour=5, scenario="ups_bridged", ok=True)]})])
def test_the_time_without_the_grid_is_not_open_where_the_plan_holds_it_or_a_restart_judges_it(saved, mark, kw):
    assert _with_time(saved, mark, **kw).passes
