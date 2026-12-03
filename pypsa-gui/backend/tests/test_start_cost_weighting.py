"""DC study chain 02 (GK A plan C1-C3): the solve weights a start-up or shut-down cost like a marginal cost.

PyPSA 1.1.2 enters ``start_up_cost`` and ``shut_down_cost`` as ``var × cost``, unweighted, and multiplies
``stand_by_cost`` by the objective weighting. ``process_uc.add_start_cost_weighting`` adds the missing
(w − 1) × cost × var, so each objective below equals a hand-summed literal.
"""

from __future__ import annotations

import logging

import pandas as pd
import pypsa
import pytest

from services.solver import process_uc as U

logging.getLogger("pypsa").setLevel(logging.ERROR)
logging.getLogger("linopy").setLevel(logging.ERROR)


def _net(load, *, cost_attr, cost, before, multi=False, process=False):
    n = pypsa.Network()
    if multi:
        n.set_snapshots(
            pd.MultiIndex.from_tuples(
                [(2030, 0), (2040, 0)], names=["period", "timestep"]
            )
        )
        n.set_investment_periods([2030, 2040])
        n.investment_period_weightings["objective"] = [1.0, 0.5]
    else:
        n.set_snapshots([0, 1])
    n.snapshot_weightings.loc[:, "objective"] = [1.0, 3.0]
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=load)
    # p_min_pu = 1: the unit is on exactly when the load is, so the start or shut-down hour is forced.
    n.add(
        "Generator",
        "g",
        bus="b",
        p_nom=10.0,
        marginal_cost=1.0,
        committable=True,
        p_min_pu=1.0,
        up_time_before=before,
        **{cost_attr: cost},
    )
    if process:
        n.add("Bus", "fuel")
        n.add("Generator", "src", bus="fuel", p_nom=100.0)
        n.add(
            "Link",
            "unit",
            bus0="fuel",
            bus1="b",
            p_nom=10.0,
            committable=True,
            p_min_pu=0.0,
            eh_process=True,
            start_up_cost=5.0,
        )
    return n


def _solve(n):
    status, _ = n.optimize(
        solver_name="highs",
        include_objective_constant=False,
        multi_investment_periods=isinstance(n.snapshots, pd.MultiIndex),
        extra_functionality=U.wrap_start_cost_weighting(n, None),
        solver_options={"output_flag": False},
    )
    assert status == "ok"
    return float(n.objective)


@pytest.mark.parametrize(
    ("cost_attr", "load", "before", "want"),
    [
        # a start in snapshot 1 (weight 3): 3 × 100 start + 3 × 10 MWh × 1 EUR
        ("start_up_cost", [0.0, 10.0], 0, 330.0),
        # a shut-down in snapshot 1: 3 × 100 + 1 × 10 MWh (on in snapshot 0 only)
        ("shut_down_cost", [10.0, 0.0], 1, 310.0),
        # stand-by: PyPSA weights it already, so the term leaves it alone: (1 + 3) × (100 + 10)
        ("stand_by_cost", [10.0, 10.0], 1, 440.0),
    ],
)
def test_each_commitment_cost_is_weighted_once(cost_attr, load, before, want):
    assert _solve(
        _net(load, cost_attr=cost_attr, cost=100.0, before=before)
    ) == pytest.approx(want)


@pytest.mark.parametrize(
    ("cost_attr", "load", "before", "want"),
    [
        # period 2040 weighs 3 × 0.5 = 1.5: 1.5 × 100 + 1.5 × 10
        ("start_up_cost", [0.0, 10.0], 0, 165.0),
        ("shut_down_cost", [10.0, 0.0], 1, 160.0),
    ],
)
def test_multi_period_discount_is_included(cost_attr, load, before, want):
    assert _solve(
        _net(load, cost_attr=cost_attr, cost=100.0, before=before, multi=True)
    ) == pytest.approx(want)


def test_unweighted_network_is_untouched():
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
    n.snapshot_weightings.loc[:, "objective"] = 1.0
    assert U.wrap_start_cost_weighting(n, None) is None
    assert _solve(n) == pytest.approx(110.0)


def test_reader_prices_what_the_objective_priced():
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
    _solve(n)
    assert U.priced_start_cost(
        n, "Generator", "g", "start_up_cost", n.generators_t.start_up["g"]
    ) == pytest.approx(300.0)


