"""With line losses a line can be loaded up to its rating (E1-50).

By hand: 220 kV, r = 3 Ohm, 100 MW. The true loss at full load is 3 / 220² · 100² = 0.62 MW. The sending end counts
flow plus loss against the rating, so 100 MW less the loss are left. Before, the line stopped at 95.36 MW.
"""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services.solver import line_losses, solve_rules
from services.solver_service import SolverConfig

TRUE = 3 / 220**2 * 100**2


def _net(hours=2, load=300.0, cheap=10.0, **line):
    n = pypsa.Network()
    n.set_snapshots(range(hours))
    n.add("Bus", ["a", "b"], v_nom=220.0)
    n.add("Generator", "cheap", bus="a", p_nom=1e3, marginal_cost=cheap)
    n.add("Generator", "dear", bus="b", p_nom=1e3, marginal_cost=500.0)
    n.add("Load", "load", bus="b", p_set=load)
    n.add(
        "Line", "ab", bus0="a", bus1="b", **{"x": 10.0, "r": 3.0, "s_nom": 100.0} | line
    )
    return n


def _solve(n):
    status = n.optimize(
        solver_name="highs",
        transmission_losses=True,
        log_to_console=False,
    )
    assert status[1] == "optimal"


def _loss(n, name="ab"):
    return n.lines_t.loss[name]


def _sent(n, name="ab"):
    """Flow plus loss, which the rating limits."""
    return n.lines_t.p0[name] + _loss(n, name) / 2


@pytest.mark.parametrize("backwards", [False, True])
def test_a_line_is_loaded_up_to_its_rating(backwards):
    n = _net()
    if backwards:
        n.lines.loc["ab", ["bus0", "bus1"]] = ["b", "a"]
    _solve(n)
    if backwards:
        n.lines_t.p0, n.lines_t.p1 = n.lines_t.p1, n.lines_t.p0
    assert _sent(n).tolist() == pytest.approx([100.0, 100.0], rel=1e-6)
    # The segments lie on or above the true loss, by a tenth at most.
    assert (_loss(n) >= TRUE * 0.98).all() and (_loss(n) <= TRUE * 1.1).all()


def test_the_rating_of_the_hour_counts():
    n = _net(hours=4)
    n.lines_t.s_max_pu = pd.DataFrame({"ab": [1.0, 0.5, 0.33, 0.0]}, index=n.snapshots)
    _solve(n)
    assert _sent(n).tolist() == pytest.approx([100.0, 50.0, 33.0, 0.0], abs=1e-4)
    assert _loss(n).iloc[-1] == pytest.approx(0.0, abs=1e-9)


def test_solved_sizes_run_again_without_lost_load():
    n = _net(
        load=80.0,
        s_nom=0.0,
        s_nom_extendable=True,
        s_nom_max=300.0,
        capital_cost=1.0,
    )
    _solve(n)
    n.lines["s_nom"] = n.lines["s_nom_opt"]
    n.lines["s_nom_extendable"] = False
    assert n.lines.at["ab", "s_nom"] == pytest.approx(80.0, rel=0.03)
    n.generators.at["dear", "p_nom"] = 0.0
    _solve(n)


def test_a_small_line_elsewhere_changes_nothing():
    """All lines share the steps of the segments, which follow the smallest line."""
    n = _net()
    n.add("Bus", "c", v_nom=220.0)
    n.add("Line", "ac", bus0="a", bus1="c", x=10.0, r=3.0, s_nom=2.0)
    n.add("Load", "far", bus="c", p_set=1.9)
    _solve(n)
    assert _sent(n).tolist() == pytest.approx([100.0, 100.0], rel=1e-6)
    assert n.lines_t.p1["ac"].tolist() == pytest.approx([-1.9, -1.9])


def test_a_line_without_resistance_has_no_loss():
    n = _net()
    n.add("Line", "beside", bus0="a", bus1="b", x=10.0, r=0.0, s_nom=100.0)
    _solve(n)
    assert _loss(n, "beside").tolist() == pytest.approx([0.0, 0.0])
    # Alike and side by side, both carry the same: what the first can take beside its loss.
    assert n.lines_t.p0["beside"].tolist() == pytest.approx(
        (100.0 - _loss(n)).tolist(), rel=1e-6
    )


