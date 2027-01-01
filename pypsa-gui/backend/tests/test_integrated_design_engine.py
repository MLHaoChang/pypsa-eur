# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The whole run on a small site: one load of 10 MW, a grid connection that is out a tenth of the time, and spare
engines on offer. Every expected figure is worked out by hand."""

from __future__ import annotations

import dataclasses
import json
import re
import shutil
import threading
import types
from pathlib import Path

import numpy as np
import pypsa
import pytest

import project_templates.eh_templates as T
from services.adequacy import mc, ram_inputs
from services.adequacy.island_config import SIDECAR_NAME, load_island_config, validate
from services.integrated_design import candidates, engine, inputs, job, store, words
from services.integrated_design import contracts as C
from services.integrated_design import (
    grid_checks,
    input_values,
    known_effects,
    normal_operation,
    search,
)
from services.integrated_design.store import Now
from services.solver_service import SolverConfig

ASSUMED = C.Source(C.ASSUMED, "a test")
SPARE = C.UnitSet({"spare": 1})
YEAR = 8760


def hours(limit, subject=C.ALL_LOAD, **more):
    return C.Target("lole", subject, "<=", limit, "h/yr", ASSUMED, **more)


def share(limit):
    return C.Target("eens_share", C.ALL_LOAD, "<=", limit, C.SHARE, ASSUMED, share_of=C.OF_DEMAND)  # fmt: skip


def site(q=0.1, spare_cost=1.0, most=20.0, **own):
    """A day that stands for the year. ``own``: other values of the engine on offer, which is cheaper to run than the
    grid and so never has to start."""
    n = pypsa.Network()
    n.set_snapshots(range(24))
    n.snapshot_weightings.loc[:] = 365.0
    for bus in ("far", "main"):
        n.add("Bus", bus, carrier="AC")
    n.add("Generator", "utility", bus="far", p_nom=50.0, marginal_cost=60.0)
    n.add("Link", "tie", bus0="far", bus1="main", p_nom=20.0)
    n.links["eh_role"] = "grid_import"
    n.links["outage_rate_value"], n.links["mttr_hours"] = q, 12.0
    n.links["outage_rate_basis"] = "FOR"
    n.add("Load", "plant", bus="main", p_set=10.0)
    data = dict(outage_rate_value=0.05, mttr_hours=24.0, outage_rate_basis="FOR")
    n.add(
        "Generator",
        "spare",
        bus="main",
        carrier="an engine",
        p_nom_extendable=True,
        p_nom_max=most,
        p_nom_mod=10.0,
        marginal_cost=spare_cost,
        capital_cost=1000.0,
        **{**data, **own},
    )
    return n


class Run:
    def __init__(self):
        self.steps, self.told, self.stop = [], [], threading.Event()

    def begin(self, step):
        self.steps.append(step)

    def progress(self, *at):
        self.told.append(at)

    def stopped(self):
        return False

    def check(self):
        pass


def config(**more):
    return SolverConfig(finance={"currency_year": 2030}, **more)


def design(folder, n, *targets, cfg=None, run=None):
    cfg = cfg or config()
    taken = types.SimpleNamespace(
        network=n,
        solver_config=cfg,
        grid_code={"id": "a_code", "profile": {}},
        network_fingerprint="net",
        files=inputs.files(folder),
        pins={
            inputs.SETTINGS: "s",
            inputs.OUTAGE_INPUTS: "o",
            inputs.RULES: "r",
            inputs.GRID_CODE: "g",
        },
    )
    goal = C.Goal(C.CAPEX, targets or (hours(150.0),))
    return engine.design(taken, folder, goal, run or Run())


#: What the grid checks were asked for, a call each. The study itself has its own tests.
ASKED = []


def checked(n, cfg, island, folder, code, pin, of, *, stop, **_):
    ASKED.append(types.SimpleNamespace(network=n, code=code, island=island))
    rule = C.Pinned("a test", "x")
    passed = C.Check("one", "One", C.PASS, "", "a test", ASSUMED, assumed=())
    grid_code = C.Pinned(code["id"], pin) if code else None
    left = C.LeftOut("screen", "A screen", C.WORSE)
    return C.Compliance(of, C.PASS, (passed,), grid_code, rule), (left,)


@pytest.fixture(scope="module", autouse=True)
def no_study():
    with pytest.MonkeyPatch.context() as m:
        m.setattr(grid_checks, "run", checked)
        yield


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    """A run whose goal one engine reaches, and what it told on its way."""
    run = Run()
    return design(tmp_path_factory.mktemp("p"), site(), run=run), run


def figure(row, index="lole"):
    return next(i for i in row.indices if i.index == index)


def ids(row):
    return {x.id for x in figure(row).held_back}


# --- the answer -----------------------------------------------------------------------------------------------------


def test_the_cheapest_set_that_reaches_the_goal(plain):
    """The connection alone: a tenth of the year. With an engine that fails a twentieth of it: 43.8 h."""
    r = plain[0].result
    up = r.upgrade
    assert (up.count, up.of, up.outcome) == (3, 3, C.PROVEN)
    assert up.row.units == SPARE and up.confirmed.goal_state == C.REACHED
    assert figure(r.baseline.result).value == pytest.approx(876, rel=0.05)
    assert figure(up.confirmed).value == pytest.approx(43.8, rel=0.08)
    assert figure(up.confirmed, "eens").value == pytest.approx(438, rel=0.08)
    assert r.baseline.result.goal_state == C.NOT_REACHED
    assert r.verdict.state == C.NOT_VALIDATED


def test_the_result_can_be_stored_and_told(plain, tmp_path):
    r = plain[0].result
    assert C.Result.from_dict(json.loads(json.dumps(r.to_dict()))) == r
    told = words.view(store.Design(store.CURRENT, r, "2026-01-01T00:00:00Z"), 50)
    json.dumps(told, allow_nan=False)
    assert told["answer"]["marks"]


def test_the_run_goes_through_its_steps(plain):
    """The first one begins before the engine does (``job.execute``)."""
    done, run = plain
    assert run.steps == [C.UPGRADE, C.COMPLIANCE]
    assert run.told[-1] == (3, 3)
    assert done.left_out == {}
    assert [s.status for s in done.result.steps] == [C.DONE, C.DONE, C.NOT_RUN, C.DONE]
    assert done.result.compliance.status == C.PASS
    assert "screen" in {x.id for x in done.result.left_out}
    assert done.result.compliance.grid_code == C.Pinned("a_code", "g")
    assert done.result.verdict.reasons == ("No load flow of the outage states was made",)  # fmt: skip


def test_the_grid_checks_are_of_exactly_the_chosen_set(tmp_path):
    for limit in (150.0, 2000.0):
        row = design(tmp_path, site(), hours(limit)).result.upgrade.row
        there = [x for x in ASKED[-1].network.generators.index if "spare" in x]
        assert len(there) == row.units.counts.get("spare", 0) == (limit == 150.0)
    assert ASKED[-1].island is None


def test_the_grid_checks_get_the_settings_without_the_grid_as_they_were_written(
    tmp_path,
):
    """The study reads them again, and refuses what only reading adds."""
    theirs = Path(T.__file__).parent / "eh_datacenter" / SIDECAR_NAME
    theirs = json.loads(theirs.read_text())
    engine_, load = theirs["units"]["genset_1"], theirs["units"]["cooling"]
    needs = theirs["requirements"]
    del needs["ride_through_storage"]
    needs["genset_redundancy_n"]["value"] = 0
    written = {"units": {"spare": engine_, "plant": load}, "requirements": needs}
    (tmp_path / SIDECAR_NAME).write_text(json.dumps(written))
    r = design(tmp_path, site(), hours(150.0)).result
    assert r.upgrade.row.units.counts == {"spare": 1}
    island = ASKED[-1].island
    name = next(x for x in ASKED[-1].network.generators.index if "spare" in x)
    assert island == {"units": {name: engine_, "plant": load}, "requirements": needs}
    validate(island)


@pytest.mark.parametrize("on", [True, False])
def test_every_set_runs_as_the_projects_rule_asks(tmp_path, monkeypatch, on):
    """So the running cost of a set is that of the dispatch which the grid checks judge."""
    theirs = Path(T.__file__).parent / "eh_datacenter" / SIDECAR_NAME
    theirs = json.loads(theirs.read_text())
    units = {"spare": theirs["units"]["genset_1"], "plant": theirs["units"]["cooling"]}
    needs = theirs["requirements"]
    del needs["ride_through_storage"]
    needs["genset_redundancy_n"]["value"] = 0
    (tmp_path / SIDECAR_NAME).write_text(json.dumps({"units": units, "requirements": needs}))  # fmt: skip
    asked, dispatch = {}, normal_operation.dispatch

    def seen(n, *a, island=None, stop=None, **_):
        there = {x for x in n.generators.index if "spare" in x}
        asked[len(there)] = island and set(island["units"]) == there | {"plant"}
        why = None if there or not on else "WHY"
        found = dispatch(n, *a, stop=stop)
        return dataclasses.replace(found, without_rule=why, impossible=bool(why))

    monkeypatch.setattr(normal_operation, "dispatch", seen)
    r = design(tmp_path, site(), cfg=config(island_constraints=on)).result
    # The site of today keeps no reserve, and the yearly difference says so.
    assert ("reserve_cost" in {x.id for x in r.left_out}) is on
    assert bool(r.baseline.result.breaks) is on
    assert bool(r.upgrade.row.limits) is on
    # With the rows off the settings still go to the dispatch: they say which units are equal and share the work.
    assert asked == dict.fromkeys(asked, True) and {0, 1} <= set(asked)


@pytest.mark.parametrize(
    "status,reason",
    [(C.FAIL, "At least one grid check fails"), (C.OPEN, "Not every grid check")],
)
def test_a_check_that_does_not_pass_is_a_reason(tmp_path, monkeypatch, status, reason):
    def found(*a, **k):
        all_, left = checked(*a, **k)
        x = dataclasses.replace(all_.checks[0], status=status, detail="why")
        return dataclasses.replace(all_, status=status, checks=(x,)), left

    monkeypatch.setattr(grid_checks, "run", found)
    r = design(tmp_path, site()).result
    assert r.compliance.status == status and reason in r.verdict.reasons[1]


def test_a_stop_during_the_grid_checks_ends_the_run(tmp_path, monkeypatch):
    from services import campus_electrical_service as ce

    def aborted(*a, **k):
        raise ce.CampusRunAborted("aborted before size")

    monkeypatch.setattr(grid_checks, "run", aborted)
    with pytest.raises(search.Stopped):
        design(tmp_path, site())


def test_every_solve_of_the_run_can_be_stopped(tmp_path, monkeypatch):
    run, seen, dispatch = Run(), [], normal_operation.dispatch
    n = site()
    n.links.loc["tie", "p_nom"] = 5.0  # so the least-cost plan is solved too

    def watched(*a, stop=None, **kw):
        seen.append(stop)
        return dispatch(*a, stop=stop, **kw)

    monkeypatch.setattr(normal_operation, "dispatch", watched)
    design(tmp_path, n, run=run)
    assert len(seen) == 4 and all(x is run.stop for x in seen)


def test_a_build_without_the_study_says_that_the_checks_were_not_made(tmp_path, monkeypatch):  # fmt: skip
    monkeypatch.setattr(grid_checks, "available", lambda: False)
    done = design(tmp_path, site())
    why = "this build of the app has no campus study"
    assert done.left_out == {C.COMPLIANCE: why}
    assert done.result.compliance.cause == C.MODEL_ABSENT


def test_a_build_without_the_study_runs_a_design_from_a_project(tmp_path, monkeypatch):
    """From what the run takes to the stored result, not with what a test hands to the engine."""
    from services import campus_electrical_service as ce
    from services.project_context import ProjectContext

    monkeypatch.setattr(ce, "CAMPUS_AVAILABLE", False)
    (tmp_path / "metadata.json").write_text(json.dumps({"name": "p"}))
    ctx = ProjectContext(network=site(), storage_dir=str(tmp_path))
    ctx.solver_state["solver_config"] = config()
    goal = C.Goal(C.CAPEX, (hours(150.0),))
    ended = job.execute(
        lambda: ctx,
        tmp_path,
        lambda *_: goal,
        engine.design,
        threading.Event(),
        may_write=lambda: True,
    )
    now = inputs.now(tmp_path, ctx)
    shown = input_values.of(ctx.network, tmp_path)
    got = store.read(tmp_path, dataclasses.replace(now, inputs=shown))
    assert ended == job.COMPLETED, got.attempts
    assert got.state == store.CURRENT, got.because
    assert got.result.compliance.status == C.NOT_RUN


def test_the_faults_that_are_not_simulated_are_on_the_bad_end_only(plain):
    row = plain[0].result.upgrade.confirmed
    i = figure(row)
    assert {s.id for s in i.sized} == {C.SWITCHGEAR, known_effects.TRIP, known_effects.NOT_CLEARED, known_effects.COOLING}  # fmt: skip
    own = i.high - sum(s.adds for s in i.sized)
    assert i.value < own < i.value * 1.1


def test_what_the_first_version_does_not_do_is_in_the_result(plain):
    r = plain[0].result
    there = {x.id for x in r.left_out}
    assert {C.OUTAGE_LOAD_FLOW, C.COVERAGE, "grid_behind"} <= there
    assert "cooling" not in there  # it is a line of the upper end
    assert "full_stores" not in there
    assert r.time.scaled_to_year and r.time.hours == 24
    assert r.money_year == 2030


def test_what_the_start_of_the_storage_leaves_out():
    """Full stores only where the modelled hours are the whole year; separate stretches carry nothing over."""

    def said(size, **more):
        x = mc.MCInputs(units=(), residual=np.ones(size), weights=np.full(size, 8760 / size), periods=(("ALL", 0, size),), nyears=1.0, **more)  # fmt: skip
        return [(o.id, o.effect) for o in engine._storage_left_out(x)]

    assert said(8760) == [("full_stores", C.WORSE)]
    assert said(24) == []
    assert said(48, stretches=(24,)) == [("stretches_alone", C.BETTER)]


@pytest.mark.parametrize("cut, refills, said", [(True, True, "too long to tell how full"), (True, False, "does not settle"), (False, False, "does not settle")])  # fmt: skip
def test_a_range_over_empty_and_full_storage_says_why(tmp_path, monkeypatch, cut, refills, said):  # fmt: skip
    """In the list of what is not counted, and among the reasons of a figure that the battery counts in."""
    n = site(outage_rate_value=0.1, mttr_hours=12.0)
    n.links.loc["tie", "p_max_pu"] = 0.0
    own = dict(outage_rate_value=0.1, mttr_hours=12.0, outage_rate_basis="FOR")
    n.add("Generator", "main", bus="main", p_nom=12.0, carrier="e", **own)
    n.add("StorageUnit", "pack", bus="main", carrier="battery", p_nom=100.0, max_hours=0.4, outage_rate_value=0.0, mttr_hours=1.0)  # fmt: skip
    real = mc.run_up_plan

    def plan(*args, **kw):
        made = real(*args, **kw)
        return made and dataclasses.replace(made, shortened=cut, refills=refills, longest="main")  # fmt: skip

    monkeypatch.setattr(mc, "run_up_plan", plan)
    r = design(tmp_path, n).result
    for there in (r.left_out, figure(r.baseline.result).held_back):
        (x,) = [x for x in there if x.id == "storage_start"]
        assert said in x.text and ("“main”" in x.text) is refills


def test_the_money_of_a_set(tmp_path):
    """The engine runs at 40 instead of 60 €/MWh for 10 MW all year, and costs 10 MW × 1000 € a year."""
    r = design(tmp_path, site(spare_cost=40.0)).result
    row = next(x for x in r.upgrade.simulated if x.units == SPARE)
    assert row.annual_of == C.OF_DIFFERENCE
    assert row.annual_parts[C.OPERATION] == pytest.approx(-20 * 10 * YEAR)
    assert row.annual_parts[C.CAPITAL] == pytest.approx(10_000)
    assert r.baseline.result.annual_cost_eur == 0


def with_battery():
    """The grid is dear for half of the day, so a battery on offer runs every day and its cells wear."""
    n = site()
    n.add("Carrier", "battery")
    n.snapshot_weightings["stores"] = 1.0  # one day, repeated: a full cycle each day
    n.generators_t.marginal_cost["utility"] = [20.0] * 12 + [200.0] * 12
    n.add(
        "StorageUnit",
        "store",
        bus="main",
        carrier="battery",
        p_nom_extendable=True,
        p_nom_max=2.0,
        p_nom_mod=2.0,
        max_hours=4.0,
        cyclic_state_of_charge=True,
        outage_rate_value=0.02,
        mttr_hours=24.0,
        outage_rate_basis="FOR",
    )
    prices = dict(inv_power_overnight=1e5, inv_power_lifetime=20.0)
    prices |= dict(inv_energy_overnight=1.5e5, inv_energy_lifetime=15.0)
    for column, x in prices.items():
        n.storage_units.loc["store", column] = x
    return n


WORN = {"currency_year": 2030, "replacement_rule": "part_lifetimes"}


@pytest.mark.parametrize("years", [1.0, 0.5])
def test_the_wear_of_battery_cells_is_a_part_of_its_own(tmp_path, years):
    """The battery takes 8 MWh a day at 20 and gives them back at 200 EUR/MWh; the rest of the running cost is wear."""
    cfg = SolverConfig(finance=WORN)
    n = with_battery()
    n.snapshot_weightings[["objective", "generators"]] *= years
    r = design(tmp_path, n, cfg=cfg).result
    row = next(x for x in r.upgrade.simulated if x.units.counts == {"store": 1})
    parts = row.annual_parts
    assert parts[C.CELL_WEAR] == pytest.approx(51_072, rel=1e-3)
    assert parts[C.OPERATION] == pytest.approx(-8 * 180 * 365)
    assert sum(parts.values()) == pytest.approx(row.annual_cost_eur)
    assert r.baseline.result.annual_parts[C.CELL_WEAR] == 0
    assert "cell_wear" not in {x.id for x in r.left_out}


def test_wear_that_cannot_be_read_stays_in_the_running_cost_and_is_named(
    tmp_path, monkeypatch
):
    from services.solver import battery_wear

    monkeypatch.setattr(battery_wear, "unreadable", lambda n: True)
    r = design(tmp_path, with_battery(), cfg=SolverConfig(finance=WORN)).result
    row = next(x for x in r.upgrade.simulated if x.units.counts == {"store": 1})
    assert row.annual_parts[C.CELL_WEAR] == 0
    assert row.annual_parts[C.OPERATION] > -8 * 180 * 365 + 1_000
    assert "cell_wear" in {x.id for x in r.left_out}


@pytest.mark.parametrize("component", ["Link", "Store", "Line", "Transformer"])
def test_what_is_not_on_offer_and_has_no_minimum_is_not_there(tmp_path, component):
    n = site()
    ends = dict(bus="main") if component == "Store" else dict(bus0="main", bus1="back")
    n.add("Bus", "back", carrier="AC")
    n.add("Line", "there", bus0="main", bus1="back", s_nom=5.0, x=0.1)
    size = "e_nom" if component == "Store" else "s_nom" if component != "Link" else "p_nom"  # fmt: skip
    data = {f"{size}_extendable": True, f"{size}_max": 5.0, "capital_cost": 1.0}
    n.add(component, "maybe", **ends, **data)
    r = design(tmp_path, n).result
    assert {x.dispatch for x in r.upgrade.simulated} == {C.SERVED}
    assert "not_offered:maybe" in {x.id for x in r.left_out}


def test_a_project_that_no_solve_takes_is_refused_at_the_start(tmp_path, monkeypatch):
    n = site()
    n.add("Generator", "nothing", bus="main", p_nom=0.0)
    looked = []
    monkeypatch.setattr(engine.Judge, "look", lambda *a: looked.append(a))
    with pytest.raises(job.Refused, match="Generator 'nothing' — p_nom must be > 0"):
        design(tmp_path, n)
    assert not looked


def test_a_new_site_without_a_grid_and_without_a_unit(tmp_path):
    """Nothing supplies it until the first unit is built: every hour is short, and all of the demand is missing."""
    n = site()
    n.links.loc["tie", "p_max_pu"] = 0.0
    r = design(tmp_path, n).result
    base = r.baseline.result
    assert r.site.grid == C.GRID_ABSENT and base.dispatch == C.NOT_SERVED
    lost = figure(base, "eens")
    assert (lost.value, lost.high) == (87_600, 87_600) and figure(base).value == 8760
    assert r.upgrade.row.units.counts
    assert C.Result.from_dict(json.loads(json.dumps(r.to_dict()))) == r


def test_a_goal_on_the_share_of_the_demand(tmp_path):
    """438 of 87,600 MWh are half a percent."""
    n = site()
    n.add("Load", "a neighbour's", bus="far", p_set=5.0)
    r = design(tmp_path, n, share(0.01)).result
    i = figure(r.upgrade.confirmed, "eens_share")
    assert r.upgrade.row.units == SPARE
    assert i.value == pytest.approx(0.005, rel=0.1)
    assert i.reference.value == pytest.approx(87_600)
    ratio = 1 / 87_600
    assert sum(s.adds for s in i.sized) == pytest.approx(
        ratio * sum(s.adds for s in figure(r.upgrade.confirmed, "eens").sized)
    )


# --- what keeps an answer open --------------------------------------------------------------------------------------


def test_a_machine_without_failure_data_leaves_the_answer_open(tmp_path):
    n = site()
    n.add("Generator", "old", bus="main", p_nom=0.5, carrier="nothing known")
    r = design(tmp_path, n).result
    assert r.baseline.no_outage_data == ("old",)
    assert "old" in ids(r.baseline.result)
    assert r.upgrade.outcome != C.PROVEN


def test_an_engine_on_offer_without_failure_data_leaves_its_sets_open(tmp_path):
    n = site(outage_rate_value=float("nan"), mttr_hours=float("nan"))
    r = design(tmp_path, n).result
    rows = {x.units: x for x in r.upgrade.simulated}
    assert "spare" in ids(rows[SPARE]) and "spare" not in ids(rows[C.UnitSet()])
    assert rows[SPARE].goal_state == C.NOT_DECIDED


def test_failure_data_that_nobody_entered_is_told_as_assumed(tmp_path):
    n = site()
    n.add("Generator", "old", bus="main", p_nom=0.5, carrier="OCGT")
    r = design(tmp_path, n).result
    i = figure(r.baseline.result)
    assert i.assumed == ("failure data of old",)
    (kept,) = [x for x in i.held_back if x.id == "assumed_data"]
    assert "of “old” are assumed" in kept.text and kept.effect == C.EITHER


@pytest.mark.parametrize(
    "stated, code, said",
    [
        ("", "no_control_stated", "The project does not say"),
        ("none", "no_control", "It has no automatic control"),
        ("automatic", "control_not_counted", "This version does not count that yet"),
    ],
)
def test_what_is_stated_about_a_battery_is_told(tmp_path, stated, code, said):
    n = site()
    n.add("Carrier", "battery")
    n.add("StorageUnit", "store", bus="main", carrier="battery", p_nom=1.0)
    n.storage_units["relief_control"] = stated
    (use,) = design(tmp_path, n).result.baseline.result.batteries
    assert (use.use, use.code) == (C.BATTERY_HELD, code) and said in use.reason


def test_a_goal_that_a_battery_could_reach_is_not_missed(tmp_path):
    """Half the load comes from an engine that is out a fifth of the time, and a battery of the site could cover it."""
    n = site(q=0.001)
    n.links.loc["tie", "p_nom"] = 5.0
    own = dict(bus="main", outage_rate_basis="FOR")
    # The engine has 3 MW to spare, which refill the battery.
    n.add("Generator", "engine", carrier="old", p_nom=8.0, outage_rate_value=0.2, mttr_hours=6.0, **own)  # fmt: skip
    n.add("Carrier", "battery")
    n.add("StorageUnit", "store", carrier="battery", p_nom=5.0, max_hours=100.0, outage_rate_value=0.0, mttr_hours=24.0, **own)  # fmt: skip
    row = design(tmp_path, n, hours(1_000.0)).result.baseline.result
    i = figure(row)
    (helped,) = i.beside
    assert i.value > 1_500 and helped.value < 10
    assert i.low <= helped.value
    assert row.goal_state == C.NOT_DECIDED


def both_needed():
    """The grid brings half of the load, and two equal machines a quarter each."""
    n = site(q=0.0)
    n.links.loc["tie", "p_nom"] = 5.0
    for x in ("one", "two"):
        n.add("Generator", x, bus="main", carrier="pair", p_nom=2.5, outage_rate_value=0.01, mttr_hours=24.0, outage_rate_basis="FOR")  # fmt: skip
    return n


def test_machines_that_fail_together_can_also_lower_the_hours(tmp_path, monkeypatch):
    def base(limit):
        return design(tmp_path, both_needed(), hours(limit)).result.baseline.result

    row = base(100.0)
    i = figure(row)
    assert i.value == pytest.approx((1 - 0.99**2) * 8760, rel=0.1)
    assert row.goal_state == C.NOT_REACHED  # joint failures never take away that much
    raw = i.low / engine.TOGETHER
    assert base(raw * 0.96).goal_state == C.NOT_DECIDED
    monkeypatch.setattr(engine, "_alike", lambda *_: [])
    alone = base(raw * 0.96)
    assert figure(alone).low == pytest.approx(raw)
    assert alone.goal_state == C.NOT_REACHED


def test_common_causes_that_the_project_states_leave_a_miss_open(tmp_path, monkeypatch):
    from services.adequacy import ram_inputs

    monkeypatch.setattr(ram_inputs, "not_modelled_note", lambda _: "stated")
    row = design(tmp_path, both_needed(), hours(100.0)).result.baseline.result
    assert row.goal_state == C.NOT_DECIDED


@pytest.mark.parametrize("cost,idle", [(200.0, True), (1.0, False)])
def test_a_generator_that_stands_still_can_fail_to_start(tmp_path, cost, idle):
    """One that runs in every hour is not started, so only the other keeps the goal open for it."""
    rows = design(tmp_path, site(spare_cost=cost), hours(200.0)).result.upgrade.simulated  # fmt: skip
    kept = {x.units: [h.text for h in figure(x).held_back if h.id == "starts"] for x in rows}  # fmt: skip
    assert kept[C.UnitSet()] == []
    assert ["spare" in x for x in kept[SPARE]] == [True] * idle
    row = next(x for x in rows if x.units == SPARE)
    assert row.goal_state == (C.NOT_DECIDED if idle else C.REACHED)


def test_two_machines_of_one_kind_leave_the_answer_open(tmp_path):
    """Together they can fail of one cause, so a goal that only two reach is not shown as reached."""
    r = design(tmp_path, site(), hours(12.0)).result
    rows = {x.units: x for x in r.upgrade.simulated}
    two = C.UnitSet({"spare": 2})
    assert "alike" not in ids(rows[SPARE]) and rows[SPARE].goal_state == C.NOT_REACHED
    assert figure(rows[two]).high < 12 and rows[two].goal_state == C.NOT_DECIDED
    (kept,) = [x for x in figure(rows[two]).held_back if x.id == "alike"]
    assert (
        "“spare (unit 1)” and “spare (unit 2)”" in kept.text and kept.effect == C.WORSE
    )


def test_one_that_cannot_supply_in_this_run_is_not_among_them(tmp_path):
    n = site()
    n.add("Generator", "old", bus="main", p_nom=0.5, p_max_pu=0.0, carrier="unknown")
    own = dict(outage_rate_value=0.05, mttr_hours=24.0, outage_rate_basis="FOR")
    for name in ("a", "b"):
        n.add(
            "Generator", name, bus="main", p_nom=0.5, p_max_pu=0.0, carrier="e", **own
        )
    r = design(tmp_path, n).result
    assert r.baseline.no_outage_data == ()
    assert r.upgrade.outcome == C.PROVEN


def test_a_connection_that_is_always_open_is_named_in_plain_words(tmp_path):
    n = site()
    n.add("Generator", "own", bus="main", p_nom=20.0, marginal_cost=90.0, carrier="e")
    n.links.loc["tie", "p_max_pu"] = 0.0
    told = [x.text for x in design(tmp_path, n, hours(8000.0)).result.left_out]
    assert (
        "“tie” has no capacity in any hour, so the grid behind it is not counted"
        in told
    )
    assert not [x for x in told if "import Link" in x]


def test_a_refused_check_without_a_reason_says_where_to_look(tmp_path, monkeypatch):
    monkeypatch.setattr(
        normal_operation, "_first_refusal", lambda log: normal_operation.NO_REASON
    )
    n = site()
    n.add("Generator", "nothing", bus="main", p_nom=0.0, carrier="e")
    with pytest.raises(job.Refused, match="“Readiness and run” shows what is wrong"):
        design(tmp_path, n)


def test_settings_without_the_grid_that_cannot_be_read_name_no_file(tmp_path):
    (tmp_path / SIDECAR_NAME).write_text("{broken")
    with pytest.raises(job.Refused, match="running without the grid are not valid") as exc:  # fmt: skip
        design(tmp_path, site())
    assert SIDECAR_NAME not in str(exc.value) and "JSON" not in str(exc.value)


def test_a_row_that_stands_for_several_machines_is_not_decided(tmp_path):
    n = site()
    own = dict(outage_rate_value=0.05, mttr_hours=24.0, outage_rate_basis="FOR")
    n.add("Generator", "three", bus="main", p_nom=3.0, p_nom_mod=1.0, carrier="e", **own)  # fmt: skip
    r = design(tmp_path, n).result
    assert "several:three" in ids(r.upgrade.row)
    assert "“three” stands for 3 machines" in figure(r.upgrade.row).held_back[0].text
    assert r.upgrade.outcome != C.PROVEN


def test_the_machines_of_a_row_are_drawn_one_by_one(tmp_path, monkeypatch):
    """The size of one is in the settings for running without the grid."""
    n = site()
    own = dict(outage_rate_value=0.05, mttr_hours=24.0, outage_rate_basis="FOR")
    n.add("Generator", "three", bus="main", p_nom=15.0, carrier="e", **own)
    (tmp_path / "alone").mkdir()
    whole = design(tmp_path / "alone", n).result.baseline.result
    assert not any(x.startswith("several") for x in ids(whole))
    (said,) = [x.text for x in design(tmp_path / "alone", n).result.left_out if x.id == "unit_sizes"]  # fmt: skip
    assert said.startswith("The result holds if ") and "“three” are one unit" in said
    raw = json.loads((Path(T.__file__).parent / "eh_datacenter" / SIDECAR_NAME).read_text())  # fmt: skip
    unit = next(x for x in raw["units"].values() if x.get("kind") == "genset")
    unit = {**unit, "unit_mw": {"value": 5.0, "source": "user"}}
    del raw["requirements"]["ride_through_storage"]
    raw["requirements"]["genset_redundancy_n"]["value"] = 0
    (tmp_path / SIDECAR_NAME).write_text(json.dumps({**raw, "units": {"three": unit}}))
    split = design(tmp_path, n).result.baseline.result
    assert "several:three" in ids(split)
    assert figure(whole).value == pytest.approx(0.1 * 0.05 * 8760, rel=0.15)
    assert figure(split).value < 0.4 * figure(whole).value
    monkeypatch.setattr(engine, "TOGETHER", 1.0)
    raw = figure(design(tmp_path, n).result.baseline.result).low
    assert figure(split).low == pytest.approx(raw * 0.92)


def test_two_sizes_of_a_unit_on_offer_are_refused(tmp_path):
    n = site()
    n.generators.loc["spare", "p_nom_mod"] = 5.0
    cfg = config()
    cfg.firm_power_unit_mw = {"spare": 4.0}
    with pytest.raises(job.Refused, match="Make them equal"):
        design(tmp_path, n, cfg=cfg)


def test_a_size_that_cannot_be_used_is_refused_in_its_own_words(tmp_path):
    n = site()
    own = dict(outage_rate_value=0.05, mttr_hours=24.0, outage_rate_basis="FOR")
    n.add("Generator", "many", bus="main", p_nom=3.0, p_nom_mod=1e-4, carrier="e", **own)  # fmt: skip
    with pytest.raises(job.Refused, match="Check the unit size"):
        design(tmp_path, n)


@pytest.mark.parametrize(
    "note,key",
    [
        ("not_modelled_note", "common_causes"),
        ("maintenance_note", "maintenance"),
    ],  # fmt: skip
)
def test_what_the_project_states_and_the_run_does_not_count(tmp_path, monkeypatch, note, key):  # fmt: skip
    monkeypatch.setattr(ram_inputs, note, lambda folder, *_: "1 stored")
    r = design(tmp_path, site()).result
    assert key in ids(r.upgrade.row) and r.upgrade.outcome != C.PROVEN


def test_maintenance_windows_are_dates_of_the_modelled_year(tmp_path, monkeypatch):
    assert design(tmp_path, site()).result.time.same_all_year
    monkeypatch.setattr(ram_inputs, "maintenance_note", lambda folder, *_: "3 stored")
    assert not design(tmp_path, site()).result.time.same_all_year


def test_a_battery_of_the_site_is_named_with_its_best_help_beside(tmp_path):
    n = site()
    n.add("StorageUnit", "pack", bus="main", p_nom=10.0, max_hours=4, carrier="battery")
    new = dict(p_nom_extendable=True, p_nom_max=1.0, p_nom_mod=1.0, capital_cost=1.0)
    n.add("StorageUnit", "more", bus="main", max_hours=4, carrier="battery", **new)
    r = design(tmp_path, n).result
    base = r.baseline.result
    (use,) = base.batteries
    assert (use.battery, use.use) == ("pack", C.BATTERY_HELD)
    assert "full_stores" not in {x.id for x in r.left_out}
    i = figure(base)
    # A battery whose help is not counted keeps nothing open with its own failure data.
    one_more = next(x for x in r.upgrade.simulated if x.units == C.UnitSet({"more": 1}))
    assert i.assumed == figure(one_more).assumed == ()
    assert i.battery_matters and i.beside[0].value < i.value
    assert i.low == pytest.approx(i.beside[0].low) and i.value == pytest.approx(876, rel=0.05)  # fmt: skip


def shown(result):
    return words.view(store.Design(store.CURRENT, result, "2026-01-01T00:00:00Z"), 50)


def test_a_site_that_is_not_served_when_nothing_fails_says_so(tmp_path):
    n = site()
    n.links.loc["tie", "p_nom"] = 5.0
    r = design(tmp_path, n).result
    # The engine is cheaper to run than the grid, so it serves the whole load: 10 MW at 1 EUR/MWh for 8,760 hours.
    row = next(x for x in r.upgrade.simulated if x.units == SPARE)
    (spare,) = r.candidates
    assert row.dispatch == C.SERVED and row.capex_eur > 0
    assert row.annual_parts[C.OPERATION] == pytest.approx(87_600)
    assert row.annual_parts[C.CAPITAL] == pytest.approx(spare.annual_cost_eur)
    assert {x.annual_of for x in r.upgrade.simulated} == {C.OF_SITE}
    # Only the difference to today is missing, and it says why.
    first = r.baseline
    assert first.result.annual_cost_eur is None
    (told,) = [x.text for x in r.left_out if x.id == "running_cost"]
    assert told.startswith("What the upgrades add or save a year is not known")
    assert "it does not serve its load. The yearly cost shown" in told
    costs = shown(r)["answer"]["tables"]["costs"]
    (yearly,) = [x for x in costs if x["name"].startswith("Yearly")]
    assert (yearly["name"], yearly["before"]) == (
        "Yearly cost of the site",
        "not known",
    )
    assert yearly["after"] not in ("not known", "none")
    # As it is today, with its hours; every hour without its load.
    assert (first.kind, first.dimensioned) == (C.AS_IS, ())
    assert first.result.dispatch == C.NOT_SERVED
    assert figure(first.result).value == pytest.approx(YEAR)
    said = shown(r)["answer"]["tables"]
    assert said["before"] == "As it is today"
    assert "It cannot serve its load, even when nothing fails" in said["baseline"]
    assert "first dimension" not in json.dumps(shown(r)).lower()
    assert first.result.goal_state != C.REACHED
    assert C.Result.from_dict(json.loads(json.dumps(r.to_dict()))) == r


def two_engines_and_a_battery():
    """The grid gives 5 MW of the 10 and is never out. A second engine is dearer to run and never needed at once with
    the first; the least-cost plan builds 5 MW more, spread over the two cheapest things."""
    n = site(most=10.0)
    n.links.loc["tie", "p_nom"] = 5.0
    data = dict(outage_rate_value=0.05, mttr_hours=24.0, outage_rate_basis="FOR")
    n.add("StorageUnit", "battery", bus="main", carrier="battery", p_nom_extendable=True, p_nom_max=5.0,
          p_nom_mod=5.0, max_hours=4.0, capital_cost=5e4, cyclic_state_of_charge=True, **data)  # fmt: skip
    return n


def test_the_search_starts_from_the_site_of_today_not_from_the_least_cost_plan(
    tmp_path,
):
    """The least-cost plan is a comparison: one engine with a battery, which it does not build, is still on offer."""
    n = two_engines_and_a_battery()
    n.generators.loc["spare", "p_nom_max"] = 20.0
    n.generators.loc["spare", "capital_cost"] = 1.0
    n.loads.loc["plant", "p_set"] = 24.0  # 5 from the grid and 19 from two engines
    r = design(tmp_path, n).result
    note = r.baseline.note
    assert "For comparison, and not part of this design" in note
    assert "“spare” (20 MW)" in note and "battery" not in note
    sets = {x.units for x in r.upgrade.simulated}
    assert C.UnitSet({"spare": 1, "battery": 1}) in sets and C.UnitSet() in sets
    assert r.baseline.result.units == C.UnitSet()
    assert {x.design.sizes for x in r.upgrade.simulated} == {C.NONE}
    # Upfront cost is that of the offered units alone.
    spare = next(c for c in r.candidates if c.id == "spare")
    one = next(x for x in r.upgrade.simulated if x.units == SPARE)
    assert one.capex_eur == pytest.approx(spare.capex_eur or 0)


def test_what_nothing_on_offer_can_serve_is_told_in_the_note(tmp_path):
    n = site()
    n.loads.loc["plant", "p_set"] = 100.0
    note = design(tmp_path, n).result.baseline.note
    assert "Also with every size free" in note and "For comparison" not in note


def test_a_site_that_is_served_has_no_comparison(plain):
    result = plain[0].result
    base = result.baseline
    assert base.kind == C.AS_IS and "comparison" not in base.note
    assert {x.annual_of for x in result.upgrade.simulated} == {C.OF_DIFFERENCE}
    assert "running_cost" not in {x.id for x in result.left_out}


def test_more_sets_than_there_is_time_for(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "MOST_SETS", 2)
    up = design(tmp_path, site()).result.upgrade
    assert (up.count, up.of) == (2, 3)
    assert "at most 8 hours and 2 sets" in up.limit.reason


@pytest.mark.parametrize("out,least,most", [(0.0, 500, 700), (0.9, 800, 960)])
def test_a_site_without_a_grid_counts_its_battery(tmp_path, out, least, most):
    """One engine of 12 MW for 10 MW that is out a tenth of the time, and a battery for 4 h, or one that is seldom there: under
    876 h, and no second figure."""
    n = site(outage_rate_value=0.1, mttr_hours=12.0)
    n.links.loc["tie", "p_max_pu"] = 0.0
    own = dict(outage_rate_value=0.1, mttr_hours=12.0, outage_rate_basis="FOR")
    n.add("Generator", "main", bus="main", p_nom=12.0, carrier="e", **own)
    pack = dict(p_nom=100.0, max_hours=0.4, outage_rate_value=out, mttr_hours=1.0)
    n.add("StorageUnit", "pack", bus="main", carrier="battery", **pack)
    r = design(tmp_path, n).result
    base, i = r.baseline.result, figure(r.baseline.result)
    assert r.site.grid == C.GRID_ABSENT
    assert base.dispatch == C.SERVED
    assert [b.use for b in base.batteries] == [C.BATTERY_OFF_GRID]
    assert least < i.value < most and i.beside == () and not i.battery_matters
    assert "battery_failures" in {x.id for x in r.left_out}
    assert ("battery_failures" in ids(base)) == (out == 0)
    assert "full_stores" not in {x.id for x in r.left_out} | ids(base)


# --- refused by name ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target,why",
    [
        (C.Target("share_delivered", C.EXPORT, ">=", 0.97, C.SHARE, ASSUMED, share_of=C.OF_NO_FAILURES), "electrical load only"),
    ],
)  # fmt: skip
def test_a_goal_that_nothing_judges_is_refused(target, why):
    with pytest.raises(job.Refused, match=why):
        engine.refuse(site(), C.Goal(C.CAPEX, (target,)))


def with_critical(mw, **more):
    """``site`` with ``mw`` of its 10 MW at a critical bus of its own, on a cable that never fails."""
    n = site(**more)
    n.add("Bus", "vital", carrier="AC")
    n.buses["eh_critical"] = n.buses.index == "vital"
    n.loads.loc["plant", "p_set"] = 10.0 - mw
    n.add("Load", "control", bus="vital", p_set=mw)
    data = dict(outage_rate_value=0.0, mttr_hours=12.0, outage_rate_basis="FOR")
    n.add("Link", "cable", bus0="main", bus1="vital", p_nom=20.0, eh_role="feeder", **data)  # fmt: skip
    return n


def critical(row, index="lole"):
    return next(i for i in row.indices if (i.index, i.subject) == (index, C.CRITICAL_LOAD))  # fmt: skip


def test_the_critical_load_has_its_own_hours_and_the_worst_end_of_the_whole_site(
    tmp_path,
):
    """A generator of 5 MW carries the 4 critical ones, not the site: with one the critical load is short in 0.1 x 0.05
    of the time and the site in 0.1 of it."""
    n = with_critical(4.0)
    n.generators.loc["spare", "p_nom_mod"] = 5.0
    r = design(tmp_path, n, hours(100.0, C.CRITICAL_LOAD)).result
    row = next(x for x in r.upgrade.simulated if x.units == SPARE)
    own, whole = critical(row), figure(row)
    assert own.value == pytest.approx(YEAR * 0.1 * 0.05, rel=0.15)
    assert whole.value == pytest.approx(YEAR * 0.1, rel=0.05)
    assert own.low < 0.005 * YEAR and own.high == whole.high
    # Nobody has said that the rest is switched off first, so the goal is open.
    assert own.value < 100 < own.high and row.goal_state == C.NOT_DECIDED
    assert "others_first" in {x.id for x in r.left_out}
    none = next(x for x in r.upgrade.simulated if x.units == C.UnitSet())
    assert critical(none).low > 100 and none.goal_state == C.NOT_REACHED


def test_who_is_switched_off_first_is_asked_only_beside_a_critical_load(tmp_path):
    asked = [
        "others_first" in {x.id for x in design(tmp_path, n, goal).result.left_out}
        for n, goal in (
            (with_critical(4.0), hours(100.0)),
            (with_critical(10.0), hours(100.0, C.CRITICAL_LOAD)),
        )
    ]
    assert asked == [False, False]


def with_a_hall(**feeder):
    """``with_critical``, and 2 MW of the plant in a hall of its own that nobody marked as critical."""
    n = with_critical(4.0, q=0.0)
    n.add("Bus", "hall", carrier="AC")
    n.buses["eh_critical"] = n.buses.index == "vital"
    n.loads.loc["plant", "p_set"] = 4.0
    n.add("Load", "press", bus="hall", p_set=2.0)
    n.add("Link", "hall_cable", bus0="main", bus1="hall", p_nom=20.0, eh_role="feeder", **feeder)  # fmt: skip
    return n


def test_the_cable_of_a_load_that_is_not_critical_counts_for_the_whole_site(tmp_path):
    n = with_a_hall(outage_rate_value=0.05, mttr_hours=24.0, outage_rate_basis="FOR")
    base = design(tmp_path, n, hours(3.0, C.CRITICAL_LOAD)).result.baseline.result
    own, whole = critical(base), figure(base)
    assert whole.value == pytest.approx(YEAR * 0.05, rel=0.05)
    assert own.value == own.low == 0 and own.high == whole.high
    assert "feeders" not in ids(base)


def test_a_cable_that_cannot_be_drawn_keeps_the_goal_open(tmp_path):
    base = design(tmp_path, with_a_hall(), hours(8000.0)).result.baseline.result
    (kept,) = [x for x in figure(base).held_back if x.id == "feeders"]
    assert "feeds “plant” and “press” is not" in kept.text and kept.effect == C.WORSE
    assert base.goal_state == C.NOT_DECIDED


def test_the_share_of_the_critical_load_is_of_its_own_demand(tmp_path):
    target = dataclasses.replace(share(0.05), subject=C.CRITICAL_LOAD)
    r = design(tmp_path, with_critical(4.0), target).result
    own = critical(r.baseline.result, "eens_share")
    assert own.reference.value == pytest.approx(4.0 * YEAR)
    assert own.value == pytest.approx(0.1, rel=0.05)


def test_a_goal_on_a_critical_load_that_nobody_marked_is_refused(tmp_path):
    with pytest.raises(job.Refused, match="marked as critical"):
        design(tmp_path, site(), hours(3.0, C.CRITICAL_LOAD))


def test_a_site_in_stages_is_refused():
    n = site()
    n.investment_periods = [2030, 2040]
    with pytest.raises(job.Refused, match="stages"):
        engine.refuse(n, C.Goal(C.CAPEX, (hours(3.0),)))


def test_a_project_without_a_price_year_is_refused(tmp_path):
    with pytest.raises(job.Refused, match="year its prices are of"):
        design(tmp_path, site(), cfg=SolverConfig())


def test_a_grid_connection_that_cannot_be_told_is_refused(tmp_path):
    n = site()
    n.links["eh_role"] = ""
    with pytest.raises(job.Refused, match="connected to the grid"):
        design(tmp_path, n)


# --- the inputs ------------------------------------------------------------------------------------------------------


def test_the_inputs_say_what_changed_since(plain, tmp_path):
    r = plain[0].result
    n = site(q=0.2)
    changed = store._changed(r, Now(inputs=input_values.of(n, tmp_path)))
    (one,) = changed
    assert (one.id, one.before, one.now, one.unit) == (
        "links:tie:rate",
        10.0,
        20.0,
        "%",
    )
    assert store._changed(r, Now(inputs=input_values.of(site(), tmp_path))) == ()


def test_assumed_repair_hours_of_the_sites_own_machine_are_told_as_assumed(tmp_path):
    """The share is the project's; the hours are those of a gas engine's bad case."""
    n = site()
    n.links.loc["tie", "outage_range"] = "gas_engine"
    n.links.loc["tie", "mttr_hours"] = float("nan")
    shown = {i.id: i for i in input_values.of(n, tmp_path)}
    assert shown["links:tie:rate"].source == C.Source(
        "user", "outage data of the project"
    )
    assert shown["links:tie:repair"].source == C.Source(
        C.ASSUMED, "bad case of the assumed failure data"
    )


# --- without the grid -----------------------------------------------------------------------------------------------


def test_the_rule_for_running_without_the_grid_is_checked_on_each_set(tmp_path):
    """The project's own solve builds four engines for its rule: with them it holds, without them it does not."""
    folder = tmp_path / "p"
    source = Path(T.__file__).parent / "eh_datacenter"
    shutil.copytree(source, folder)
    island = load_island_config(folder / "island_config.json")
    offered = candidates.offer(T.BUILDERS["eh_datacenter"](), SolverConfig(), island)
    found = {}
    for k in (0, 4):
        n = offered.network.copy()
        for cid, names in offered.members.items():
            c = next(c for c in offered.candidates if c.id == cid)
            for x in names[k if c.kind == "generator" else 0 :]:
                n.remove(c.component, x)
        units = C.UnitSet({c.id: k for c in offered.candidates if c.kind == "generator"})  # fmt: skip
        normal = normal_operation.dispatch(n, SolverConfig(), folder)
        assert normal.state == C.SERVED
        own = normal_operation.island_of(island, offered.members, units)
        assert not set(own["units"]) & set(offered.members)
        found[k] = normal_operation.holds_island(normal, own, folder)
    assert (found[0].state, found[4].state) == (C.BROKEN, C.HELD)
    assert found[0].reason
    unsolved = normal_operation.holds_island(dataclasses.replace(normal, solved=None), own, folder)  # fmt: skip
    assert unsolved.state == C.NOT_JUDGED