def test_a_cost_the_term_does_not_cover_is_still_refused():
    from services.process_template_rules import refusals

    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0, process=True)
    assert [u[1] for u in U.start_cost_term_units(n)] == ["g"]
    assert [u[1] for u in U.unweighted_start_cost_units(n)] == ["unit"]
    why = [r for r in refusals(n) if "start_up_cost" in r]
    assert len(why) == 1 and "'unit'" in why[0]


def test_objective_weight_is_pypsas_marginal_weighting():
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0, multi=True)
    _solve(n)  # the weight follows PyPSA's own multi-invest flag, which a solve sets
    assert U.objective_weight(n).tolist() == [1.0, 1.5]
    assert U.objective_weight(n, n.snapshots[1:]).tolist() == [1.5]


def test_a_non_process_link_is_covered_and_priced_weighted():
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
    n.generators.at["g", "start_up_cost"] = 0.0
    n.generators.at["g", "committable"] = False
    n.add("Bus", "fuel")
    n.add("Generator", "src", bus="fuel", p_nom=100.0)
    n.add(
        "Link",
        "unit",
        bus0="fuel",
        bus1="b",
        p_nom=10.0,
        committable=True,
        p_min_pu=1.0,
        up_time_before=0,
        start_up_cost=100.0,
    )
    n.generators.at["g", "p_nom"] = 0.0
    assert [u[:2] for u in U.start_cost_term_units(n)] == [("Link", "unit")]
    assert _solve(n) == pytest.approx(
        300.0
    )  # the start at weight 3; the link's energy is free
    assert U.priced_start_cost(
        n, "Link", "unit", "start_up_cost", n.links_t.start_up["unit"]
    ) == pytest.approx(300.0)


def test_a_process_unit_is_priced_as_pypsa_priced_it():
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0, process=True)
    starts = pd.Series([0.0, 1.0], index=n.snapshots)
    assert U.priced_start_cost(
        n, "Link", "unit", "start_up_cost", starts
    ) == pytest.approx(5.0)
    assert U.priced_start_cost(n, "Generator", "g", "start_up_cost", None) == 0.0


def test_a_network_with_scenarios_is_not_covered():
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
    n.set_scenarios({"a": 0.5, "b": 0.5})
    assert U.start_cost_term_units(n) == []
    left = U.unweighted_start_cost_units(n)
    assert left and all("'g'" in u[1] for u in left)


def test_no_term_without_a_start_cost_and_none_for_a_relaxed_unit():
    n = _net([0.0, 10.0], cost_attr="stand_by_cost", cost=100.0, before=1)
    assert U.wrap_start_cost_weighting(n, None) is None  # weighted, but no start cost
    # A unit relaxed to plain for the plan (`relax_for_plan`) has no start-up variable: no term, no error.
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
    n.generators.at["g", "committable"] = False
    n.optimize.create_model()
    n.generators.at["g", "committable"] = True
    assert U.add_start_cost_weighting(n, n.snapshots) == 0
    # The variable exists for another unit but not for this one.
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
    n.add("Generator", "h", bus="b", p_nom=10.0, committable=True, start_up_cost=1.0)
    n.generators.at["g", "committable"] = False
    n.optimize.create_model()
    n.generators.at["g", "committable"] = True
    assert U.add_start_cost_weighting(n, n.snapshots) == 1


def test_the_log_says_the_term_is_on():
    import queue

    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
    q = queue.SimpleQueue()
    fn = U.wrap_start_cost_weighting(n, None, q)
    n.optimize(
        solver_name="highs",
        include_objective_constant=False,
        extra_functionality=fn,
        solver_options={"output_flag": False},
    )
    assert "1 term(s)" in q.get_nowait()


def test_no_log_line_when_no_term_was_added():
    import queue

    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
    q = queue.SimpleQueue()
    fn = U.wrap_start_cost_weighting(n, None, q)  # built while the unit is committable
    n.generators.at["g", "committable"] = (
        False  # then relaxed to plain, as `relax_for_plan` does
    )
    n.optimize(
        solver_name="highs",
        include_objective_constant=False,
        extra_functionality=fn,
        solver_options={"output_flag": False},
    )
    assert q.empty()


def test_the_validation_warning_drops_only_for_units_the_term_covers():
    # GK A F4 (mutant M2d): the covered generator is weighted and not listed; the process unit still warns.
    from services.validation_service import _check_unweighted_start_costs

    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0, process=True)
    warned = {(i.component_class, i.name) for i in _check_unweighted_start_costs(n)}
    assert ("Link", "unit") in warned
    assert not any(name == "g" for _c, name in warned)