def test_a_transformer_is_loaded_up_to_its_rating():
    n = _net()
    n.remove("Line", "ab")
    n.add("Transformer", "ab", bus0="a", bus1="b", x=0.1, r=0.01, s_nom=100.0)
    _solve(n)
    t = n.transformers_t  # PyPSA leaves a transformer's loss out of p0
    assert (t.p0["ab"] + t.loss["ab"]).tolist() == pytest.approx([100.0] * 2, rel=1e-6)


def test_no_more_is_burnt_than_the_segments_allow():
    """Someone pays for taking power, so the solve wants every loss it can get."""
    n = _net(load=10.0, cheap=-50.0)
    n.generators.at["cheap", "p_min_pu"] = 0.01
    _solve(n)
    assert TRUE * 0.98 <= float(_loss(n).max()) <= TRUE * 1.1


def test_a_plan_with_losses_reads_out_of_date():
    n, rule = _net(), "line_losses_leave_the_rating"
    assert rule in solve_rules.touching(n, SolverConfig(transmission_losses=True))
    assert rule not in solve_rules.touching(n, SolverConfig())
    # What the energy-hub report and the study chain, with the sizing loop's stage, compare their stored rules with.
    state = {"solver_config": SolverConfig(transmission_losses=True)}
    project = SimpleNamespace(network=n, solver_state=state)
    assert rule in solve_rules.touching_in(project)
    assert rule in solve_rules.touching_with_a_margin(project)
    n.lines["r"] = 0.0
    assert not line_losses.touches(n, SolverConfig(transmission_losses=True))


def _fixed(n, kind, size):
    """``n`` with its sized branch entered as it would be built."""
    if n.is_solved:
        n.model.solver_model = None
    m = n.copy()
    df = m.c[kind].static
    if kind == "Line":
        if df.at["ab", "type"]:
            df.loc["ab", "num_parallel"] *= size / df.at["ab", "s_nom"]
        df.loc["ab", ["x", "r"]] *= df.at["ab", "s_nom"] / size
    df.loc["ab", "s_nom"] = size
    df["s_nom_extendable"] = False
    return m


def _cost(n):
    """With what PyPSA takes out of the objective: today's size of a sized branch at its price."""
    _solve(n)
    return float(n.objective + n.objective_constant)


def _sized(kind="Line", **more):
    n = _net(load=100.0, cheap=50.0)
    n.loads_t.p_set["load"] = [100.0, 60.0]
    n.remove("Line", "ab")
    size = {"s_nom": 25.0, "s_nom_extendable": True, "s_nom_max": 400.0}
    own = {"x": 10.0, "r": 9.0} if kind == "Line" else {"x": 0.1, "r": 0.02}
    n.add(kind, "ab", bus0="a", bus1="b", **{**size, **own, **more})
    return n


@pytest.mark.parametrize("dear", [False, True], ids=["cheap line", "dear line"])
@pytest.mark.parametrize("kind", ["Line", "Transformer"])
@pytest.mark.parametrize("rating", [1.0, [0.7, 1.0]], ids=["", "hourly"])
def test_a_sized_line_has_the_losses_of_its_size(kind, dear, rating):
    """Of 25 MVA today. A cheap line is built larger than the load needs, because that saves losses."""
    n = _sized(kind, capital_cost=20.0 if dear else 0.02)
    n.c[kind].dynamic["s_max_pu"]["ab"] = rating
    cost = _cost(n)
    size = n.c[kind].static.at["ab", "s_nom_opt"]
    paid = n.c[kind].static.at["ab", "capital_cost"]
    built = _fixed(n, kind, size)
    assert _cost(built) + paid * size == pytest.approx(cost, rel=1e-5)
    loss = n.c[kind].dynamic["loss"]["ab"], built.c[kind].dynamic["loss"]["ab"]
    assert loss[0].tolist() == pytest.approx(loss[1].tolist(), rel=1e-3, abs=1e-3)
    needed = max(100.0 / r for r in (n.c[kind].dynamic["s_max_pu"]["ab"]))
    assert dear or size > 1.3 * needed
    # No other size is cheaper.
    for other in (0.6, 0.8, 0.95, 1.05, 1.25, 2.0):
        if size * other <= 400.0:
            there = _cost(_fixed(n, kind, size * other)) + paid * size * other
            assert there >= cost * (1 - 1e-5)