def _rule_site(tmp_path, k: int, template="eh_datacenter"):
    """The site with ``k`` of the generators on offer, its rule for running without the grid, and its folder."""
    folder = tmp_path / template
    shutil.copytree(Path(T.__file__).parent / template, folder)
    island = load_island_config(folder / "island_config.json")
    offered = candidates.offer(T.BUILDERS[template](), SolverConfig(), island)
    kind = {c.id: c.component for c in offered.candidates}
    (gen,) = [c for c, x in kind.items() if x == "Generator"]
    units = C.UnitSet({gen: k} if k else {})
    n = offered.network.copy()
    for cid, names in offered.members.items():
        for x in names[units.counts.get(cid, 0) :]:
            n.remove(kind[cid], x)
    return n, normal_operation.island_of(island, offered.members, units), folder


RULE_ON = SolverConfig(island_constraints=True)


@pytest.mark.parametrize("on", [True, False])
def test_the_dispatch_of_a_set_keeps_the_projects_rule_for_running_without_the_grid(tmp_path, on):  # fmt: skip
    """Every size is fixed, so the project's own solve would skip the rule: the UPS battery would stand empty, and the
    grid checks would find that the design cannot run alone."""
    n, own, folder = _rule_site(tmp_path, 4)
    cfg = dataclasses.replace(RULE_ON, island_constraints=on)
    got = normal_operation.dispatch(n, cfg, folder, island=own)
    assert (got.state, got.without_rule, got.impossible) == (C.SERVED, None, False)
    ups = got.solved.storage_units_t.state_of_charge["ups_battery"]
    load = got.solved.loads_t.p["it_load"]
    bridge_h = own["requirements"]["values"]["bridge_s"] / 3600
    assert bool((ups >= load * bridge_h - 1e-3).all()) is on
    # The mark is gone, so nothing solved later is held to it by accident.
    assert not hasattr(got.solved, "_island_held")


