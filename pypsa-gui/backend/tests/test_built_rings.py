# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A line that the solve sizes has the impedance of the size it gets (E1-42)."""

from __future__ import annotations

import itertools
import json
import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from services import solver_service as ss
from services.solver import built_rings, solve_rules
from services.solver.built_rings import Report, Search
from services.validation_service import validate_for_run


def _solver(n, **kw):
    return lambda: n.optimize(
        solver_name="highs", include_objective_constant=False, **kw
    )


def _ring(**ab) -> pypsa.Network:
    """Cheap power at a, 150 MW used at b. A candidate a-b beside a-c-b with 60 MW on each line, all of 10 ohm."""
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", ["a", "b", "c"], v_nom=110.0)
    n.add("Load", "use", bus="b", p_set=[150.0, 90.0])
    n.add("Generator", "unit", bus="a", p_nom=300.0, marginal_cost=1.0)
    n.add("Generator", "dear", bus="b", p_nom=1e4, marginal_cost=100.0)
    size = {"s_nom": 50.0, "s_nom_max": 300.0, "capital_cost": 20.0}
    n.add("Line", "ab", bus0="a", bus1="b", x=10.0, s_nom_extendable=True, **size | ab)
    n.add("Line", ["ac", "cb"], bus0=["a", "c"], bus1=["c", "b"], x=10.0, s_nom=60.0)
    return n


def _by_hand(n, sizes: dict[str, float]) -> float:
    """The cost with these sizes, on a copy in which the lines are typed in as they would be built."""
    if n.is_solved:
        n.model.solver_model = None
    m = n.copy()
    paid = 0.0
    for name, size in sizes.items():
        if size <= 0:
            m.remove("Line", name)
            continue
        today = m.lines.at[name, "s_nom"]
        m.lines.at[name, "x"] *= today / size if today > 0 else 1.0
        m.lines.loc[name, ["s_nom", "s_nom_extendable"]] = [size, False]
        paid += size * m.lines.at[name, "capital_cost"]
    status = m.optimize(solver_name="highs", include_objective_constant=False)
    return m.objective + paid if status[1] == "optimal" else np.inf


def test_the_plan_is_the_cheapest_of_all_sizes_by_hand():
    n = _ring()
    n.optimize(solver_name="highs")
    plain = _by_hand(n, {"ab": n.lines.at["ab", "s_nom_opt"]})
    report = Search(n, n.snapshots, _solver(n)).run()
    sizes = [0.0, 60.0, 100.0, 120.0, 122.5, 125.0, 127.5, 130.0, 160.0, 300.0]
    cheapest = min(_by_hand(n, {"ab": size}) for size in sizes)
    assert report.cost <= cheapest * (1 + 1e-4) < plain
    assert _by_hand(n, {"ab": n.lines.at["ab", "s_nom_opt"]}) == pytest.approx(
        report.cost, rel=1e-6
    )
    assert report.bound <= report.cost
    assert n.lines.loc["ab", ["s_nom", "s_nom_max", "x"]].tolist() == [50, 300, 10]


def _random(seed: int, count: int, unit: float = 0.0) -> pypsa.Network:
    r = np.random.default_rng(seed)
    n = pypsa.Network()
    n.set_snapshots(range(2))
    buses = [f"b{i}" for i in range(5)]
    n.add("Bus", buses, v_nom=110.0)
    n.add("Load", buses, bus=buses, p_set=r.uniform(10, 60, (2, 5)))
    n.add("Generator", buses, bus=buses, p_nom=r.uniform(20, 200, 5))
    n.generators["marginal_cost"] = r.uniform(1, 60, 5)
    n.add("Generator", [f"dear {b}" for b in buses], bus=buses, p_nom=1e3)
    n.generators.loc[n.generators.marginal_cost == 0, "marginal_cost"] = 300.0
    pairs = [(i, (i + 1) % 5) for i in range(5)] + [(0, 2)]
    for k, (i, j) in enumerate(pairs):
        size = {"s_nom": r.uniform(15, 60), "x": r.uniform(3, 30)}
        n.add("Line", f"L{k}", bus0=buses[i], bus1=buses[j], **size)
    for k in range(count):
        i, j = r.choice(5, 2, replace=False)
        size = {"s_nom": 40.0, "x": r.uniform(3, 30), "s_nom_max": 150.0}
        n.add(
            "Line",
            f"C{k}",
            bus0=buses[i],
            bus1=buses[j],
            s_nom_extendable=True,
            capital_cost=r.uniform(3, 60),
            s_nom_mod=unit,
            **size,
        )
    return n


