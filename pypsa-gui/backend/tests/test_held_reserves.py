# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
FIXED-RESERVES-1: a solve in which every size is fixed keeps the reserves for running without the grid, and says so
where it can't.

One bus, 10 MW of critical load for 24 hours, a grid, and a battery of 2 h that has to hold 4 h of the load, 40 MWh.
Fixed at 20 MW it can, in every hour; at 15 MW it can't. At 2 MW it can't carry the load at all.
"""

from __future__ import annotations

import copy
import json

import pandas as pd
import pytest
from tests.test_island_inputs_in_solve_fingerprint import island_file
from tests.test_island_rows import _BESS, _genset, _island, _net, _run

from services.solver import held_reserves as H
from services.solver import island as rows
from services.solver_service import SolverConfig

ON = SolverConfig(island_constraints=True)


def site(mw=20.0, **kw):
    n = _net(**kw)
    n.storage_units.loc["bess", ["p_nom", "p_nom_max"]] = mw, 100.0
    n.storage_units.at["bess", "p_nom_extendable"] = False
    return n


@pytest.fixture
def solved(monkeypatch):
    """Runs the project's own solve. Counts how often the solver ran, and whether the rows were held each time."""

    def go(n, cfg=ON, island=None):
        seen = []
        real = rows.add_island_rows

        def spy(m, *a, **kw):
            seen.append(getattr(m, rows.HELD_ATTR, None) is not None)
            return real(m, *a, **kw)

        with monkeypatch.context() as patch:
            patch.setattr(rows, "add_island_rows", spy)
            status, condition, said = _run(n, cfg, patch, island or _island())
        return status, condition, seen, "\n".join(said)

    return go


def stored(n):
    return n.storage_units_t.state_of_charge["bess"]


def test_a_solve_with_fixed_sizes_holds_the_reserves(solved):
    n = site()
    status, _, tries, said = solved(n)
    assert status in ("ok", "optimal") and tries == [True]
    assert stored(n).min() >= 40.0 - 1e-4
    assert n.meta[H.META_KEY]["state"] == H.HELD and H.said(n.meta) is None
    assert "plan keeps the reserves" in said and "can't keep" not in said
    assert not hasattr(n, rows.HELD_ATTR)


def test_sizes_that_cannot_hold_them_solve_as_before_and_say_so(solved):
    n = site(15.0)
    status, _, tries, said = solved(n)
    assert status in ("ok", "optimal") and tries == [True, False]
    mark = n.meta[H.META_KEY]
    assert (mark["state"], mark["why"]) == (H.NOT_HELD, H.NO_PLAN)
    assert H.NOT_HELD_TEXT in said and H.said(n.meta).startswith(H.NOT_HELD_TEXT)
    assert rows.RESERVE_META not in n.meta


def test_a_row_that_no_size_can_close_is_named(solved):
    """In the island the battery has to carry the whole load, and 2 MW can't."""
    n = site(2.0)
    status, _, tries, _ = solved(n)
    mark = n.meta[H.META_KEY]
    assert status in ("ok", "optimal") and tries == [True, False]
    assert mark["state"] == H.NOT_HELD
    # In the words of the integrated design, not with the row's own name.
    assert " short). " in mark["why"] and "Island-" not in mark["why"]
    # The solve stops at the first one it finds.
    assert mark["why"].endswith(H.FIRST_FOUND)


def with_a_tank(mwh, **kw):
    """A genset of 25 MW at 40 % on a tank, for 24 h without the grid: 600 MWh of fuel."""
    n = site(**kw)
    n.add("Bus", "fuel")
    n.add("Generator", "supply", bus="fuel", p_nom=4.0, marginal_cost=1.0)
    n.add("Link", "g", bus0="fuel", bus1="site", p_nom=25.0, efficiency=0.4, marginal_cost=1000.0)  # fmt: skip
    n.add("Store", "tank", bus="fuel", e_nom=mwh, e_cyclic=True)
    return n, _island(
        units={
            "bess": _BESS,
            "g": _genset(10.0),
            "crit": {"kind": "load", "critical": True},
        },
        k=0,
        fuel_h=24.0,
    )