@pytest.mark.parametrize(
    "template,k,why",
    [("eh_datacenter", 3, "inertia"), ("eh_microgrid", 0, "No way to run these units serves every load")],
)  # fmt: skip
def test_a_set_that_cannot_keep_the_rule_still_serves_its_load_and_says_why(tmp_path, template, k, why):  # fmt: skip
    n, own, folder = _rule_site(tmp_path, k, template)
    got = normal_operation.dispatch(n, RULE_ON, folder, island=own)
    assert got.state == C.SERVED and got.running_eur > 0
    assert got.impossible and why in got.without_rule
    assert "size" not in got.without_rule and "RoCoF" not in got.without_rule


def test_the_rule_is_that_of_the_frequency_of_the_site(tmp_path):
    """At 60 Hz the same four generators change their speed too fast at a load step."""
    n, own, folder = _rule_site(tmp_path, 4)
    file = grid_checks.own_model(folder)
    file.parent.mkdir(exist_ok=True)
    file.write_text("campus: {f_hz: 60}")
    got = normal_operation.dispatch(n, RULE_ON, folder, island=own)
    assert got.impossible and "inertia" in got.without_rule
    limit = normal_operation.holds_island(got, own, folder)
    # The limits of the project, 47.5 to 51.5 Hz, prove nothing about a site of 60 Hz.
    assert limit.state == C.NOT_JUDGED
    assert "47.5 to 51.5 Hz, are for another frequency than the 60 Hz" in limit.reason
    for limits in own["requirements"]["frequency_limits"].values():
        limits["values"].update(f_min_hz=57.0, f_max_hz=61.8)
    limit = normal_operation.holds_island(got, own, folder)
    assert limit.state == C.BROKEN and "inertia" in limit.reason
    assert normal_operation.NO_RESERVE in limit.reason