def test_a_sized_line_held_at_a_size_has_the_losses_of_that_size():
    n = _sized(s_nom_min=200.0, capital_cost=1.0)
    n.lines["s_nom_max"] = 200.0
    _solve(n)
    assert _loss(n)[0] == pytest.approx(
        _loss(_solved(_fixed(n, "Line", 200.0)))[0], rel=1e-5
    )


def _solved(n):
    _solve(n)
    return n


@pytest.mark.parametrize("today, true", [(0.0, 0.3967), (20.0, 0.0992), (80.0, 0.3967)])
def test_one_line_for_80_mw_whatever_its_size_today(today, true):
    """3 Ohm as entered. From 0 MW that is its resistance at any size; from 20 MW it is a quarter once built.
    Half the loss is on either side of the flow, and flow plus loss count against the size."""
    n = _net(
        load=80.0,
        s_nom=today,
        s_nom_extendable=True,
        s_nom_max=300.0,
        capital_cost=50.0,
    )
    _solve(n)
    loss = _loss(n)[0]
    assert n.lines.at["ab", "s_nom_opt"] == pytest.approx(80.0 + 1.5 * loss, abs=1e-3)
    flow = n.lines_t.p0["ab"][0] - loss / 2
    built = today / n.lines.at["ab", "s_nom_opt"] if today > 0 else 1.0
    exact = 3 / 220**2 * built * flow**2
    assert exact == pytest.approx(true, rel=0.02)
    assert exact * (1 - 1e-6) <= loss <= exact * 1.045


@pytest.mark.parametrize("load", [2.0, 80.0, 250.0])
def test_the_largest_size_hardly_changes_the_loss(load):
    """Of a line that keeps its resistance. Its segments end at the largest size, however high that is."""
    seen = []
    for largest in (300.0, 2e3, 1e4, 1e6):
        n = _sized(s_nom=0.0, r=3.0, s_nom_max=largest, capital_cost=1.0)
        n.loads_t.p_set["load"] = n.loads["p_set"] = load
        _solve(n)
        true = 3 / 220**2 * n.lines_t.p0["ab"][0] ** 2
        seen.append(_loss(n)[0] / true)
    assert 0.99 <= min(seen) and max(seen) <= 1.045, seen


def test_a_line_of_size_0_keeps_its_typed_resistance():
    n = _sized(s_nom=0.0, capital_cost=1.0)
    _solve(n)
    flow = n.lines_t.p0["ab"] + _loss(n)
    assert _loss(n)[0] == pytest.approx(9 / 220**2 * flow[0] ** 2, rel=0.05)


def test_the_first_run_of_a_line_with_a_type_gives_what_the_second_gives():
    """Its resistance comes from the type, and PyPSA fills it in during the solve."""
    n = _net(load=100.0)
    n.remove("Line", "ab")
    kind = {"type": "Al/St 240/40 2-bundle 220.0", "length": 50.0, "s_nom": 400.0}
    n.add("Line", "ab", bus0="a", bus1="b", **kind)
    assert n.lines.at["ab", "r"] == 0.0
    assert line_losses.touches(n, SolverConfig(transmission_losses=True))
    _solve(n)
    first = _loss(n).tolist()
    _solve(n)
    assert first == pytest.approx(_loss(n).tolist())
    true = n.lines.at["ab", "r"] / 220**2 * n.lines_t.p0["ab"][0] ** 2
    assert first[0] == pytest.approx(true, rel=0.05)