def test_a_tank_that_is_too_small_is_not_called_held(solved):
    n, island = with_a_tank(300.0)
    status, _, tries, said = solved(n, island=island)
    assert status in ("ok", "optimal") and tries == [True]
    assert "running without the grid, but not the fuel: the fuel " in said
    n, island = with_a_tank(620.0)
    assert "but not the fuel" not in solved(n, island=island)[3]


@pytest.mark.parametrize(
    "mwh, words",
    [
        (60.0, "Not decided: a tank of 60 MWh"),
        (6000.0, "Reached, if the tank holds 6,000 MWh"),
    ],
)
def test_the_log_never_passes_over_a_tank_that_is_only_assumed(solved, mwh, words):
    """A diesel of 25 MW at 40 % for 24 h without the grid needs 600 MWh, and the tank's size is assumed (FUEL-TANK-1)."""
    n = site()
    n.add("Generator", "g", bus="site", carrier="diesel", p_nom=25.0, efficiency=0.4, marginal_cost=1000.0)  # fmt: skip
    island = _island(
        units={
            "g": _genset(10.0),
            "bess": _BESS,
            "crit": {"kind": "load", "critical": True},
        },
        k=0,
        fuel_h=24.0,
    )
    island["requirements"]["values"]["fuel_tank_mwh"] = mwh
    island["requirements"]["sources"]["fuel_tank_mwh"] = "assumed"
    said = solved(n, island=island)[3]
    assert (
        "The plan keeps the reserves for running without the grid. Fuel: " + words
        in said
    ), said


def test_a_tank_that_normal_operation_needs_is_named(solved):
    """Six hours without the grid take 60 MWh. The battery gives 40; the fuel the tank can spare and what comes in
    give 17.6."""
    n, island = with_a_tank(620.0, grid_out=range(5, 11))
    status, _, tries, _ = solved(n, island=island)
    assert status in ("ok", "optimal") and tries == [True, False]
    why = n.meta[H.META_KEY]["why"]
    assert why.startswith(f"{H.NO_PLAN}. A possible cause: the tanks have to hold")
    assert H.said(n.meta).endswith("A larger tank leaves room for both.")


def test_a_site_that_cannot_run_either_way_blames_no_reserve(solved):
    n = site(15.0)
    n.generators.at["grid", "p_nom"] = 5.0
    status, condition, tries, said = solved(n)
    assert (status in ("ok", "optimal")) is False and "infeasible" in condition
    assert tries == [True, False] and H.META_KEY not in n.meta
    assert "reserves" not in said


SHED = SolverConfig(island_constraints=True, voll=10_000.0)


def test_reserves_that_cost_load_are_let_go(solved):
    """In one hour without the grid only the battery can serve the load, and the reserve keeps it from that."""
    n = site(grid_out=(5,))
    status, _, tries, _ = solved(n, SHED)
    assert status in ("ok", "optimal") and tries == [True, False]
    mark = n.meta[H.META_KEY]
    assert (mark["state"], mark["why"]) == (H.NOT_HELD, H.LESS_SHED)
    assert n.storage_units_t.p["bess"].iloc[5] == pytest.approx(10.0)


def test_load_that_is_cut_either_way_blames_no_reserve(solved):
    n = site()
    n.generators.at["grid", "p_nom"] = 5.0
    status, _, tries, _ = solved(n, SHED)
    assert status in ("ok", "optimal") and tries == [True, False]
    assert n.meta[H.META_KEY]["state"] == H.HELD
    assert stored(n).min() >= 40.0 - 1e-4
    assert "skipped" not in n._island_facts