@pytest.mark.parametrize("seed", [0, 2])
def test_random_networks_match_a_grid_of_sizes(seed):
    n = _random(seed, 2)
    report = Search(n, n.snapshots, _solver(n)).run()
    grid = [0, 30, 60, 100, 150]
    cheapest = min(
        _by_hand(n, {"C0": a, "C1": b}) for a, b in itertools.product(grid, grid)
    )
    assert report.cost <= cheapest * (1 + 1e-4)
    sizes = n.lines.s_nom_opt[["C0", "C1"]].to_dict()
    assert _by_hand(n, sizes) == pytest.approx(report.cost, rel=1e-5)
    assert not built_rings.misses(
        n, n.snapshots, {("Line", k): v for k, v in sizes.items() if v > 0}
    )


def test_the_prices_are_what_a_little_more_load_costs():
    n = _ring()
    assert not Search(n, n.snapshots, _solver(n)).run().prices_held
    price = n.buses_t.marginal_price["b"]
    cost = []
    for more in (-0.5, 0.5):
        m = _ring()
        m.loads_t.p_set.loc[0, "use"] += more
        cost.append(Search(m, m.snapshots, _solver(m)).run().cost)
    assert price[0] == pytest.approx(cost[1] - cost[0], rel=0.05)
    assert price[1] == pytest.approx(1.0, abs=0.01)


def test_the_report_says_what_todays_kind_of_plan_really_costs():
    n = _ring()
    n.optimize(solver_name="highs", include_objective_constant=False)
    says = n.objective
    real = _by_hand(n, {"ab": n.lines.at["ab", "s_nom_opt"]})
    report = Search(n, n.snapshots, _solver(n)).run()
    assert report.plain_says == pytest.approx(says, rel=1e-6)
    assert report.plain_costs == pytest.approx(real, rel=1e-6)
    assert report.cost < report.plain_costs


def test_out_of_time_keeps_the_best_plan_that_fits():
    n, now = _random(0, 2), iter(range(10**6))
    report = Search(
        n, n.snapshots, _solver(n), seconds=8, clock=lambda: next(now)
    ).run()
    assert report.not_tried > 0
    sizes = n.lines.s_nom_opt[["C0", "C1"]].to_dict()
    assert _by_hand(n, sizes) == pytest.approx(report.cost, rel=1e-5)


def test_a_search_that_ends_early_at_its_bound_is_not_out_of_time():
    n = _random(3, 2)
    report = Search(n, n.snapshots, _solver(n), seconds=1e6).run()
    assert report.gap < 1e-4 and report.not_tried == 0


def test_whole_units():
    n = _random(3, 2, unit=25.0)
    report = Search(n, n.snapshots, _solver(n)).run()
    size = n.lines.s_nom_opt.to_dict()
    assert report.prices_held  # neither a whole unit nor 0 can grow by a little
    # One unit more or less of each, and none of it.
    near = {
        c: {0.0, *(min(max(size[c] + d, 0.0), 150.0) for d in (-25.0, 0.0, 25.0))}
        for c in ("C0", "C1")
    }
    cheapest = min(
        _by_hand(n, {"C0": a, "C1": b}) for a, b in itertools.product(*near.values())
    )
    assert (n.lines.s_nom_opt[["C0", "C1"]] % 25 == 0).all()
    assert report.cost <= cheapest * (1 + 1e-3)


def _run(n, **cfg):
    """``(status, condition, log)`` of the app's own run."""
    log: queue.Queue = queue.Queue()
    status, condition = ss.run_simulation(
        ss.SolverConfig(voll=0.0, **cfg),
        n,
        threading.RLock(),
        threading.Event(),
        log,
        lambda **_kw: None,
    )
    return status, condition, "\n".join(map(str, log.queue))