@pytest.mark.parametrize("both", [False, True])
def test_a_limit_with_two_values_holds_no_set_as_it_holds_no_solve_of_the_project(tmp_path, both):  # fmt: skip
    """These units cannot settle within 0.01 Hz. Where the campus file still says 1 Hz, no check judges the band, so the
    project's own solve leaves it out, and so do the dispatch and the check of a set."""
    import yaml

    n, own, folder = _rule_site(tmp_path, 1, "eh_microgrid")
    needs = own["requirements"]
    needs["frequency_limits"]["steady_island"]["values"].update(qss_band_hz=0.01)
    held = json.loads(json.dumps(json.loads((folder / SIDECAR_NAME).read_text())["requirements"]))  # fmt: skip
    if not both:
        held["frequency_limits"]["steady_island"]["qss_band_hz"]["value"] = 0.01
    file = grid_checks.own_model(folder)
    file.parent.mkdir(exist_ok=True)
    file.write_text(yaml.safe_dump({"campus": {"f_hz": 50, "island": held}}))
    got = normal_operation.dispatch(n, RULE_ON, folder, island=own)
    limit = normal_operation.holds_island(got, own, folder)
    assert (got.without_rule is None, limit.state) == ((True, C.HELD) if both else (False, C.BROKEN)), limit.reason  # fmt: skip
    # Their droop is what is short, so no reason may say that their free power is.
    assert both or got.without_rule.startswith("No way to run these units serves every load"), got.without_rule  # fmt: skip


