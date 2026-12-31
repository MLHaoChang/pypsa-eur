# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Studies that put the costs of several solves side by side say so where only some of them keep the reserves for running
without the grid. The site of ``test_held_reserves``: its battery of 15 MW can't hold them, one of 20 MW can.
"""

from __future__ import annotations

import queue
import threading

import pytest
from tests.test_held_reserves import ON, site
from tests.test_island_rows import _island

from services.adequacy import front, frontier, levers, redundancy
from services.adequacy.eh_review import review_report
from services.pypsa_service import PyPSAService
from services.reports.evidence import _t_frontier
from services.solver import held_reserves as H
from services.solver import island as rows
from services.solver_service import SolverConfig

CFG = SolverConfig(island_constraints=True, voll=10_000.0, ens_cap_permyriad=1000.0)
OK = ("ok", "optimal")
SAYS = "Plan without the reserves: “{}”. Its sizes can't keep them, so it can look too cheap."


@pytest.fixture(autouse=True)
def island(monkeypatch):
    monkeypatch.setattr(rows, "load_project_island", lambda: _island())


def given(n):
    PyPSAService.set_network(n)
    return n


def around():
    return {
        "lock": PyPSAService.get_lock(),
        "stop_event": threading.Event(),
        "log_queue": queue.SimpleQueue(),
    }


def test_redundancy_names_the_options_without():
    """In one hour without the grid the load needs the battery's reserve, or a spare battery."""
    table = redundancy.compare_redundancy_scenarios(
        given(site(grid_out=(5,))), CFG, scenarios=("base", "parallel_storage@1"), **around()
    )  # fmt: skip
    states = {o["scenario_id"]: o["island_reserves"] for o in table["options"]}
    assert all(o["status"] in OK for o in table["options"])
    assert states == {"base": H.NOT_HELD, "parallel_storage@1": H.HELD}
    assert table["reserves_note"].endswith(SAYS.format("base"))


def test_redundancy_says_nothing_where_all_keep_them():
    table = redundancy.compare_redundancy_scenarios(
        given(site(20.0)), CFG, scenarios=("base", "parallel_storage"), **around()
    )
    assert {o["island_reserves"] for o in table["options"]} == {H.HELD}
    assert table["reserves_note"] is None


def test_levers_name_the_options_without():
    """Three hours without the grid: a second battery of 10 MW carries the load through them at 4 h, and not at 1 h."""
    n = site(grid_out=(5, 6, 7))
    n.add("StorageUnit", "second", bus=n.storage_units.at["bess", "bus"], p_nom_extendable=True, p_nom_max=10.0,
          max_hours=1.0, capital_cost=1.0, cyclic_state_of_charge=True)  # fmt: skip
    table = levers.compare_lever_scenarios(
        given(n), CFG, kind="storage_duration", values=(1.0, 4.0), **around()
    )
    assert [o["island_reserves"] for o in table["options"]] == [H.NOT_HELD, H.HELD]
    assert table["reserves_note"].endswith(SAYS.format("Battery duration 1 h"))
    base = [("Base design", H.NOT_HELD)]
    assert SAYS.format("Base design") in levers.reserves_note(table["options"][1:], base)  # fmt: skip
    failed = {**table["options"][0], "status": "warning"}
    assert levers.reserves_note([failed, table["options"][1]]) is None


def swept(monkeypatch, states):
    """Every solve is the real one; only how it ends is told here."""
    left = iter(states)
    real = H.solve

    def solve(n, *a):
        ended = real(n, *a)
        n.meta[H.META_KEY] = {"state": next(left), "why": None}
        return ended

    monkeypatch.setattr(H, "solve", solve)


def test_the_frontier_names_the_points_without(monkeypatch):
    swept(monkeypatch, [H.HELD, H.NOT_HELD])
    got = frontier.run_frontier_sweep(
        given(site()), PyPSAService.get_lock(), CFG, [500.0, 100.0], restore_base=False
    )
    assert [p["island_reserves"] for p in got["points"]] == [H.HELD, H.NOT_HELD]
    assert got["reserves_note"].endswith(SAYS.format("ENS target 100‱"))
    assert got["warning"] == got["reserves_note"]


def test_the_front_names_the_points_without(monkeypatch):
    points = [
        {"index": i, "status": "ok", "island_reserves": how, "point": {}}
        for i, how in enumerate([H.HELD, H.NOT_HELD])
    ]
    for name in ("mark_dominance", "_flag_indistinct"):
        monkeypatch.setattr(front, name, lambda *_: None)
    monkeypatch.setattr(front, "degenerate_findings", lambda *_a, **_kw: {})
    result = {"warning": "Before.", "reference_co2_t_per_yr": None, "currency": "EUR"}
    front._finish(result, points, ON, "ens_cap", False)
    assert result["warning"].startswith("Before. Compare these costs")
    assert result["warning"].endswith(SAYS.format("#2"))


def test_a_point_of_the_front_carries_its_state():
    record, _ = front._solve_point(
        given(site(15.0)), CFG, PyPSAService.get_lock(), queue.SimpleQueue(), "ens_cap", 1000.0, None
    )  # fmt: skip
    assert (record["status"], record["island_reserves"]) == ("ok", H.NOT_HELD)


@pytest.mark.parametrize("how", [H.HELD, H.NOT_HELD])
def test_a_plan_picked_for_its_cost_has_the_sentence_beside_it(how):
    rows_ = [
        {"kind": "storage_duration", "value": v, "unit": "h", "status": "ok", "cost_at_target_eur": c, "island_reserves": s}
        for v, c, s in ((1.0, 10.0, how), (4.0, 20.0, H.HELD))
    ]  # fmt: skip
    points = [
        {"target_permyriad": t, "status": "ok", "island_reserves": s, "point": {}}
        for t, s in ((50.0, H.HELD), (20.0, how), (5.0, H.HELD))
    ]
    report = {
        "ens_cap_permyriad": 5.0,
        "sections": {
            "levers": {"payload": {"options": rows_, "reserves_note": "Note."}},
            "frontier": {
                "payload": {"points": points, "knee_index": 1, "reserves_note": "Note."}
            },
        },
    }
    found = {f["id"]: f["recommendation"] for f in review_report(report)["findings"]}
    for name in ("levers_best_option", "frontier_knee"):
        assert found[name].endswith("Note.") is (how == H.NOT_HELD), name


def test_the_table_of_a_report_has_the_sentence_too():
    points = [{"target_permyriad": 5.0, "status": "ok", "point": {}}]
    told = _t_frontier({"points": points, "reserves_note": "Note."}).caption
    assert told.endswith(". Note.")
    assert _t_frontier({"points": points}).caption + ". Note." == told