def test_the_run_sizes_the_line_with_its_own_impedance(install_network):
    n = install_network(_ring())
    status, _condition, log = _run(n)
    assert status == "ok", log[-3000:]
    cheapest = min(
        _by_hand(_ring(), {"ab": s}) for s in (0.0, 100.0, 120.0, 125.0, 130.0, 200.0)
    )
    size = n.lines.at["ab", "s_nom_opt"]
    assert _by_hand(_ring(), {"ab": size}) <= cheapest * (1 + 1e-4)
    assert "line “ab” is sized in a ring" in log
    assert n.lines.loc["ab", ["s_nom", "s_nom_min", "s_nom_max", "x"]].tolist() == [
        50,
        0,
        300,
        10,
    ]
    facts = n.meta[built_rings.META_KEY]["ALL"]
    assert facts["more_as_entered"] > 0 and 0 <= facts["gap"] < 1
    json.dumps(facts, allow_nan=False)
    assert solve_rules.outdated(n, ss.SolverConfig()) == ()


def test_a_run_with_losses_counts_those_of_the_built_line(install_network):
    """The plan's losses are those of a run on the network with the built line typed in."""
    built = _ring()
    built.lines["r"] = 0.5
    n = install_network(built)
    status, _condition, log = _run(n, transmission_losses=True)
    assert status == "ok", log[-3000:]
    size, made = n.lines.at["ab", "s_nom_opt"], n.generators_t.p.sum(axis=1)
    assert size > 1 and (made > n.loads_t.p.sum(axis=1) + 0.1).all()
    typed = _ring(s_nom=size)
    typed.lines.at["ab", "x"] = 10.0 * 50.0 / size
    typed.lines["s_nom_extendable"] = False
    typed.lines["r"] = [0.5 * 50.0 / size, 0.5, 0.5]
    n = install_network(typed)
    status, _condition, log = _run(n, transmission_losses=True)
    assert status == "ok", log[-3000:]
    assert n.generators_t.p.sum(axis=1).tolist() == pytest.approx(
        made.tolist(), abs=0.05
    )


def test_a_second_run_with_losses_after_a_line_grew(install_network):
    """The losses have more segments then, and the prices of the first run's are still there."""
    n = _ring()
    n.lines["r"], n.lines["s_nom_extendable"] = 0.5, False
    n = install_network(n)
    assert _run(n, transmission_losses=True)[0] == "ok"
    n.lines.at["ab", "s_nom"] = 300.0
    status, _condition, log = _run(n, transmission_losses=True)
    assert status == "ok", log[-3000:]


def test_a_typed_line_gets_the_circuits_of_its_size():
    """The size of a typed line sets its number of circuits, also without a size today."""
    kind = "Al/St 240/40 4-bundle 380.0"
    typed = {"type": kind, "length": 50.0, "s_nom_max": 5e3, "capital_cost": 0.5}
    n = _ring(s_nom=0.0, num_parallel=0.0, **typed)
    n.buses["v_nom"] = 380.0
    n.lines.loc[["ac", "cb"], "x"] = 8.0
    report = Search(n, n.snapshots, _solver(n)).run()
    assert not report.keeps_ohms
    size = n.lines.at["ab", "s_nom_opt"]
    assert size > 1
    circuits = size / (3**0.5 * n.line_types.at[kind, "i_nom"] * 380.0)
    x = n.line_types.at[kind, "x_per_length"] * 50.0 / circuits
    p = n.lines_t.p0
    assert (p["ab"] * x).tolist() == pytest.approx((p["ac"] * 16.0).tolist(), rel=1e-4)