def test_a_second_solve_that_helps_nothing_leaves_the_record_of_the_first():
    n = site()
    n.meta[rows.RESERVE_META], n._island_facts = {"seconds": 5.0}, {"n_plus_k": 1}
    used = {"given": 2, "not_applied": 0, "found_for": None, "held": True}
    setattr(n, rows.CUTS_USED_ATTR, used)

    def attempt():
        n.meta.pop(rows.RESERVE_META)
        setattr(n, rows.CUTS_USED_ATTR, None)
        n._island_facts = {"skipped": "x"}
        return "ok", "optimal"

    assert H._serves_more_without(n, attempt, shed=0.0) is None
    assert (n.meta[rows.RESERVE_META], n._island_facts) == ({"seconds": 5.0}, {"n_plus_k": 1})  # fmt: skip
    assert getattr(n, rows.CUTS_USED_ATTR) == used


def test_limits_for_another_frequency_name_the_settings(solved):
    island = {**_island(), "f_hz": 60.0}
    n = site()
    status, _, tries, _ = solved(n, island=island)
    assert status in ("ok", "optimal") and tries == [False]
    assert n.meta[H.META_KEY]["state"] == H.WRONG_SETTINGS
    told = H.said(n.meta)
    assert told.startswith(f"{H.SETTINGS_TEXT} Why: The frequency limits")
    assert told.endswith(f"Enter limits for 60 Hz{H.WHERE}.") and "sizes" not in told


def test_a_project_without_the_rule_keeps_the_log_of_a_failed_solve_short(solved):
    """The assistant gets a log over its limit only in part, and a traceback is a good part of such a log."""
    n = site()
    n.add("Bus", "alone")
    n.add("Load", "cut off", bus="alone", p_set=5.0)
    said = solved(n, SolverConfig())[-1]
    assert "TRACEBACK" in said and "run_simulation" in said
    assert "held_reserves" not in said and "_solve_plan" not in said


def test_a_wrong_setting_stays_a_refusal(solved):
    n = site()
    status, condition, tries, _ = solved(n, island=_island(sustained_h=100.0))
    assert (
        status == "error" and condition.startswith("island_refused") and tries == [True]
    )
    assert H.META_KEY not in n.meta


def test_a_refusal_says_where_to_switch_them_off(solved):
    """Uneven time steps can't be put right in the settings of the island."""
    n = site(hours=3)
    n.set_snapshots(pd.to_datetime(["2030-01-01 00:00", "2030-01-01 01:00", "2030-01-01 03:00"]))  # fmt: skip
    status, condition, tries, _ = solved(n, island=_island(sustained_h=1.0))
    assert status == "error" and "evenly spaced" in condition and tries == [True]
    assert condition.endswith(f"h. {H.SWITCH} switches them off.")


def test_a_power_flow_leaves_a_dispatch_nobody_knows_about(solved, monkeypatch):
    n = site()
    solved(n)
    n.meta[rows.RESERVE_META] = {"seconds": 5.0}
    kept = {k: n.meta[k] for k in (H.META_KEY, rows.RESERVE_META)}
    flow = SolverConfig(mode="pf")
    with monkeypatch.context() as patch:
        from services.solver import pf_parts

        def fails(*_a, **_kw):
            raise RuntimeError("no flow")

        patch.setattr(pf_parts, "solve", fails)
        assert solved(n, flow)[0] == "error"
    assert {k: n.meta[k] for k in kept} == kept
    assert solved(n, flow)[0] == "ok"
    assert not set(kept) & set(n.meta) and H.said(n.meta) == H.UNKNOWN_TEXT