def test_a_rule_that_cannot_be_read_or_ends_without_an_answer_proves_nothing(tmp_path, monkeypatch):  # fmt: skip
    from services.solver import island as rows

    n, own, folder = _rule_site(tmp_path, 4)
    solve = normal_operation._dispatch

    def slow(n, cfg, folder, rule, stop):
        if rule:
            return normal_operation.Normal(C.NOT_SOLVED, "x", ended="ok; time_limit")
        return solve(n, cfg, folder, rule, stop)

    monkeypatch.setattr(normal_operation, "_dispatch", slow)
    got = normal_operation.dispatch(n.copy(), RULE_ON, folder, island=own)
    assert (got.state, got.impossible) == (C.SERVED, False)
    assert "without an answer" in got.without_rule
    # Its cost has no reserve, so it is not taken as a set that holds the rule.
    limit = normal_operation.holds_island(got, own, folder)
    assert limit.state == C.NOT_JUDGED and normal_operation.NO_RESERVE in limit.reason

    def unreadable(folder):
        raise rows.IslandRefusal("campus.yaml is not valid YAML")

    monkeypatch.setattr(rows, "campus_f_hz", unreadable)
    limit = normal_operation.holds_island(got, own, folder)
    cannot = "Settings for running without the grid: cannot be used for this solve. Check them in the Island block of Grid study (Expert)"
    assert (limit.state, limit.reason) == (C.NOT_JUDGED, cannot)
    got = normal_operation.dispatch(n, RULE_ON, folder, island=own)
    assert (got.impossible, got.without_rule) == (False, cannot)


