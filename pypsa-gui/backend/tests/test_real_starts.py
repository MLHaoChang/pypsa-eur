"""Prices after a plan with real starts and stops: the same model again with the starts fixed (E1-30, part 2)."""

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver import real_starts as RS

HIGHS = {
    "solver_name": "highs",
    "assign_all_duals": True,
    "include_objective_constant": False,
    "solver_options": {"output_flag": False, "mip_rel_gap": 1e-6},
}


def by_hand():
    """Three hours, demand 5, 5 and 2. The unit: 10 MW, minimum 4, 10 EUR/MWh, 30 EUR a start. Bought: 100 EUR/MWh.

    It runs in the first two hours, not in the third (2 is below its minimum, and a surplus has no outlet):
    30 + 2 x 5 x 10 + 2 x 100 = 330. One more MWh costs 10, 10 and 100."""
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", "b")
    n.add("Load", "d", bus="b", p_set=[5.0, 5.0, 2.0])
    n.add(
        "Generator",
        "unit",
        bus="b",
        p_nom=10,
        p_min_pu=0.4,
        marginal_cost=10,
        start_up_cost=30,
        committable=True,
        up_time_before=0,
    )
    n.add("Generator", "bought", bus="b", p_nom=50, marginal_cost=100)
    return n


def sized():
    """A process link whose minimum load is above the demand, PV and a tank sized with it."""
    n = pypsa.Network()
    n.set_snapshots(range(24))
    n.add("Bus", ["e", "h"])
    sun = np.clip(np.sin((np.arange(24) - 6) / 12 * np.pi), 0, None)
    n.add(
        "Generator", "pv", bus="e", p_nom_extendable=True, capital_cost=90, p_max_pu=sun
    )
    n.add("Generator", "grid", bus="e", p_nom=50, marginal_cost=100.0)
    n.add("Generator", "buy", bus="h", p_nom=50, marginal_cost=300.0)
    n.add(
        "Link",
        "proc",
        bus0="e",
        bus1="h",
        p_nom=20,
        efficiency=0.5,
        committable=True,
        p_min_pu=0.4,
        min_up_time=4,
        min_down_time=4,
        start_up_cost=50,
    )
    n.add(
        "Store", "tank", bus="h", e_nom_extendable=True, capital_cost=5, e_cyclic=True
    )
    n.add("Load", "d", bus="h", p_set=3.0)
    return n


def price(n):
    return RS.price_with_fixed_starts(
        n, solver_name="highs", solver_options={"output_flag": False}
    )


def test_the_prices_and_the_cost_of_the_hand_case():
    n = by_hand()
    assert n.optimize(**HIGHS) == ("ok", "optimal")
    assert n.objective == pytest.approx(330)
    assert (n.buses_t.marginal_price["b"] == 0).all()  # a MIP has no prices
    r = price(n)
    assert r.ok and r.reason is None
    assert (r.first_cost, r.cost, n.objective) == pytest.approx((330, 330, 330))
    assert n.buses_t.marginal_price["b"].tolist() == pytest.approx([10, 10, 100])
    assert n.generators_t.p["unit"].tolist() == pytest.approx([5, 5, 0])
    assert n.generators_t.status["unit"].tolist() == [1, 1, 0]


def test_on_and_off_are_fixed_at_whole_numbers_whatever_the_solver_left():
    """SP20 on 0823886e: a solver's 0.9999999 is "on", and the LP runs the unit as on."""
    n = by_hand()
    assert n.optimize(**HIGHS) == ("ok", "optimal")
    name = "Generator-status"
    v = n.model.variables[name]
    v.solution = v.solution * 0.9999999
    assert n.model.variables[name].solution.max().item() < 1.0
    r = price(n)
    assert r.ok and r.cost == pytest.approx(330)
    assert n.generators_t.status["unit"].tolist() == [1.0, 1.0, 0.0]  # exactly


def test_sizes_stay_free_so_a_new_asset_earns_its_cost():
    relaxed = sized()
    relaxed.optimize(linearized_unit_commitment=True, **HIGHS)
    n = sized()
    n.optimize(**HIGHS)
    assert (
        n.objective > relaxed.objective * 1.02
    )  # the case tells the two methods apart
    before = n.generators.p_nom_opt["pv"], n.stores.e_nom_opt["tank"]
    r = price(n)
    assert r.ok and r.cost == pytest.approx(r.first_cost)
    assert (n.generators.p_nom_opt["pv"], n.stores.e_nom_opt["tank"]) == pytest.approx(
        before
    )
    income = float((n.buses_t.marginal_price["e"] * n.generators_t.p["pv"]).sum())
    assert income == pytest.approx(90 * n.generators.p_nom_opt["pv"])


def test_units_bought_in_whole_numbers_are_fixed_too():
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Load", "d", bus="b", p_set=[7.0, 3.0])
    n.add(
        "Generator",
        "m",
        bus="b",
        p_nom_extendable=True,
        p_nom_mod=5,
        capital_cost=20,
        marginal_cost=10,
    )
    n.add("Generator", "bought", bus="b", p_nom=50, marginal_cost=100)
    n.optimize(**HIGHS)
    assert n.generators.p_nom_opt["m"] == pytest.approx(10)
    assert RS.whole_variables(n.model) == ["Generator-n_mod"]
    assert price(n).ok
    assert n.generators.p_nom_opt["m"] == pytest.approx(10)
    assert n.buses_t.marginal_price["b"].tolist() == pytest.approx([10, 10])