def test_a_run_on_the_solved_sizes_gives_the_same_plan(install_network):
    n = install_network(_ring())
    assert _run(n)[0] == "ok"
    flows, size = n.lines_t.p0.copy(), n.lines.at["ab", "s_nom_opt"]
    status, _condition, log = _run(n, fixed_sizes="capacity_run")
    assert status == "ok", log[-3000:]
    assert "sized in a ring" not in log
    assert n.lines.at["ab", "s_nom_opt"] == pytest.approx(size, abs=1e-5)
    pd.testing.assert_frame_equal(n.lines_t.p0, flows, atol=1e-2, rtol=0)
    assert n.lines.at["ab", "x"] == 10.0


def test_a_line_held_at_size_0_opens_its_ring(install_network):
    n = install_network(_ring(capital_cost=1e6))
    assert _run(n)[0] == "ok" and n.lines.at["ab", "s_nom_opt"] == 0
    assert n.lines_t.p0["ac"].tolist() == pytest.approx([60.0, 60.0])
    assert _run(n, fixed_sizes="capacity_run")[0] == "ok"
    assert n.lines_t.p0["ac"].tolist() == pytest.approx([60.0, 60.0])


@pytest.mark.parametrize(
    "cfg, code",
    [
        ({"sclopf": True, "sclopf_include_all_lines": True}, "sclopf_sizes_in_a_ring"),
        (
            {"solve_strategy": "rolling", "rolling_horizon": 2, "rolling_overlap": 0},
            "rolling_sizes_in_a_ring",
        ),
    ],
)
def test_n_1_and_windows_cant_choose_a_size_in_a_ring(install_network, cfg, code):
    n = install_network(_ring())
    issues = {i.code: i for i in validate_for_run(n, ss.SolverConfig(**cfg))}
    assert issues[code].severity == "error" and "line “ab”" in issues[code].message
    status, _condition, log = _run(n, **cfg)
    assert status not in ("ok", "optimal") and "line “ab”" in log
    # On fixed sizes both can run, with the impedances of those sizes.
    fixed = ss.SolverConfig(fixed_sizes="nameplate", **cfg)
    assert code not in {i.code for i in validate_for_run(n, fixed)}


def test_the_load_flow_after_the_solve_has_the_impedances_of_the_plan(install_network):
    """Without losses to speak of, the load flow gives the flows of the plan."""
    n = _ring()
    n.lines["r"] = 1e-4
    n.generators["control"] = ["Slack", "PQ"]
    n = install_network(n)
    status, _condition, log = _run(n, run_ac_pf_after_lopf=True)
    assert status == "ok", log[-3000:]
    solved = Search(m := _ring(), m.snapshots, _solver(m)).run() and m.lines_t.p0
    for name in ("ab", "ac"):
        assert n.lines_t.p0[name].tolist() == pytest.approx(
            solved[name].tolist(), abs=1.0
        )
    assert n.lines.at["ab", "x"] == 10.0


def test_each_period_sees_the_lines_as_they_are_built(install_network):
    """The line is built for 2030. In 2040 the load is higher, and power splits by the impedance it got."""
    n = _ring()
    n.set_investment_periods([2030, 2040])
    n.loads_t.p_set["use"] = [150.0, 90.0, 170.0, 90.0]
    n.lines["lifetime"] = n.generators["lifetime"] = 100.0
    n.lines["build_year"] = n.generators["build_year"] = 2030
    n = install_network(n)
    status, _condition, log = _run(
        n, solve_strategy="myopic", multi_investment_periods=True
    )
    assert status == "ok", log[-3000:]
    size = n.lines.at["ab", "s_nom_opt"]
    assert size > 1 and size != pytest.approx(50, abs=1)
    p = n.lines_t.p0
    assert (p["ab"] * 10 * 50 / size).tolist() == pytest.approx(
        (p["ac"] * 20).tolist(), abs=1e-2
    )
    assert n.lines.loc["ab", ["s_nom", "x"]].tolist() == [50, 10]
    assert set(n.meta[built_rings.META_KEY]) == {"2030"}


def test_the_check_of_the_flows_finds_a_wrong_one():
    n = _ring()
    Search(n, n.snapshots, _solver(n)).run()
    sizes = {("Line", "ab"): n.lines.at["ab", "s_nom_opt"]}
    assert built_rings.misses(n, n.snapshots, sizes) == []
    n.lines_t.p0["ab"] += 1.0
    assert built_rings.misses(n, n.snapshots, sizes) != []


