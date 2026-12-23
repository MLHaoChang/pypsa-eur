# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Options that cost the same are a tie, and no redundancy wins it (E4-31).
The solve's rounding used to select a spare that brings nothing."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.adequacy import redundancy as R
from tests.test_redundancy_spare_delivers import _compare, _short_site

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

    def tolerance(**kw):
        cfg = SimpleNamespace(solver_name="highs", mip_gap=0.01, **kw)
        return R._cost_tolerance(cfg, n)

    # No whole units: the MIP gap plays no part.
    assert tolerance() == 1e-6
    loose = {"dual_feasibility_tolerance": 1e-4}
    assert tolerance(solver_options=loose) == pytest.approx(1e-3)
    n.generators["committable"] = True
    assert tolerance() == 0.01
    assert tolerance(solver_options={"mip_rel_gap": 0.002}) == 0.002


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
