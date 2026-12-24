# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The sizing loops count the feeders of must-stay-on buses as the study does (E4-49)."""

import sys
import threading
from pathlib import Path

import numpy as np
import pytest
from models.energy_hub import ImportOverlaySpec
from services.adequacy import critical_feeders as cf
from services.adequacy import loop_feeders as lf
from services.adequacy.enough_draws import draw_plan
from services.adequacy.mc import mc_adequacy
from services.solver_service import SolverConfig

from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))


def _simulate(hub, _areas, **sampling):
    return mc_adequacy(hub, **sampling)


def _drawn(plan, goal_h, **kw):
    return draw_plan(_simulate, plan.inputs, goal_h, feeders=plan, seed=3, **kw)


def _staged_microgrid():
    import eh_staged_hubs  # noqa: F401
    from project_templates import eh_templates as T

    return T.BUILDERS["eh_microgrid_staged"]()


def _hub(**kw):
    """The island of the study's own tests: 500 MW twice for 60 MW, a hospital of 10 MW behind one feeder."""
    n = _hub_with_one_critical_feeder(**kw)
    n.links = n.links.drop(index="import_poc")
    return n


def _hours(plan, draws):
    res = mc_adequacy(plan.inputs, draws=draws, max_draws=draws, seed=5)
    return cf.compose(
        res,
        plan.pockets,
        weights=plan.inputs.weights,
        periods=plan.inputs.periods,
    )


def test_the_loop_and_the_study_read_the_same_hours_on_the_same_plan():
    """The staged microgrid as shipped: one plan, the same draws and seed, the feeder in its bad case."""
    from services.adequacy.eh_stages import freeze_fixed_plan

    n = _staged_microgrid()
    cfg = SolverConfig()
    study = freeze_fixed_plan(
        n, cfg, threading.Lock(), overlay=ImportOverlaySpec(import_carriers=[])
    )
    loop = lf.snapshot(n, cfg=cfg)
    of_study = lf.Plan(
        study.mc_inputs, study.scope["critical_feeders"], study.critical_pockets
    )
    a, b = _hours(loop, 2000), _hours(of_study, 2000)
    assert a["lole_hours"] == pytest.approx(b["lole_hours"], rel=1e-12)
    assert a["by_period"].keys() == b["by_period"].keys()
    # By hand: 5.828 h a year behind the feeder, over 3 + 5 + 10 years.
    assert loop.added_h == pytest.approx(5.828 * 18, rel=1e-3)
    assert a["lole_hours"] > loop.added_h


def test_a_plan_is_met_only_with_the_hours_behind_the_feeder():
    n = _hub(feeder_rate=1e-4)
    plan = lf.snapshot(n)
    # By hand: 1e-4 x 8,760 h.
    assert plan.added_h == pytest.approx(0.876, rel=1e-6)
    near = _drawn(plan, 1.0)
    assert near["goal"]["verdict"] == "pass"
    assert near["lole_hours"] == pytest.approx(0.876, abs=1e-3)
    assert near["lole_ci"][0] >= 0.876 - 1e-6
    # The island alone is never short, so without the feeder this would be "met" as well.
    short = _drawn(plan, 0.5)
    assert short["goal"]["verdict"] == "miss"
    assert short["goal"]["range_h"] == [pytest.approx(0.876, abs=1e-3), None]


def test_the_feeders_alone_can_miss_the_goal():
    n = _hub(feeder_rate=0.01)
    plan = lf.snapshot(n)
    said = lf.feeders_alone(n, plan, 3.0, 1.0)
    assert "More supply can't reach the goal of at most 3 h a year" in said
    assert "“crit”" in said and "“crit_feeder”" in said and "87.6 h a year" in said
    assert lf.feeders_alone(n, plan, 100.0, 1.0) is None


def test_a_feeder_that_misses_the_goal_in_its_bad_case_only_asks_for_its_own_data():
    """GK A2: the staged microgrid's feeder is out 1.95 h a year in the good case and 5.83 h in the bad case."""
    n = _staged_microgrid()
    plan = lf.snapshot(n, cfg=SolverConfig())
    said = lf.feeders_alone(n, plan, 3.0 * 18, 18.0)
    assert said.startswith(
        "No plan can be shown to reach the goal of at most 3 h a year until you enter"
    )
    assert "“hospital_feeder”" in said and "can't reach" not in said
    assert "1.95 h a year in the good case and 5.83 h in the bad case" in said
    # Under the good case too, the goal can't be reached.
    assert "More supply can't reach" in lf.feeders_alone(n, plan, 1.0 * 18, 18.0)