def test_the_results_say_what_the_plan_counts():
    n = pypsa.Network()
    assert built_rings.notes(n) == []
    facts = {
        "sized": [["Line", "ab"]],
        "gap": 0.034,
        "more_as_entered": 0.017,
        "entered_fails": False,
        "not_tried": 0,
        "prices_held": False,
        "keeps_impedance": [],
    }
    n.meta[built_rings.META_KEY] = {"ALL": facts}
    assert built_rings.notes(n) == [
        "“ab” is in a ring, where power splits by impedance. The plan counts the impedance of the size it builds. No "
        "other sizes can make it more than 3.4% cheaper. A plan that uses the entered impedances, as before, "
        "would cost 1.7% more once it is built."
    ]
    facts |= {
        "more_as_entered": None,
        "entered_fails": True,
        "not_tried": 3,
        "keeps_impedance": ["cd"],
    }
    n.meta[built_rings.META_KEY] = {"2030": facts, "2040": {**facts, "gap": 0.0}}
    first, held, second, _held = built_rings.notes(n)
    assert first.startswith("2030: “ab”") and "could not serve all loads" in first
    assert "stopped at its limit of 20 hours" in first and "% cheaper" not in second
    assert held.startswith("2030: “cd” has no size today, so it keeps its entered")
    assert "or choose a line type" in held
    assert "prices" not in first
    facts["prices_held"] = True
    n.meta[built_rings.META_KEY] = {"ALL": facts}
    assert "The prices take the sizes as fixed" in built_rings.notes(n)[0]


def test_the_readiness_check_and_the_log_tell_of_the_many_solves():
    from services.validation_service import _check_sizes_in_rings

    n = _ring()
    (issue,) = _check_sizes_in_rings(n, ss.SolverConfig())
    assert issue.severity == "warning"
    assert issue.message.startswith("line “ab” (1 in all) is sized in a ring, so the ")
    assert "hundreds for four or more" in issue.message
    assert _check_sizes_in_rings(n, ss.SolverConfig(fixed_sizes="nameplate")) == []
    # The refusal says it already.
    assert _check_sizes_in_rings(n, ss.SolverConfig(sclopf=True)) == []
    said = []
    search = Search(n, n.snapshots, _solver(n), said.append)
    search.run()
    told = [text for text in said if text.startswith("Sizes in rings: solve ")]
    assert len(told) == search.report.solves // 10 >= 1
    assert "best plan so far" in told[-1]
    n.lines["s_nom_extendable"] = False
    assert _check_sizes_in_rings(n, ss.SolverConfig()) == []


def test_a_line_without_a_size_today_keeps_its_impedance():
    n = _ring(s_nom=0.0)
    report = Search(n, n.snapshots, _solver(n)).run()
    assert report.facts()["keeps_impedance"] == ["ab"]
    p = n.lines_t.p0
    assert p["ab"].tolist() == pytest.approx((2 * p["ac"]).tolist(), abs=1e-3)


@pytest.mark.parametrize(
    "limits, unit, size",
    [
        ({"s_nom_max": 110.0}, 40.0, 80.0),
        ({"s_nom_min": 50.0, "s_nom_max": 90.0}, 40.0, 80.0),
        ({"s_nom_min": 45.0, "capital_cost": 1e3}, 40.0, 80.0),
        ({"s_nom_min": 80.0, "capital_cost": 1e3}, 40.0, 80.0),
        ({"s_nom_max": 80.0}, 40.0, 80.0),
    ],
)
def test_whole_units_stay_within_the_limits(limits, unit, size):
    n = _ring(s_nom_mod=unit, **limits)
    report = Search(n, n.snapshots, _solver(n)).run()
    assert n.lines.at["ab", "s_nom_opt"] == pytest.approx(size)
    assert _by_hand(n, {"ab": size}) == pytest.approx(report.cost, rel=1e-5)