def test_costs_side_by_side_name_the_plans_without():
    assert H.said_of_costs([("a", H.HELD), ("b", H.HELD)]) is None
    assert H.said_of_costs([("a", H.NOT_HELD), ("b", None)]) is None
    assert H.said_of_costs([]) is None
    one = H.said_of_costs([("a", H.HELD), ("b", H.NOT_HELD)])
    assert one.endswith("Plan without the reserves: “b”. Its sizes can't keep them, so it can look too cheap.")  # fmt: skip
    many = H.said_of_costs([("a", H.HELD), *((f"b{i}", H.NOT_HELD) for i in range(7))])
    assert "Plans without the reserves: “b0”, “b1”, “b2”, “b3”, “b4” and 2 more. Their sizes" in many  # fmt: skip
    five = H.said_of_costs([("a", H.HELD), *((f"b{i}", H.NOT_HELD) for i in range(5))])
    assert "“b4”. Their sizes" in five


@pytest.mark.parametrize("how", [H.WRONG_SETTINGS, None])
def test_costs_side_by_side_blame_the_sizes_only_where_they_are_why(how):
    told = H.said_of_costs([("a", H.HELD), ("b", H.NOT_HELD), ("c", how)])
    assert told.endswith("Plans without the reserves: “b”, “c”.")


def test_the_mark_goes_with_the_dispatch(solved):
    n = site(2.0)
    solved(n)
    assert n.meta[H.META_KEY]["state"] == H.NOT_HELD
    solved(n, SolverConfig())
    assert n.meta[H.META_KEY]["state"] == H.OFF
    solved(n)
    n.storage_units.at["bess", "p_nom_extendable"] = True
    _, _, tries, _ = solved(n)
    assert tries == [False] and n.meta[H.META_KEY]["state"] == H.HELD


def test_a_solve_whose_caller_holds_them_is_marked_held(solved):
    n = site()
    setattr(n, rows.HELD_ATTR, _island())
    solved(n)
    assert n.meta[H.META_KEY]["state"] == H.HELD


def test_every_kind_of_solve_with_the_rule_off_drops_the_old_mark(solved):
    """Also one in windows, which never asks whether the sizes are fixed."""
    n = site()
    n.meta[H.META_KEY] = {"state": H.NOT_HELD, "why": "x"}
    cfg = SolverConfig(solve_strategy="rolling", rolling_horizon=12, rolling_overlap=0)
    status, condition, _, _ = solved(n, cfg)
    assert status in ("ok", "optimal"), condition
    assert n.meta[H.META_KEY]["state"] == H.OFF


@pytest.mark.parametrize("cfg", [ON, SolverConfig()])
def test_a_solve_without_a_plan_leaves_the_mark_with_the_dispatch_that_is_still_there(solved, cfg):  # fmt: skip
    n = site(15.0)
    solved(n)
    before, kept = copy.deepcopy(n.meta[H.META_KEY]), stored(n).copy()
    n.generators.at["grid", "p_nom"] = 5.0
    status, condition, _, _ = solved(n, cfg)
    assert "infeasible" in condition and status not in ("ok", "optimal")
    assert stored(n).equals(kept)
    assert n.meta[H.META_KEY] == before


def test_a_campus_run_keeps_a_copy(tmp_path):
    assert H.said_of_run(tmp_path) == H.UNKNOWN_TEXT  # a run from before this
    path = tmp_path / H.RUN_FILE
    for text, says in (
        ("{", H.UNKNOWN_TEXT),
        ("null", H.UNKNOWN_TEXT),
        ('{"state": "held"}', None),
        ('{"state": "off"}', None),
        ('{"state": "not_held"}', H.NOT_HELD_TEXT),
    ):
        path.write_text(text)
        assert H.said_of_run(tmp_path) == says


def test_a_reason_from_a_file_can_always_be_sent(tmp_path):
    path = tmp_path / H.RUN_FILE
    path.write_text(json.dumps({"state": H.NOT_HELD, "why": "a \ud800 b"}))
    told = H.said_of_run(tmp_path)
    assert told.encode("utf-8").decode() == f"{H.NOT_HELD_TEXT} Why: A ? b."
    path.write_text("[" * 200_000)
    assert H.said_of_run(tmp_path) == H.UNKNOWN_TEXT