def _short(row: str, much: str) -> str:
    return f"{row}: short by {much} with nothing this solve can size"


@pytest.mark.parametrize("told,says", [
    # The row counts twice the inertia: 25 there are 12.5 MWs on the site.
    (_short("RoCoF on the largest pickup block: the gensets' inertia at N+k is too small", "25"), "too little inertia (12.5 MWs short). Add a generator, or"),
    (_short("genset pickup blocks: the gensets' load step at N+k is below the largest pickup block", "3"), "(3 MW short)"),
    ("grid-forming MVA in the steady island (GFM storage and gensets) below (1 + gfm_margin) × the critical load and the site's losses: short by 4.2 MVA. Without the site's losses (1 MW) it would hold. Nothing this solve can size adds to it", "(4.2 MVA short)"),
    (_short("Island-n1-up-bess_new", "1.234e+01"), "the others have too little power in reserve (12.3 MW short)"),
    (_short("Island-ups-bridge-ups_battery-2030", "2"), "(2 MWh short)"),
    (_short("Island-energy", "1.2345e+04"), "(12,300 MWh short)"),
    (_short("Island-energy", "1.2345e+06"), "(1,230,000 MWh short)"),
    (_short("Island-something-new-2030", "2"), "do not meet a limit for running without the grid"),
    ("island_config.json is not a valid island config: units: gfm", "Fix them in the Island block of Grid study (Expert)"),
    ("island constraints need evenly spaced snapshots; found steps of [1, 2] h", "Change the Snapshot window in Model Horizon"),
])  # fmt: skip
def test_why_the_rule_is_not_kept_is_told_in_plain_words(told, says):
    got = normal_operation.plain_reason(told)
    assert says in got and not got.endswith(".")
    for own in (
        "Island-",
        "RoCoF",
        "N+k",
        "gfm",
        "GFM",
        ".json",
        "_",
        "Island requirements",
    ):
        assert own not in got


def test_every_limit_that_can_refuse_fixed_units_has_words_of_its_own():
    """The names are read from the rows of ``solver.island`` itself, so a new or renamed one is noticed here."""
    from services.solver import island as rows

    source = Path(rows.__file__).read_text()
    own = re.findall(r'refuse=f?"([^"]+)"', source)
    assert len(own) == 6
    for text in own:
        assert any(text.startswith(start) for start, *_ in normal_operation._LIMITS), (
            text
        )


def test_the_cost_shown_is_that_of_the_dispatch_the_checks_are_of(
    tmp_path, monkeypatch, plain
):
    def dearer(*a, normal=None, kept=None, **k):
        if kept is not None:
            kept["normal"] = dataclasses.replace(normal, running_eur=normal.running_eur + 1_000.0)  # fmt: skip
        return checked(*a, **k)

    monkeypatch.setattr(grid_checks, "run", dearer)
    was, got = plain[0].result, design(tmp_path, site()).result
    was, got = was.upgrade.row, got.upgrade.row
    assert got.annual_parts[C.OPERATION] == pytest.approx(was.annual_parts[C.OPERATION] + 1_000.0)  # fmt: skip
    assert got.annual_cost_eur == pytest.approx(was.annual_cost_eur + 1_000.0)