def test_limits_without_a_whole_unit_between_them():
    # It has to be built, and can't be.
    n = _ring(s_nom_mod=40.0, s_nom_min=50.0, s_nom_max=70.0)
    with pytest.raises(built_rings.NoPlan, match="units of 40 MVA fits line “ab”"):
        Search(n, n.snapshots, _solver(n)).run()
    # It can stay unbuilt.
    n = _ring(s_nom_mod=40.0, s_nom_max=30.0)
    report = Search(n, n.snapshots, _solver(n)).run()
    assert n.lines.at["ab", "s_nom_opt"] == pytest.approx(0.0, abs=1e-6)
    assert _by_hand(n, {"ab": 0.0}) == pytest.approx(report.cost, rel=1e-5)


def _limited(n, stops):
    """A solver that says for the solves in ``stops`` that it stopped at its time limit, with a plan in hand."""
    count, solve = itertools.count(), _solver(n)

    def run():
        status, condition = solve()
        return status, "time_limit" if stops(next(count)) else condition

    return run


@pytest.mark.parametrize(
    "stops",
    [lambda k: k == 0, lambda k: True, lambda k: k % 3 == 0],
    ids=["first", "all", "some"],
)
def test_a_solve_that_stops_at_the_solvers_limit_is_no_plan_by_itself(stops):
    n = _ring()
    status, condition = built_rings.size(n, n.snapshots, _limited(n, stops), print)
    assert (status, condition) == ("ok", "time_limit")
    size = n.lines.at["ab", "s_nom_opt"]
    assert built_rings.misses(n, n.snapshots, {("Line", "ab"): size}) == []
    assert _by_hand(n, {"ab": size}) == pytest.approx(n.objective, rel=1e-5)
    (note, *_) = built_rings.notes(n)
    assert "stopped at the solver's limit, so there may be a cheaper plan" in note
    assert "A higher limit in the solver settings may find it." in note
    if stops(1):  # the solve with the entered impedances comes second, after the bound
        assert "as before" not in note
    json.dumps(n.meta[built_rings.META_KEY], allow_nan=False)


def test_a_limit_without_any_plan_says_so():
    n = _ring()
    count, solve = itertools.count(), _solver(n)

    def run():
        return solve() if next(count) == 0 else ("warning", "time_limit")

    with pytest.raises(built_rings.NoPlan, match="Allow it more time"):
        built_rings.size(n, n.snapshots, run, print)


def _results(n):
    lines, flows = n.lines.copy(), n.lines_t.p0.copy()
    return n.objective, lines, flows, n.buses_t.marginal_price.copy(), dict(n.meta)


@pytest.mark.parametrize("before", [True, False], ids=["results", "no results"])
@pytest.mark.parametrize("why", [KeyboardInterrupt, built_rings.NoPlan("none")])
def test_a_stopped_or_failed_search_leaves_the_results_as_they_were(before, why):
    n = _ring()
    if before:
        built_rings.size(n, n.snapshots, _solver(n), print)
        n.loads_t.p_set *= 0.8
        was = _results(n)
    built_rings.forget(n)
    count, solve = itertools.count(), _solver(n)

    def run():
        if next(count) == 9:
            raise why
        return solve()

    with pytest.raises(type(why) if isinstance(why, Exception) else why):
        built_rings.size(n, n.snapshots, run, print)
    if not before:
        assert not n.is_solved and n.lines_t.p0.empty
        assert (n.lines.s_nom_opt == 0).all() and built_rings.notes(n) == []
        return
    now = _results(n)
    assert now[0] == was[0] and now[4] == was[4]
    for a, b in zip(now[1:4], was[1:4]):
        pd.testing.assert_frame_equal(a, b)
    assert n.lines.at["ab", "x"] == 10.0


@pytest.mark.parametrize(
    "limits, size",
    [
        ({"s_nom_mod": 60.0, "s_nom_max": 100.0}, 60.0),
        ({"s_nom_mod": 40.0, "s_nom_min": 50.0, "s_nom_max": 110.0}, 80.0),
    ],
)
def test_the_app_builds_whole_units_within_the_limits(limits, size, install_network):
    n = install_network(_ring(**limits))
    status, _condition, log = _run(n)
    assert status == "ok", log[-3000:]
    assert n.lines.at["ab", "s_nom_opt"] == pytest.approx(size)