def test_an_older_file_says_that_nobody_knows():
    for meta in (
        {},
        None,
        {H.META_KEY: 5},
        {H.META_KEY: {"state": "x"}},
        {H.META_KEY: {"state": []}},
    ):
        assert H.said(meta) == H.UNKNOWN_TEXT
    assert H.said({H.META_KEY: {"state": H.NOT_HELD, "why": 3}}) == H.NOT_HELD_TEXT


def test_a_size_left_free_solves_as_before(solved, monkeypatch):
    n = site()
    n.storage_units.at["bess", "p_nom_extendable"] = True
    m = n.copy()
    _, _, tries, _ = solved(n)
    monkeypatch.setattr(H, "solve", lambda n, cfg, attempt, say: attempt())
    solved(m)
    assert tries == [False]
    assert n.objective == m.objective and stored(n).equals(stored(m))


@pytest.mark.parametrize("flag", [rows.OPERATIONAL_ATTR, rows.HELD_ATTR])
def test_a_solve_with_a_caller_of_its_own_gets_no_second_one(solved, flag):
    """A re-solve of a study leaves the rows out as before; the integrated design holds them itself."""
    n = site(2.0)
    setattr(n, flag, _island() if flag == rows.HELD_ATTR else True)
    _, _, tries, _ = solved(n)
    assert tries == ([True] if flag == rows.HELD_ATTR else [])
    assert H.META_KEY not in n.meta


@pytest.mark.parametrize("fixed", [False, True])
def test_the_units_that_are_switched_on_and_off_stay_as_they_were(solved, fixed):
    """With sizing off the solve commits the generators, a project with nothing to size doesn't: so it was, and so it stays."""
    units = {
        "bess": dict(_BESS),
        "crit": {"kind": "load", "critical": True},
        "g": _genset(p_min_pu={"value": 0.3, "source": "assumed"}),
    }
    island = copy.deepcopy(_island(units=units, k=0))
    island["requirements"]["linearised_uc"] = True
    n = site(gensets=[("g", 6.0)])
    n.generators.loc["g", ["p_nom_extendable", "p_nom_max"]] = False, 100.0
    if fixed:
        setattr(n, rows.FIXED_DESIGN_ATTR, True)
    status, condition, tries, _ = solved(n, island=island)
    assert status in ("ok", "optimal"), condition
    assert tries[0] and n.meta[H.META_KEY]["state"] == H.HELD
    assert (n._island_facts["uc"]["committed"] == ["g"]) is fixed
    assert not hasattr(n, rows.UNCOMMITTED_ATTR)


def test_a_stop_in_the_first_solve_starts_no_second(monkeypatch):
    n, runs = site(), []

    def stopped():
        runs.append(1)
        raise KeyboardInterrupt

    monkeypatch.setattr(rows, "load_project_island", _island)
    with pytest.raises(KeyboardInterrupt):
        H.solve(n, ON, stopped, print)
    assert runs == [1] and not hasattr(n, rows.HELD_ATTR)


@pytest.mark.parametrize("word", ["infeasible", "infeasible_or_unbounded"])
def test_both_words_of_a_solver_for_no_plan_lead_to_the_solve_without(monkeypatch, word):  # fmt: skip
    n, ends = site(), [("warning", word), ("ok", "optimal")]
    monkeypatch.setattr(rows, "load_project_island", _island)
    assert H.solve(n, ON, lambda: ends.pop(0), lambda _: None) == ("ok", "optimal")
    assert not ends and n.meta[H.META_KEY]["why"] == H.NO_PLAN


@pytest.mark.parametrize("applied", [[], ["Island-cut-inertia-2030-5"]])
def test_applied_cuts_are_named_where_no_plan_keeps_everything(monkeypatch, applied):
    """Not one that is in the file and has no row in this solve."""
    n, ends = site(), [("warning", "infeasible"), ("ok", "optimal")]
    monkeypatch.setattr(rows, "load_project_island", lambda: {**_island(), "cuts": [{}]})  # fmt: skip

    def attempt():
        n._island_facts = {"cuts": {"applied": applied}}
        return ends.pop(0)

    H.solve(n, ON, attempt, lambda _: None)
    assert H.said(n.meta).endswith("(Expert) to check.") is bool(applied)


