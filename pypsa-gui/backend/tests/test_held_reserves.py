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

import pytest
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
    assert "keeps the reserves" in said and "can't keep" not in said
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
    assert mark["state"] == H.NOT_HELD and len(mark["rows"]) == 1
    assert "short by" in mark["why"] and "can size" not in mark["why"]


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

    def attempt():
        n.meta.pop(rows.RESERVE_META)
        n._island_facts = {"skipped": "x"}
        return "ok", "optimal"

    assert not H._serves_more_without(n, attempt, shed=0.0)
    assert (n.meta[rows.RESERVE_META], n._island_facts) == ({"seconds": 5.0}, {"n_plus_k": 1})  # fmt: skip


def test_limits_for_another_frequency_name_the_settings(solved):
    island = {**_island(), "f_hz": 60.0}
    n = site()
    status, _, tries, _ = solved(n, island=island)
    assert status in ("ok", "optimal") and tries == [False]
    assert (
        "60 Hz" in n.meta[H.META_KEY]["why"]
        and "sizes" not in n.meta[H.META_KEY]["why"]
    )


def test_a_wrong_setting_stays_a_refusal(solved):
    n = site()
    status, condition, tries, _ = solved(n, island=_island(sustained_h=100.0))
    assert (
        status == "error" and condition.startswith("island_refused") and tries == [True]
    )
    assert H.META_KEY not in n.meta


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


def test_every_kind_of_solve_with_the_rule_off_drops_the_old_mark():
    """Also one in windows, which never asks whether the sizes are fixed."""
    n = site()
    n.meta[H.META_KEY] = {"state": H.NOT_HELD, "why": "x", "rows": []}
    rows._wrap_with_island(n, None, SolverConfig(solve_strategy="rolling"))
    assert n.meta[H.META_KEY]["state"] == H.OFF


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


def test_applied_cuts_are_named_where_no_plan_keeps_everything(monkeypatch):
    n, ends = site(), [("warning", "infeasible"), ("ok", "optimal")]
    monkeypatch.setattr(rows, "load_project_island", lambda: {**_island(), "cuts": [{}]})  # fmt: skip
    H.solve(n, ON, lambda: ends.pop(0), lambda _: None)
    assert H.said(n.meta).endswith("among them, and can be the cause.")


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
    assert not H.reaches(free, ON)
    assert H.reaches(
        free, SolverConfig(island_constraints=True, fixed_sizes="nameplate")
    )
