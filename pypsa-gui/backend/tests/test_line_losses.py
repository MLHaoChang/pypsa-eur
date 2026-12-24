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
from services.solver.assumptions import _compute_loss_atol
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
        transmission_losses=_compute_loss_atol(n),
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