def test_a_cut_that_the_sizes_cannot_hold_is_named(monkeypatch):
    n, ends = site(), [rows.CannotHold("Island-cut-inertia-2030-5: short by 3 with nothing this solve can size"), ("ok", "optimal")]  # fmt: skip
    monkeypatch.setattr(rows, "load_project_island", _island)

    def attempt():
        end = ends.pop(0)
        if isinstance(end, Exception):
            raise end
        return end

    H.solve(n, ON, attempt, lambda _: None)
    assert H.said(n.meta).endswith(f"{H.FIRST_FOUND[2:]}{H.CUTS_TOO}.")
    assert "Island-cut" not in H.said(n.meta)


def test_the_second_solve_that_is_kept_says_how_it_ended(monkeypatch):
    n, ends = site(), [("ok", "optimal"), ("ok", "time_limit")]
    shed = iter([9.0, 1.0])
    monkeypatch.setattr(rows, "load_project_island", _island)
    monkeypatch.setattr(H, "_shed", lambda n: next(shed))
    assert H.solve(n, ON, lambda: ends.pop(0), lambda _: None) == ("ok", "time_limit")
    assert n.meta[H.META_KEY]["why"] == H.LESS_SHED


def test_a_second_solve_that_fails_is_never_kept(monkeypatch):
    """Without a plan there is no load cut to read, so it can look better."""
    n, ends = site(), [("ok", "optimal"), ("warning", "time_limit")]
    shed = iter([9.0, 0.0])
    monkeypatch.setattr(rows, "load_project_island", _island)
    monkeypatch.setattr(H, "_shed", lambda n: next(shed))
    assert H.solve(n, ON, lambda: ends.pop(0), lambda _: None) == ("ok", "optimal")
    assert not ends and n.meta[H.META_KEY]["state"] == H.HELD


def test_a_plan_in_hand_at_the_time_limit_is_kept_and_starts_no_second_solve(monkeypatch):  # fmt: skip
    n, runs, said = site(), [], []
    monkeypatch.setattr(rows, "load_project_island", _island)
    monkeypatch.setattr(H, "_shed", lambda n: 9.0)
    ended = H.solve(n, ON, lambda: runs.append(1) or ("ok", "time_limit"), said.append)
    assert ended == ("ok", "time_limit") and runs == [1]
    assert n.meta[H.META_KEY]["state"] == H.HELD and any(H.SWITCH in s for s in said)


def test_a_time_limit_starts_no_second_solve_and_says_where_to_switch_them_off(
    monkeypatch,
):
    n, runs, said = site(), [], []
    monkeypatch.setattr(rows, "load_project_island", _island)
    ended = H.solve(
        n, ON, lambda: runs.append(1) or ("warning", "time_limit"), said.append
    )
    assert ended == ("warning", "time_limit") and runs == [1]
    assert H.SWITCH in said[0] and H.META_KEY not in n.meta


def test_only_a_plan_this_can_change_reads_out_of_date(monkeypatch):
    monkeypatch.setattr(rows, "load_project_island", _island)
    free = _net()
    assert H.reaches(site(), ON) and not H.reaches(site(), SolverConfig())
    assert not H.reaches(site(), SolverConfig(island_constraints=True, mode="pf"))
    assert not H.reaches(free, ON)
    assert H.reaches(
        free, SolverConfig(island_constraints=True, fixed_sizes="nameplate")
    )