def _frames(n):
    return {
        "price": n.buses_t.marginal_price.copy(),
        "p": n.generators_t.p.copy(),
        "status": n.generators_t.status.copy(),
        "sizes": n.generators.p_nom_opt.copy(),
        "cost": n.objective,
        "model": n.model.solution["Generator-p"].to_series(),
        "model cost": n.model.objective.value,
    }


@pytest.mark.parametrize(
    "answer, value, reason",
    [
        (("warning", "infeasible"), None, "not_solved:infeasible"),
        (("ok", "suboptimal"), None, "not_solved:suboptimal"),
        (("ok", "optimal"), 400.0, "cost_above_first"),
        (("ok", "optimal"), 100.0, "cost_below_bound"),
        (("ok", "optimal"), float("nan"), "cost_above_first"),
        (RuntimeError("x"), None, "error:RuntimeError"),
    ],
)
def test_a_second_solve_that_fails_or_does_not_fit_changes_nothing(
    monkeypatch, answer, value, reason
):
    n = by_hand()
    n.optimize(**HIGHS)
    was = _frames(n)

    def solve(m, **_kw):
        for name in m.variables:
            m.variables[name].solution = m.variables[name].solution * float("nan")
        if value is not None:
            m.objective._value = value
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(type(n.model), "solve", solve)
    r = price(n)
    assert (r.ok, r.reason, r.first_cost) == (False, reason, pytest.approx(330))
    for key, value_now in _frames(n).items():
        if hasattr(value_now, "equals"):
            assert value_now.equals(was[key]), key
        else:
            assert value_now == pytest.approx(was[key]), key
    assert set(RS.whole_variables(n.model)) == {
        "Generator-status",
        "Generator-start_up",
        "Generator-shut_down",
    }


def test_a_plan_without_on_off_units_is_left_alone():
    n = by_hand()
    n.generators["committable"] = False
    n.optimize(**HIGHS)
    prices = n.buses_t.marginal_price.copy()
    r = price(n)
    assert (r.ok, r.reason) == (False, "no_whole_variables")
    pd.testing.assert_frame_equal(n.buses_t.marginal_price, prices)


def test_the_gap_is_the_first_solves_own():
    n = by_hand()
    n.optimize(**HIGHS)
    assert RS.solved_gap(n).absolute == pytest.approx(0, abs=1e-3)
    gap = RS.Gap(cost=1000.0, bound=990.0)
    assert (gap.absolute, gap.relative) == pytest.approx((10, 0.01))
    assert RS.Gap(cost=5.0, bound=6.0).absolute == 0
    assert price(n).gap is not None


# ── the applied record and the price gate ──────────────────────────────────


def _sealed(n, second):
    from harness import solve_validity as V

    plan = second and RS.Plan(
        "ok", "optimal", RS.REAL, "binary", {}, second.gap, second
    )
    n.meta[V.APPLIED_KEY] = V.applied_record(
        "highs", {"mip_rel_gap": 0.01}, {}, "binary", plan
    )
    return V


def test_the_gate_lets_prices_through_only_after_a_second_solve_that_fits(tmp_path):
    n = by_hand()
    n.optimize(**HIGHS)
    V = _sealed(n, None)
    assert (
        V.mip_price_limit(n, None)
        == V.price_limit(V.classify(n, None))
        == V.DUALS_NOT_MARGINAL
    )
    assert "reached_gap" not in n.meta[V.APPLIED_KEY]
    _sealed(
        n,
        RS.FixedStarts(
            False, 330.0, gap=RS.Gap(1000.0, 995.0), reason="cost_above_first"
        ),
    )
    assert (
        V.mip_price_limit(n, None)
        == V.price_limit(V.classify(n, None))
        == V.DUALS_NOT_MARGINAL
    )
    assert V.applied_gap(n, None) == pytest.approx(
        0.005
    )  # the gap reached, not the 1 % allowed
    _sealed(n, price(n))
    n.export_to_netcdf(tmp_path / "n.nc")
    for net in (n, pypsa.Network(tmp_path / "n.nc")):
        assert V.is_mip(net) and V.classify(net, None)["kind"] == "mip"
        assert (
            V.mip_price_limit(net, None) is None
            and V.price_limit(V.classify(net, None)) is None
        )
        assert (
            V.solved_price_limit({}, net) is None
            and V.price_limit_without_config(net) is None
        )


@pytest.mark.parametrize(
    "bad",
    [
        {"prices": "other"},
        {"reached_gap": -0.1},
        {"reached_gap": "0"},
        {"reached_gap": True},
    ],
)
def test_a_damaged_record_withholds_the_prices(bad):
    n = by_hand()
    n.optimize(**HIGHS)
    V = _sealed(n, price(n))
    n.meta[V.APPLIED_KEY].update(bad)
    assert V.applied_record_of(n) is V.MALFORMED
    assert V.mip_price_limit(n, None) == V.DUALS_NOT_MARGINAL
    assert V.applied_gap(n, None) is None


def test_an_endless_gap_is_left_out_of_the_record():
    n = by_hand()
    V = _sealed(n, RS.FixedStarts(False, 0.0, gap=RS.Gap(0.0, -1.0), reason="x"))
    assert "reached_gap" not in n.meta[V.APPLIED_KEY]
    assert V.applied_gap(n, None) == 0.01