def test_every_step_of_a_search_counts_the_same_hours_behind_the_feeders():
    """So the feeders never decide which plan wins."""
    n = _hub(feeder_rate=1e-4)
    n.add("Generator", "own", bus="crit", carrier="gas", p_nom=10.0)
    n.generators.loc["own", ["outage_rate_value", "mttr_hours"]] = [0.05, 10.0]
    plain = _hub(feeder_rate=1e-4)
    for net, drawn in ((plain, 0), (n, 1)):
        a = lf.snapshot(net)
        elsewhere = net.generators.index[net.generators["bus"] != "crit"]
        net.generators.loc[elsewhere, "p_nom"] *= 0.7
        b = lf.snapshot(net)
        assert a.added_h == b.added_h and (a.added_h > 0) == (not drawn)
        assert len(a.inputs.pockets) == len(b.inputs.pockets) == drawn
        for x, y in zip(a.inputs.pockets, b.inputs.pockets):
            assert x.feeders == y.feeders
            assert np.array_equal(x.load, y.load)


@pytest.mark.parametrize(
    ("what", "at"),
    [
        ("Link", {"bus0": "island", "bus1": "crit"}),
        # A CHP with its heat at bus1 and its electricity at bus2.
        ("Link", {"bus0": "island", "bus1": "heat", "bus2": "crit"}),
        ("Generator", {"bus": "crit"}),
        ("StorageUnit", {"bus": "crit"}),
    ],
)
def test_a_loop_that_may_build_at_the_pocket_is_not_refused(what, at):
    n = _hub(feeder_rate=0.01)
    n.add("Bus", "heat", carrier="heat")
    n.add(what, "new", p_nom_extendable=True, p_nom=0.0, **at)
    assert lf.feeders_alone(n, lf.snapshot(n), 3.0, 1.0) is None


def test_a_pocket_with_an_engine_of_its_own_is_drawn_as_in_the_study():
    n = _hub(feeder_rate=0.01)
    n.add("Generator", "own", bus="crit", carrier="gas", p_nom=10.0)
    n.generators.loc["own", ["outage_rate_value", "mttr_hours"]] = [0.05, 10.0]
    plan = lf.snapshot(n)
    assert [p.feeders[0][0] for p in plan.inputs.pockets] == ["crit_feeder"]
    assert plan.added_h == 0.0
    # Both out at once: 0.01 x 0.05 x 8,760 = 4.38 h a year.
    res = mc_adequacy(plan.inputs, draws=20000, max_draws=20000, seed=2)
    assert res["lole_hours"] == pytest.approx(4.38, rel=0.15)


def test_a_feeder_without_failure_data_leaves_the_plan_undecided():
    n = _hub(feeder_rate=1e-9)
    n.links.loc["crit_feeder", ["outage_rate_value", "mttr_hours"]] = np.nan
    plan = lf.snapshot(n)
    got = _drawn(plan, 3.0)
    assert got["goal"]["verdict"] == "not_confident"
    assert got["goal"]["held_by"] == ["crit_feeder"]
    from services.adequacy.lole_verdict import not_confident_copy

    said = not_confident_copy(got, 3.0, "a margin of 10 %")
    assert "it isn't known how long the load behind “crit_feeder”" in said
    assert "too rare to draw" not in said


def test_a_change_of_the_feeder_alone_makes_another_plan():
    a, b = (lf.snapshot(_hub(feeder_rate=q)) for q in (1e-4, 2e-4))
    assert a.digest("x") != b.digest("x")
    assert a.digest("x") == lf.snapshot(_hub(feeder_rate=1e-4)).digest("x")