@pytest.mark.parametrize("seed", range(3))
def test_a_ring_with_losses_costs_what_it_costs_once_built(seed):
    from services.solver.built_rings import Search
    from tests.test_built_rings import _random

    n = _random(seed, 2)
    n.lines["r"] = 0.2 * n.lines["x"]

    def solve():
        return n.optimize(
            solver_name="highs",
            transmission_losses=True,
            include_objective_constant=False,
        )

    report = Search(n, n.snapshots, solve).run()
    assert report.bound <= report.cost * (1 + 1e-6)
    n.model.solver_model = None
    m = n.copy()
    paid = 0.0
    for name in ("C0", "C1"):
        size = float(n.lines.at[name, "s_nom_opt"])
        paid += size * n.lines.at[name, "capital_cost"]
        if size < 1e-3:
            m.remove("Line", name)
            continue
        m.lines.loc[name, ["x", "r"]] *= m.lines.at[name, "s_nom"] / size
        m.lines.loc[name, "s_nom"] = size
        m.lines.loc[name, "s_nom_extendable"] = False
    assert _cost(m) + paid == pytest.approx(report.cost, rel=1e-4)


@pytest.mark.parametrize("tap", [0.9, 1.0, 1.1])
@pytest.mark.parametrize("sized", [False, True])
def test_a_transformer_with_a_tap_ratio_reaches_its_rating(tap, sized):
    n = _net()
    n.remove("Line", "ab")
    n.add("Transformer", "ab", bus0="a", bus1="b", x=0.1, r=0.01, s_nom=100.0)
    n.transformers["tap_ratio"] = tap
    if sized:
        n.transformers["s_nom_extendable"] = True
        n.transformers["s_nom_max"] = 100.0
    _solve(n)
    t = n.transformers_t
    assert (t.p0["ab"] + t.loss["ab"]).tolist() == pytest.approx([100.0] * 2, rel=1e-6)
    true = n.transformers.at["ab", "r_pu_eff"] * t.p0["ab"] ** 2
    assert t.loss["ab"].tolist() == pytest.approx(true.tolist(), rel=0.01)


def test_a_sized_line_without_a_largest_size():
    n = _sized(capital_cost=1.0)
    limited = _cost(n)
    n = _sized(capital_cost=1.0, s_nom_max=float("inf"))
    assert _cost(n) == pytest.approx(limited)
    # A line of size 0 keeps its resistance at every size, so its loss has no largest one.
    n = _sized(s_nom=0.0, s_nom_max=float("inf"))
    with pytest.raises(ValueError, match="“ab” needs a “Maximum capacity”"):
        _solve(n)


def test_the_segments_never_lie_below_the_loss():
    """In shares of the loss at full load, at every flow. Above it they are 0.64 % at most."""
    ends = line_losses.ENDS
    for k in range(1001):
        u = k / 1000
        there = max((a + b) * u - a * b for a, b in zip(ends, ends[1:]))
        assert -1e-12 <= there - u * u <= 0.0064 + 1e-12


def _app(n, install_network, **cfg):
    import queue
    import threading

    from services.solver_service import run_simulation

    n = install_network(n)
    log: queue.Queue = queue.Queue()
    status, _condition = run_simulation(
        SolverConfig(transmission_losses=True, voll=0.0, **cfg),
        n,
        threading.RLock(),
        threading.Event(),
        log,
        lambda **_kw: None,
    )
    assert status == "ok", "\n".join(map(str, log.queue))[-3000:]
    return n


def test_a_period_with_nothing_left_to_size_has_losses(install_network):
    n = _net(load=50.0)
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030, 2040], range(2)], names=["period", "timestep"]
        )
    )
    n.investment_periods = [2030, 2040]
    n.loads_t.p_set["load"] = 50.0
    n.add("Generator", "new", bus="a", marginal_cost=1.0, capital_cost=1.0)
    n.generators.loc["new", ["p_nom_extendable", "p_nom_max"]] = [True, 500.0]
    for df in (n.generators, n.lines):
        df["build_year"], df["lifetime"] = 2030, 40.0
    n = _app(n, install_network, multi_investment_periods=True, solve_strategy="myopic")
    true = 3 / 220**2 * n.lines_t.p0["ab"] ** 2
    assert (true > 0.1).all()
    assert _loss(n).tolist() == pytest.approx(true.tolist(), rel=0.05)