@pytest.mark.parametrize("seed", range(4))
def test_random_networks_whose_limits_are_no_multiples_of_the_unit(seed):
    n = _random(seed, 2, unit=25.0)
    n.lines.loc["C0", ["s_nom_min", "s_nom_max"]] = [30.0, 110.0]
    n.lines.loc["C1", "s_nom_max"] = 60.0
    n.lines.loc["C1", "s_nom"] = 40.0
    report = Search(n, n.snapshots, _solver(n)).run()
    size = n.lines.s_nom_opt
    assert size["C0"] in (50.0, 75.0, 100.0) and size["C1"] in (0.0, 25.0, 50.0)
    cheapest = min(
        _by_hand(n, {"C0": a, "C1": b})
        for a, b in itertools.product((50.0, 75.0, 100.0), (0.0, 25.0, 50.0))
    )
    assert report.cost <= cheapest * (1 + 1e-3)


def test_all_searches_of_a_run_share_one_time_limit(monkeypatch):
    """A clock on which every solve takes half an hour."""
    now = [0.0]
    monkeypatch.setattr(built_rings, "_now", lambda: now[0])

    def solves(n):
        before, solve = now[0], _solver(n)

        def run():
            now[0] += 1800.0
            return solve()

        assert built_rings.size(n, n.snapshots, run, print)[0] == "ok"
        size = n.lines.at["ab", "s_nom_opt"]
        assert built_rings.misses(n, n.snapshots, {("Line", "ab"): size}) == []
        return (now[0] - before) / 1800.0

    n = _ring()
    built_rings.forget(n)
    first, second, third = solves(n), solves(n), solves(n)
    assert first > second > third
    assert third <= 10  # a plan and its prices, without a search
    assert "stopped at its limit of 20 hours" in built_rings.notes(n)[0]
    built_rings.forget(n)
    assert solves(n) == first


@pytest.mark.parametrize(
    "damaged",
    [
        "text",
        ["ab"],
        7,
        {"ALL": "text"},
        {"ALL": None},
        {"ALL": {"gap": 0.1}, "2030": {"sized": [["Line", "ab"]]}},
        {"ALL": {"sized": "ab", "gap": 0.1, "more_as_entered": 0.1}},
        {"ALL": {"sized": [["Line", 5]], "gap": 0.1, "more_as_entered": 0.1}},
        {"ALL": {"sized": [["Line", "ab"]], "gap": "big", "more_as_entered": 0.1}},
        {"ALL": {"sized": [["Line", "ab"]], "gap": [1], "more_as_entered": 0.1}},
        {"ALL": {"old_losses": "ab"}},
        {"ALL": {"old_losses": {"ab": 1}}},
    ],
)
def test_damaged_notes_in_a_file_say_nothing(damaged):
    n = _ring()
    n.meta[built_rings.META_KEY] = damaged
    assert built_rings.notes(n) == []


def test_long_names_and_many_entries_are_cut():
    n = _ring()
    many = {f"{k}" * 90: {"old_losses": ["x" * 500] * 50} for k in range(1000, 1500)}
    n.meta[built_rings.META_KEY] = many
    texts = built_rings.notes(n)
    assert len(texts) == 100 and max(map(len, texts)) < 800


def test_the_results_name_a_sized_line_outside_a_ring_with_todays_losses(
    install_network,
):
    def solved(**cfg):
        m = install_network(n.copy())
        status, _condition, log = _run(m, **cfg)
        assert status == "ok", log[-3000:]
        return m

    n = _ring(r=1.0)
    n.remove("Line", "ac")
    cfg = {"transmission_losses": True}
    done = solved(**cfg)
    (note,) = built_rings.notes(done)
    assert note.startswith("The losses of “ab” are those of the size it has today")
    assert built_rings.notes(solved()) == []
    # Entered as planned, the losses belong to the size.
    size = done.lines.at["ab", "s_nom_opt"]
    n.lines.loc["ab", ["x", "r"]] *= 50.0 / size
    n.lines.loc["ab", "s_nom"] = size
    n.lines.loc["ab", ["s_nom_min", "s_nom_max"]] = [0.995 * size, size]
    assert built_rings.notes(solved(**cfg)) == []
    # Held at one size, the solve has its impedance.
    n.lines.loc["ab", ["s_nom_min", "s_nom_max"]] = 2 * size
    assert built_rings.notes(solved(**cfg)) == []