def _two_feeders(mw, engine=False):
    n = _hub(feeder_rate=0.01)
    n.links.at["crit_feeder", "p_nom"] = mw
    n.add(
        "Link",
        "feeder_2",
        bus0="island",
        bus1="crit",
        carrier="AC",
        p_nom=mw,
        outage_rate_value=0.01,
        outage_rate_basis="EFORd",
        mttr_hours=8.0,
    )
    if engine:
        n.add(
            "Generator",
            "engine",
            bus="crit",
            carrier="gas",
            p_nom=5.0,
            outage_rate_value=0.05,
            outage_rate_basis="EFORd",
            mttr_hours=24.0,
        )
    return lf.snapshot(n)


@pytest.mark.parametrize("engine", [False, True])
def test_the_size_of_a_feeder_makes_another_plan(engine):
    """The search reuses the hours of a plan with the same key. Load 10 MW: at 6 MW each it takes both feeders."""
    small, large = _two_feeders(6.0, engine), _two_feeders(12.0, engine)
    assert small.digest("x") != large.digest("x")
    assert small.digest("x") == _two_feeders(6.0, engine).digest("x")
    if not engine:
        assert small.added_h == pytest.approx((1 - 0.99**2) * 8760)
        assert large.added_h == pytest.approx(0.01**2 * 8760)


def test_a_network_without_such_a_feeder_is_read_as_before():
    from services.adequacy.link_supply import sampled_fleet

    n = _hub()
    n.buses.loc["crit", "eh_critical"] = False
    plan = lf.snapshot(n)
    assert not plan.rows and plan.digest("x") == "x" and plan.added_h == 0.0
    before = sampled_fleet(n, keep_zero_capacity=True)
    assert [u.name for u in plan.inputs.units] == [u.name for u in before.units]
    assert not plan.inputs.pockets and not plan.inputs.fleet_notes


@pytest.mark.parametrize("url", ["coupling_loop", "margin_loop"])
def test_both_loops_say_so_before_the_first_solve(client, install_network, url):
    install_network(_hub(feeder_rate=0.01))
    cfg = {"solver_name": "highs", "voll": 10_000.0}
    assert client.put("/api/simulation/solver_config", json=cfg).status_code == 200
    body = {"target_lole_h": 3.0}
    r = client.post(f"/api/results/{url}", json=body)
    assert r.status_code == 422, r.text
    assert "“crit_feeder”" in r.text and "87.6 h a year" in r.text


@pytest.mark.parametrize("critical", [True, False])
def test_experts_reliability_check_does_not_call_the_goal_met_without_the_feeder(
    client, install_network, critical
):
    """Its simulation leaves the feeder out: at 0 h short of a goal of 3 h, only the reliability study can decide."""
    from tests.test_adequacy_mc_endpoint import _poll, _set_goal

    n = _hub(feeder_rate=0.01)
    n.buses.loc["crit", "eh_critical"] = critical
    install_network(n)
    _set_goal(target_lole_h=3.0)
    body = {"draws": 2000, "seed": 1, "cov_target": 0.05}
    r = client.post("/api/results/mc", json=body)
    assert r.status_code == 200, r.text
    got = _poll(client)
    assert got["status"] == "done", got
    goal = got["result"]["goal"]
    assert got["result"]["metrics"]["lole_hours"] == 0.0
    if critical:
        assert goal["verdict"] == "not_confident" and not goal["confident"]
        assert goal["feeders_left_out"] == ["crit_feeder"]
    else:
        assert goal["verdict"] == "pass" and "feeders_left_out" not in goal


def test_the_assumed_failure_data_do_not_say_reached_beside_an_undecided_goal(
    client, install_network
):
    """Both cases reach the goal, but the feeder's hours are not in them."""
    from tests.test_adequacy_mc_endpoint import _poll, _set_goal

    n = _hub(feeder_rate=0.01)
    gens = ["gen_a", "gen_b"]
    n.generators.loc[gens, ["outage_rate_value", "mttr_hours"]] = float("nan")
    n.generators["outage_range"] = ""
    n.generators.loc[gens, "outage_range"] = "battery"
    install_network(n)
    _set_goal(target_lole_h=500.0)
    r = client.post("/api/results/mc", json={"draws": 500, "seed": 1})
    assert r.status_code == 200, r.text
    result = _poll(client)["result"]
    said = result["assumed_ranges"]
    assert result["goal"]["verdict"] == "not_confident"
    assert said["text"] is None and said["figure"]
    assert said["bad_case"]["lole_h_per_year"] < 500.0