def test_a_saved_project_is_asked_about_its_own_island(tmp_path):
    """Whichever project is open: this one has the file, the open one hasn't, and the other way round. With a size left
    free the file changes nothing."""
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config
    from services.pypsa_service import PyPSAService
    from services.solver import solve_rules

    def of(name, island):
        ctx = PyPSAService.build_context()
        ctx.storage_dir, ctx.network = str(tmp_path / name), site()
        ctx.solver_state["solver_config"] = ON
        (tmp_path / name).mkdir()
        if island:
            (tmp_path / name / SIDECAR_NAME).write_text(json.dumps(island_file()))
            assert load_island_config(tmp_path / name / SIDECAR_NAME)["units"]
        return ctx

    own, bare, free = of("own", True), of("bare", False), of("free", True)
    free.network.storage_units.at["bess", "p_nom_extendable"] = True
    rule = "fixed_sizes_hold_reserves"
    with PyPSAService.solving_context(bare):
        assert rule in solve_rules.touching_in(own)
        assert rule in solve_rules.touching_with_a_margin(own)
        assert rule in solve_rules.outdated_in(own)
        assert _solve_outdated(tmp_path / "own", own.network, ON)
        assert rule not in solve_rules.outdated_in(free)
        assert not _solve_outdated(tmp_path / "free", free.network, ON)
    with PyPSAService.solving_context(own):
        assert rule not in solve_rules.touching_in(bare)
        assert rule not in solve_rules.touching_with_a_margin(bare)
        assert rule not in solve_rules.outdated_in(bare)
        assert not _solve_outdated(tmp_path / "bare", bare.network, ON)


def _solve_outdated(folder, n, cfg):
    from routers import compare

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(compare, "_project_solver_config", lambda _: cfg)
        from services.solver import solve_rules

        only = {
            "fixed_sizes_hold_reserves": solve_rules.RULES["fixed_sizes_hold_reserves"]
        }
        patch.setattr(solve_rules, "RULES", only)
        return compare._solve_outdated(folder, n)


def with_a_process_unit():
    """The site with a grid of 13 MW and a unit of 10 MW that runs at 4 MW or more, or not at all: 1 t/h and a tank."""
    n = site()
    n.generators.at["grid", "p_nom"] = 13.0
    n.add("Bus", "nh3", unit="t")
    n.add("Link", "hb", bus0="site", bus1="nh3", p_nom=10.0, efficiency=0.5, committable=True, p_min_pu=0.4)  # fmt: skip
    n.links["eh_process"] = True
    n.add("Load", "offtake", bus="nh3", p_set=1.0)
    n.add("Store", "tank", bus="nh3", e_nom=20.0, e_cyclic=True)
    return n


@pytest.mark.live_solve
def test_real_starts_are_looked_for_without_the_reserves_before_the_plan_goes_without_them(solved):  # fmt: skip
    """GK A on #3416: with the reserves held no plan with real starts exists here, without them one does. The plan
    without real starts comes only after both."""
    from services.solver import real_starts

    n = with_a_process_unit()
    status, condition, seen, said = solved(n)
    assert (status, condition) == ("ok", "optimal"), said[-600:]
    flow = n.links_t.p0["hb"]
    assert not flow.between(1e-3, 4.0 - 1e-3).any()  # off, or at its minimum load
    assert not real_starts.is_relaxed(n)
    assert H.state(n) == H.NOT_HELD
    assert "can't be run as planned" not in said


@pytest.mark.live_solve
def test_each_further_solve_gets_only_the_time_that_is_left(solved, monkeypatch):
    """Second pass on #3416: with the reserves held a run makes several solves, so the limit of the first is not theirs."""
    from services.solver import process_uc, real_starts

    left, given, real = iter((90.0, 60.0, 30.0)), [], real_starts.solve_plan_of
    monkeypatch.setattr(process_uc, "trial_time_limit", lambda *_a: next(left))
    monkeypatch.setattr(
        real_starts,
        "solve_plan_of",
        lambda *a, options, **kw: given.append(options["time_limit"]) or real(*a, options=options, **kw),
    )  # fmt: skip
    status, condition, *_ = solved(with_a_process_unit())
    assert (status, condition) == ("ok", "optimal")
    assert given == [90.0, 60.0]