@pytest.mark.parametrize("seed", range(3))
def test_a_ring_is_sized_with_line_losses_on(seed):
    """PyPSA adds half the loss to a line's stored flow. The rings are about the flow without it."""
    n = _random(seed, 2)
    n.lines["r"] = 0.2 * n.lines["x"]
    solve = _solver(n)

    def with_losses():
        return n.optimize(
            solver_name="highs",
            include_objective_constant=False,
            transmission_losses=ss._compute_loss_atol(n),
        )

    report = Search(n, n.snapshots, with_losses).run()
    size = n.lines.s_nom_opt[["C0", "C1"]]
    sizes = {("Line", name): float(mw) for name, mw in size.items()}
    assert built_rings.misses(n, n.snapshots, sizes) == []
    assert report.cost >= Search(n, n.snapshots, solve).run().cost * (1 - 1e-3)


def test_what_is_not_known_about_the_plan_as_before_is_not_said():
    fails = "could not serve all loads"
    # Known: its flows can't serve the loads.
    n = _ring()
    report = Report([("Line", "ab")], cost=100.0, bound=90.0)
    for costs, cost, says in [
        (np.inf, 100.0, fails),
        (np.inf, -5.0, fails),
        (np.nan, 100.0, None),
        (110.0, 100.0, "would cost 10.0% more"),
        (110.0, 0.0, None),
        (-4.0, -5.0, None),
    ]:
        report.plain_costs, report.cost = costs, cost
        n.meta[built_rings.META_KEY] = {"ALL": json.loads(json.dumps(report.facts()))}
        note = built_rings.notes(n)[0]
        assert ("as before" in note) == (says is not None)
        assert says is None or says in note


@pytest.mark.parametrize("without", [True, False], ids=["no plan", "a plan"])
def test_a_limit_says_nothing_about_the_plan_as_before(without):
    """The solver stops while it holds the sizes of the plan with the entered impedances."""
    n = _ring()
    search = Search(n, n.snapshots, _solver(n))
    built, solve, limited = search.built, search.solve, []

    def stopped():
        status, _condition = solve()
        return ("warning" if without else status), "time_limit"

    def first(sizes):
        if limited:
            return built(sizes)
        limited.append(sizes)
        search.solve = stopped
        try:
            return built(sizes)
        finally:
            search.solve = solve

    search.built = first
    report = search.run()
    assert limited and np.isnan(report.plain_costs)
    n.meta[built_rings.META_KEY] = {"ALL": report.facts()}
    assert "as before" not in built_rings.notes(n)[0]


def test_a_site_that_earns_from_export_can_serve_its_loads():
    n = _ring()
    n.add("Generator", "export", bus="b", sign=-1.0, p_nom=20.0, marginal_cost=-1e4)
    assert built_rings.size(n, n.snapshots, _solver(n), print)[0] == "ok"
    assert n.objective < 0
    assert "could not serve" not in built_rings.notes(n)[0]


def test_a_line_of_almost_no_size_opens_its_ring():
    n = _ring(capital_cost=1e6)
    built_rings.size(n, n.snapshots, _solver(n), print)
    n.lines.loc["ab", "s_nom_opt"] = 1e-7
    assert built_rings.misses(n, n.snapshots, {}) == []


def test_a_run_without_a_plan_keeps_the_notes_of_the_results_it_leaves(install_network):
    n = install_network(_ring())
    status, _condition, log = _run(n)
    assert status == "ok", log[-3000:]
    was, cost = built_rings.notes(n), n.objective
    n.loads_t.p_set *= 100.0
    status, _condition, log = _run(n)
    assert status != "ok" and n.objective == cost
    assert was and built_rings.notes(n) == was
