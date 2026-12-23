# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Options that cost the same are a tie, and no redundancy wins it (E4-31).
The solve's rounding used to select a spare that brings nothing."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.adequacy import redundancy as R
from tests.test_redundancy_spare_delivers import _compare, _short_site, _with_link

COST = 7_028_065.933892949


def _option(sid, cost, *, meets=True, added=0.0):
    return {
        "scenario_id": sid,
        "status": "ok",
        "cost_at_target_eur": cost,
        "meets_target": meets,
        "added_mw": added,
        "not_applicable": False,
    }


def _select(*options, tolerance=1e-6):
    return R.select_redundancy_option(
        {"options": list(options), "cost_tolerance": tolerance}
    )


def _ids(options):
    return [o["scenario_id"] for o in options]


@pytest.mark.parametrize(
    "above, wins",
    [
        (0.0, "base"),  # exactly equal
        (5e-10, "base"),  # the hub's own rounding
        (0.99e-6 * COST, "base"),  # just inside
        (1.01e-6 * COST, "n1_generation"),  # just outside
    ],
)
def test_no_redundancy_wins_a_tie_and_only_a_tie(above, wins):
    sel = _select(
        _option("n1_generation", COST, added=5.0), _option("base", COST + above)
    )
    assert sel["selected_id"] == wins
    other = {"base": "n1_generation", "n1_generation": "base"}[wins]
    tie = wins == "base"
    assert _ids(sel["equal_cost"]) == ([other] if tie else [])
    assert _ids(sel["dominated"]) == ([] if tie else [other])


def test_only_the_option_with_redundancy_meets_the_target():
    sel = _select(
        _option("base", COST, meets=False), _option("n1_generation", COST, added=5.0)
    )
    assert sel["selected_id"] == "n1_generation" and sel["equal_cost"] == []


def test_equal_is_measured_against_the_cheapest_not_the_neighbour():
    sel = _select(
        _option("base", COST * (1 + 1.6e-6)),
        _option("parallel_storage@1", COST * (1 + 0.8e-6), added=1.0),
        _option("n1_generation", COST, added=2.0),
    )
    # Storage equals the cheapest and adds less; the base design does not equal it.
    assert sel["selected_id"] == "parallel_storage@1"
    assert _ids(sel["equal_cost"]) == ["n1_generation"]
    assert _ids(sel["dominated"]) == ["base"]
    assert sel["note"] == (
        "Equal cost within the accuracy of the solve: Parallel storage (1), "
        "Spare generation. The one that adds the least is selected."
    )


def test_an_option_without_a_cost_or_a_verdict_is_named_not_compared():
    base = {**_option("base", None), "status": "warning", "meets_target": None}
    nan = _option("n1_conversion", float("nan"))
    unknown = _option("parallel_storage@1", COST, meets=None)
    sel = _select(nan, base, unknown, _option("n1_generation", COST, added=5.0))
    assert sel["selected_id"] == "n1_generation"
    assert sel["note"] == (
        "Not compared: Spare conversion, Base design, Parallel storage (1)."
    )


def test_a_failed_option_is_never_compared_whatever_it_carries():
    good = _option("base", COST)
    for bad in (
        {"status": "error"},
        {"not_applicable": True},
        {"cost_at_target_eur": None},
    ):
        sel = _select({**_option("n1_generation", COST / 2), **bad}, good)
        assert (sel["selected_id"], sel["note"]) == (
            "base",
            "Not compared: Spare generation.",
        )


def test_costs_of_nothing_are_equal_and_an_older_table_has_the_smallest_tolerance():
    assert (
        _select(_option("n1_generation", 0.0), _option("base", 0.0))["selected_id"]
        == "base"
    )
    options = [_option("n1_generation", COST), _option("base", COST * (1 + 5e-7))]
    assert R.select_redundancy_option({"options": options})["selected_id"] == "base"


def test_only_a_base_design_that_wins_needs_nothing():
    # The base misses the target; the spare that meets it is not explained away.
    sel = _select(_option("base", COST, meets=False), _option("n1_generation", COST))
    assert sel["selected_id"] == "n1_generation" and sel["note"] is None
    # A table without the added power says nothing about it.
    old = _option("n1_generation", 2 * COST)
    del old["added_mw"]
    unbuilt = _option("n1_conversion", 2 * COST)
    assert _select(_option("base", COST), old, unbuilt)["note"] is None
    # 1 kW is equipment.
    one_kw = _option("n1_generation", 2 * COST, added=1e-3)
    assert _select(_option("base", COST), one_kw)["note"] is None


def test_an_option_the_words_do_not_know_keeps_its_id():
    assert R.option_words("n1_other@2") == "n1_other@2"


def test_an_option_that_did_not_solve_gets_no_added_power():
    failed = {"scenario_id": "n1_generation", "applied": [], "built_mw": None}
    never_ran = {"scenario_id": "n1_conversion", "applied": []}
    R._set_added_mw([failed, never_ran], {})
    assert "added_mw" not in failed and "added_mw" not in never_ran


