"""The resize loops judge the goal in every stage (issue 53, STAGE-GOAL-1).

The loops draw a plan through ``site_shortfall.draw``. A staged plan can reach
the goal on the average over its years and miss it in its hardest stage; the
loop must then read "missed", and name the stage.
"""

from __future__ import annotations

import pytest

from services.adequacy import site_shortfall
from services.adequacy.eh_stages import FixedPlanSnapshot
from services.adequacy.lole_verdict import worse_stages
from tests import test_adequacy_coupling_endpoint as coupling
from tests import test_adequacy_margin_loop as margin
from tests.test_adequacy_enough_draws import _staged

#: The goal, in hours a year, and the plan's years.
GOAL, YEARS = 18.0, 15


def _site(early: float, late: float) -> FixedPlanSnapshot:
    """Five years with ``early`` MW of load and ten with ``late``, on two units of 10 MW, each out 5 % of the time."""
    return FixedPlanSnapshot(mc_inputs=_staged(early, late))


def test_a_plan_that_passes_on_the_average_misses_in_its_hardest_stage():
    """No load until 2035, then both units are needed: 21.9 hours a year short from 2035, 14.6 on the average."""
    site = _site(0.0, 5.0)
    on_average = site_shortfall.draw(site, YEARS * GOAL, seed=0)["goal"]
    assert on_average["verdict"] == "pass" and "stages" not in on_average
    goal = site_shortfall.draw(site, YEARS * GOAL, seed=0, every_stage=True)["goal"]
    early, late = goal["stages"]
    assert (goal["verdict"], goal["worst_stage"]["period"]) == ("miss", "2035")
    assert (early["verdict"], late["verdict"]) == ("pass", "miss")
    assert late["lole_h_per_year"] > GOAL > early["lole_h_per_year"]


def _run(client, install_network, monkeypatch, loop) -> None:
    """One short run of ``loop`` on its test file's stand-ins for the solve and the draws."""
    stubs = coupling._Stubs(lole_seq=[9.0, 0.2]) if loop is coupling else margin._Stubs()
    loop._install_stubs(monkeypatch, stubs)
    loop._setup(client, install_network)
    body = {"target_lole_h": 1.0, "draws": loop.DRAWS, "seed": loop.SEED, "max_solves": 2}
    assert client.post(loop.LOOP_URL, json=body).status_code == 200
    loop._poll(client)


def test_a_short_hard_stage_is_not_evened_out_by_a_long_easy_one():
    """Five years at 21.9 hours a year short, then fifteen at none: 5.5 on the average, goal 18."""
    site = FixedPlanSnapshot(mc_inputs=_staged(5.0, 0.0, years=(5.0, 15.0)))
    assert site_shortfall.draw(site, 20 * GOAL, seed=0)["goal"]["verdict"] == "pass"
    goal = site_shortfall.draw(site, 20 * GOAL, seed=0, every_stage=True)["goal"]
    assert (goal["verdict"], goal["worst_stage"]["period"]) == ("miss", "2030")
    assert [s["years"] for s in goal["stages"]] == pytest.approx([5.0, 15.0])


@pytest.mark.parametrize("loop", [coupling, margin], ids=["coupling", "margin"])
def test_both_loops_ask_for_every_stage(client, install_network, monkeypatch, loop):
    """What the loop asks of the draw: each stage by itself, as the Monte Carlo study does."""
    asked: list[dict] = []
    real = site_shortfall.draw

    def draw(frozen, goal_h, **kw):
        asked.append(kw)
        return real(frozen, goal_h, **kw)

    monkeypatch.setattr(site_shortfall, "draw", draw)
    _run(client, install_network, monkeypatch, loop)
    assert asked and all(kw.get("every_stage") is True for kw in asked)


def _stage(period: str, verdict: str, hours: float) -> dict:
    return {"period": period, "years": 5.0, "verdict": verdict, "lole_h_per_year": hours,
            "lole_ci_h_per_year": [hours, hours]}  # fmt: skip


def _judged(*stages: dict) -> dict:
    return {"stages": list(stages), "worst_stage": max(stages, key=lambda s: s["lole_h_per_year"])}


def test_each_stage_takes_the_worse_of_the_two_cases_it_must_hold_in():
    """2030 is worse in one case and 2035 in the other: the table shows both worse ones."""
    one = _judged(_stage("2030", "miss", 6.0), _stage("2035", "pass", 1.0))
    two = _judged(_stage("2030", "pass", 2.0), _stage("2035", "not_confident", 3.9))
    got = worse_stages(one, two)
    assert got["stages"] == [one["stages"][0], two["stages"][1]]
    assert got["worst_stage"] == one["stages"][0]  # a miss in one case stays a miss
    assert worse_stages(two, one) == got


def test_with_the_same_word_the_case_with_more_hours_counts():
    one = _judged(_stage("2030", "pass", 1.0), _stage("2035", "pass", 3.0))
    two = _judged(_stage("2030", "pass", 2.5), _stage("2035", "pass", 2.0))
    got = worse_stages(one, two)
    assert [s["lole_h_per_year"] for s in got["stages"]] == [2.5, 3.0]
    assert got["worst_stage"]["period"] == "2035"


def test_a_plan_of_one_stage_has_no_table():
    assert worse_stages({"verdict": "pass"}, {"verdict": "miss"}) == {}