@pytest.mark.parametrize("fixed_sizes", ["off", "nameplate"])
def test_a_rolling_run_has_losses(fixed_sizes, install_network):
    n = _net(hours=6, load=50.0)
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    cfg = {"solve_strategy": "rolling", "rolling_horizon": 3, "rolling_overlap": 1}
    n = _app(n, install_network, fixed_sizes=fixed_sizes, **cfg)
    true = 3 / 220**2 * n.lines_t.p0["ab"] ** 2
    assert (true > 0.1).all()
    assert _loss(n).tolist() == pytest.approx(true.tolist(), rel=0.05)


def test_the_check_of_the_units_after_the_plan_has_losses():
    from services.solver import process_uc

    n = _net(load=50.0)
    cfg = SolverConfig(transmission_losses=True)
    status, _condition, cost = process_uc._solve_window(
        n, n.snapshots, False, cfg, {}, {}
    )
    assert status == "ok"
    assert _loss(n).tolist() == pytest.approx([3 / 220**2 * 50.0**2] * 2, rel=0.05)
    assert cost == pytest.approx(10.0 * 2 * (50.0 + _loss(n)[0]))


@pytest.mark.parametrize("largest", [300.0, float("inf")])
@pytest.mark.parametrize("kind", ["transformer", "typed line"])
def test_a_branch_without_a_size_today_has_the_losses_of_its_size(kind, largest):
    """Its impedance has no size to belong to yet, so it reads as infinite before the solve."""

    def net(s_nom, **more):
        n = _net(load=100.0)
        n.remove("Line", "ab")
        at = {"bus0": "a", "bus1": "b", "s_nom": s_nom, "s_nom_max": largest}
        at |= {"s_nom_extendable": True, "capital_cost": 1.0}
        if kind == "transformer":
            n.add("Transformer", "ab", x=0.1, r=0.01, tap_ratio=1.1, **at)
        else:
            of = {"type": "Al/St 240/40 2-bundle 220.0", "length": 50.0}
            n.add("Line", "ab", **of, **at, **more)
        _solve(n)
        c = n.c.transformers if kind == "transformer" else n.c.lines
        return c.dynamic.loss["ab"][0], c.static.at["ab", "s_nom_opt"]

    circuit = 3**0.5 * pypsa.Network().line_types.i_nom["Al/St 240/40 2-bundle 220.0"]
    today = 50.0 if kind == "transformer" else 220.0 * circuit
    loss, size = net(0.0, num_parallel=0.0)
    assert loss > 0.1
    assert (loss, size) == pytest.approx(net(today, num_parallel=1.0), rel=1e-5)


def test_the_readiness_check_asks_for_the_largest_size():
    from services.validation_service import validate_for_run

    def found(n, **cfg):
        issues = validate_for_run(
            n, SolverConfig(**{"transmission_losses": True} | cfg)
        )
        return [i for i in issues if i.code == "line_losses_need_a_largest_size"]

    n = _sized(s_nom=0.0, s_nom_max=float("inf"))
    (issue,) = found(n)
    assert issue.severity == "error"
    assert issue.message == (
        "With line losses on, “ab” needs a “Maximum capacity”, because it has no size today and no line type. Enter "
        "one, choose a line type or switch line losses off."
    )
    assert (
        found(n, transmission_losses=False) == found(n, fixed_sizes="nameplate") == []
    )
    for more in ({"s_nom": 50.0}, {"s_nom_max": 500.0}, {"r": 0.0}):
        n = _sized(**{"s_nom": 0.0, "s_nom_max": float("inf")} | more)
        assert found(n) == []
        _solve(n)


def test_a_line_that_is_switched_off_needs_no_largest_size():
    n = _sized(s_nom=0.0, s_nom_max=float("inf"))
    n.add("Line", "off", bus0="a", bus1="b", r=3.0, x=10.0, s_nom_extendable=True)
    assert line_losses.without_a_largest_size(n) == ["ab", "off"]
    n.lines.loc["off", "active"] = False
    assert line_losses.without_a_largest_size(n) == ["ab"]
    n.lines.loc["ab", "s_nom_max"] = 300.0
    assert line_losses.without_a_largest_size(n) == []
    _solve(n)