def test_a_negative_cost_ties_by_its_size():
    sel = _select(_option("n1_generation", -COST), _option("base", -COST + 1.0))
    assert sel["selected_id"] == "base"


def test_the_note_says_what_the_selection_hides():
    unbuilt = _option("n1_generation", COST)
    skipped = {
        "scenario_id": "n1_conversion",
        "status": "not_applicable",
        "not_applicable": True,
    }
    assert _select(_option("base", COST), unbuilt, skipped)["note"] == (
        "No option adds any equipment: the site meets the target without it, "
        "so no extra equipment is recommended. Not compared: Spare conversion."
    )
    assert _select(_option("base", COST), {**unbuilt, "added_mw": 3.0})["note"] == (
        "Equal cost within the accuracy of the solve: Base design, "
        "Spare generation. No extra equipment is recommended."
    )
    dearer = _option("n1_generation", 2 * COST, added=3.0)
    assert _select(_option("base", COST), dearer)["note"] is None


def test_the_tolerance_is_the_accuracy_the_solves_ran_with():
    n = _short_site()

    def tolerance(*, whole=False, solver="highs", **options):
        cfg = SimpleNamespace(solver_name=solver, mip_gap=0.01, solver_options=options)
        return R._cost_tolerance(cfg, n, whole_units=whole)

    # No whole units: the MIP gap plays no part.
    assert tolerance() == 1e-6
    assert tolerance(mip_rel_gap=0.05, mip_feasibility_tolerance=1e-3) == 1e-6
    assert tolerance(solver="gurobi", IntFeasTol=1e-3, MIPGap=0.1) == 1e-6
    assert tolerance(solver="mosek", MSK_DPAR_MIO_TOL_REL_GAP=0.1) == 1e-6
    assert tolerance(time_limit=3600.0, threads=4) == 1e-6
    # The LP tolerances of any solver count, as text too.
    assert tolerance(dual_feasibility_tolerance="1e-4") == pytest.approx(1e-3)
    assert tolerance(ipm_optimality_tolerance=1e-4) == pytest.approx(1e-3)
    assert tolerance(solver="gurobi", OptimalityTol=1e-4) == pytest.approx(1e-3)
    # Whole units without a commitment: the solver's own gap, unless the user set one.
    assert tolerance(whole=True) == 1e-4
    assert tolerance(whole=True, mip_rel_gap=0.05) == 0.05
    n.generators["committable"] = True
    assert tolerance(whole=True) == 0.01
    assert tolerance(whole=True, mip_rel_gap=0.002) == 0.002
    # A solver whose gap option is unknown never received the gap.
    assert tolerance(whole=True, solver="other") == 1e-4
    # A commitment relaxed to an LP has the LP's accuracy.
    assert tolerance(whole=False) == 1e-6


@pytest.mark.live_solve
def test_units_built_in_whole_modules_have_the_accuracy_of_whole_numbers():
    n = _short_site()
    n.add(
        "Generator",
        "modular",
        bus="b",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_mod=5.0,
        p_nom_max=100.0,
        capital_cost=1e4,
        marginal_cost=20.0,
    )
    table, _ = _compare(n, "base", "n1_generation")
    assert table["cost_tolerance"] == 1e-4


@pytest.mark.live_solve
def test_whole_units_in_one_option_set_the_accuracy_of_the_whole_table():
    n = _short_site()
    # The standing fuel cell grows in whole modules, only in the option that enlarges it.
    n.add("Bus", "h2", carrier="H2")
    n.add(
        "Generator", "h2_supply", bus="h2", carrier="H2", p_nom=200.0, marginal_cost=5.0
    )
    _with_link(n, bus0="h2", bus1="b", p_nom=4.0, p_nom_mod=4.0, p_nom_extendable=False)
    table, by_id = _compare(n, "base", "n1_conversion", "n1_generation")
    assert by_id["n1_conversion"]["added_mw"] == pytest.approx(16.0)
    assert table["cost_tolerance"] == 1e-4


@pytest.mark.live_solve
def test_a_compare_records_what_each_option_added():
    table, by_id = _compare(_short_site(), "base", "n1_generation", "n1_conversion")
    assert by_id["base"]["added_mw"] == 0.0
    # 10 MW are missing; the spare link loses 5 % on the way.
    assert by_id["n1_generation"]["added_mw"] == pytest.approx(10.0, rel=0.01)
    assert by_id["n1_conversion"]["added_mw"] == pytest.approx(10.0 / 0.95, rel=0.01)
    assert table["cost_tolerance"] == 1e-6


@pytest.mark.live_solve
def test_a_site_without_a_shortfall_is_told_it_needs_nothing():
    table, _ = _compare(_short_site(120.0), "n1_generation", "base", "parallel_storage")
    assert table["selection"]["selected_id"] == "base"
    status, note = R.redundancy_section_status(table)
    assert status == "ok" and note.startswith("No option adds any equipment")
