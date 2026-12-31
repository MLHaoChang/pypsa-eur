"""E5-21: which changes keep a stored ageing solve (they cannot alter
operation) and which solve again."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services.results import ageing as A


def _net():
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add("Generator", "g", bus="b", p_nom=2.0, marginal_cost=5.0)
    n.add("StorageUnit", "s", bus="b", p_nom=1.0)
    n.storage_units["inv_energy_overnight"] = 100.0
    n.meta = {
        "solve_snapshot_tag": "a",
        "sizing_record": {"solved_at": "a", "revision": 1, "sizes": {}},
    }
    return n


def _set(table, column, value):
    def change(n):
        getattr(n, table)[column] = value

    return change


def _stamps(n):
    n.meta.update(
        solve_snapshot_tag="b",
        assistant_solve_at="b",
        assistant_solve_input_fingerprint="b",
        assistant_solve_exact_input_fingerprint="b",
        sizing_record={"solved_at": "b", "revision": 2, "sizes": {}},
    )


def _outputs(n):
    n.generators["p_nom_opt"] = 2.0
    n.generators_t.p["g"] = [1.0, 1.0]


@pytest.mark.parametrize(
    "change",
    [
        _set("generators", "capital_cost", 7.0),
        _set("generators", "overnight_cost", 7.0),
        _set("generators", "fom_cost", 7.0),
        _set("storage_units", "inv_power_fom_share", 0.1),
        _stamps,
        _outputs,
    ],
)
def test_a_change_that_cannot_alter_operation_keeps_the_solve(change):
    n = _net()
    before = A._lp_inputs(n)
    change(n)
    assert A._lp_inputs(n) == before


@pytest.mark.parametrize(
    "change",
    [
        _set("generators", "marginal_cost", 7.0),
        _set("generators", "p_nom", 3.0),
        _set("generators", "p_max_pu", 0.5),
        _set("loads", "p_set", 2.0),
        _set(
            "storage_units", "inv_energy_overnight", 120.0
        ),  # battery wear is charged on it
        _set("storage_units", "discount_rate", 0.2),
        lambda n: n.meta.update(battery_wear={"price": 1}),
    ],
)
def test_a_change_that_can_alter_operation_solves_again(change):
    n = _net()
    before = A._lp_inputs(n)
    change(n)
    assert A._lp_inputs(n) != before


def _cfg(price, dispatch, wacc=0.07):
    contract = {"id": "p", "type": "ppa", "price": price, "changes_dispatch": dispatch}
    return SimpleNamespace(commercial={"contracts": [contract]}, finance={"wacc": wacc})


def test_only_a_ppa_that_changes_dispatch_is_keyed_on_its_price():
    assert A._lp_config(_cfg(50, False)) == A._lp_config(_cfg(60, False, wacc=0.1))
    assert A._lp_config(_cfg(50, True)) != A._lp_config(_cfg(60, True))


def test_other_island_settings_and_another_contracts_price_solve_again():
    n, cfg = _net(), _cfg(50, False)
    assert A._key(n, cfg, [], {"bridge_s": 1}) != A._key(n, cfg, [], {"bridge_s": 2})
    dear = _cfg(60, False)
    for c in (cfg, dear):
        c.commercial["contracts"][0]["type"] = "toll"
    assert A._lp_config(cfg) != A._lp_config(dear)


def test_the_goal_and_the_order_of_columns_keep_the_solve():
    from services.solver_service import SolverConfig

    assert A._lp_config(SolverConfig(target_lole_h=3.0)) == A._lp_config(SolverConfig())
    n, other = _net(), _net()
    other.generators = other.generators[other.generators.columns[::-1]]
    assert A._lp_inputs(n) == A._lp_inputs(other)


def test_the_replacement_rule_that_prices_battery_wear_solves_again():
    cells, other = _cfg(50, False), _cfg(50, False)
    cells.finance["replacement_rule"] = "part_lifetimes"
    assert A._lp_config(cells) != A._lp_config(other)


def _wearing(**settings):
    from services.solver_service import SolverConfig
    from tests.test_battery_wear import net

    n = net(fixed=1.0)
    n.storage_units["discount_rate"] = float("nan")  # empty: the solve fills it in
    finance = {"replacement_rule": "part_lifetimes"}
    return n, SolverConfig(
        **{"annuity_rate_basis": "real", **settings}, finance=finance
    )


@pytest.mark.parametrize(
    "settings", [{"discount_rate": 0.12}, {"inflation_rate": 0.03}]
)
def test_a_rate_that_prices_battery_wear_solves_again(settings):
    from services.solver.battery_wear import batteries

    n, base = _wearing()
    _, moved = _wearing(**settings)
    assert batteries(n, base) != batteries(n, moved)
    assert A._key(n, base, [], None) != A._key(n, moved, [], None)


def test_an_input_the_solve_fills_in_decides_what_is_reused(tmp_path):
    """The key is taken while the battery's rate is empty; the solve fills it from
    the settings. Other settings fill in another rate, so nothing is reused."""
    A.clear_cache()
    n, base = _wearing()
    _, moved = _wearing(discount_rate=0.12)
    points = [{"cheap": 0.1}]

    def solves(network, cfg):
        return A.solve_aged(network, cfg, points, tmp_path).solves

    assert [solves(n, base), solves(n, base)] == [1, 0]
    assert [solves(n, moved), solves(n, moved)] == [1, 0]
    typed = n.copy()
    typed.storage_units["discount_rate"] = 0.12  # the same rate, typed
    assert solves(typed, base) == 1
    assert pd.isna(n.storage_units.discount_rate["bat"])  # the fill was taken back
    A.clear_cache()


def test_a_reused_solve_carries_the_costs_of_today_and_stays_the_longest(
    tmp_path, monkeypatch
):
    A.clear_cache()
    monkeypatch.setattr(A, "_CACHE_MAX", 2)
    n, cfg = _wearing()

    def solve(loss):
        return A.solve_aged(n, cfg, [{"cheap": loss}], tmp_path)

    n.generators["capital_cost"] = 1.0
    assert [solve(0.1).solves, solve(0.2).solves] == [1, 1]
    n.generators["capital_cost"], n.storage_units["inv_power_fom_share"] = 7.0, 0.3
    got = solve(0.1)
    assert got.solves == 0
    assert set(got.network.generators.capital_cost) == {7.0}
    assert set(got.network.storage_units.inv_power_fom_share) == {0.3}
    # A third solve pushes out the one that was not read since.
    assert [solve(0.3).solves, solve(0.1).solves, solve(0.2).solves] == [1, 0, 1]
    A.clear_cache()


def test_a_limit_per_stage_builds_nothing_in_the_aged_solve(tmp_path):
    """Every size is fixed there; a stage's limit opened a second build on top."""
    from services.results.baseline import solve_isolated
    from services.solver_service import SolverConfig
    from services.vintage_service import get_all_bounds, set_bounds_for_asset

    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], range(4)]))
    n.investment_periods = [2030, 2040]
    n.add("Carrier", "AC")
    n.add("Bus", ["a", "b"], carrier="AC")
    n.add("Load", "l", bus="b", p_set=[5.0] * 4 + [5.0] * 4)
    held = dict(build_year=2030, lifetime=40.0, carrier="AC")
    n.add("Generator", "sun", bus="a", p_nom=20.0, marginal_cost=1.0, **held)
    n.add("Generator", "dear", bus="b", p_nom=20.0, marginal_cost=100.0, **held)
    n.add(
        "Link",
        "k",
        bus0="a",
        bus1="b",
        p_nom_extendable=True,
        p_nom_max=30.0,
        capital_cost=1.0,
        **held,
    )
    limits = {"2030": {"p_nom_max": 5.0}, "2040": {"p_nom_max": 9.0}}
    set_bounds_for_asset(n, "Link", "k", limits)
    cfg = SolverConfig(multi_investment_periods=True)
    assert solve_isolated(n, cfg, tmp_path)[1:] == ("ok", "optimal")
    assert n.links.p_nom_opt["k"] == pytest.approx(5.0)
    built = n.meta["vintage_results"]

    # A larger load would now pay for the second build that the limit of 2040 allows.
    n.loads_t.p_set["l"] = [5.0] * 4 + [9.0] * 4
    got = A.solve_aged(n, cfg, [{"sun": 0.1}, {"sun": 0.1}], tmp_path).network
    assert got.links_t.p0["k"].max() == pytest.approx(5.0)
    assert got.meta["vintage_results"] == built
    assert get_all_bounds(n)["Link"]["k"] == limits


def test_a_reused_solve_bills_the_same_demand_charge_as_a_new_one(tmp_path):
    """One day of each month, weighted to a year: a charge per kW and month, which only the solve's peaks give."""
    from services.commercial import billing
    from services.results.cost_breakdown import compute_cost_breakdown
    from tests.test_demand_charge_full_year import _flat, _item
    from tests.test_lp_bindings_peak_demand import _commercial, _solve, _tariff

    days = pd.date_range("2030-01-01", periods=12, freq="MS")
    hours = pd.DatetimeIndex(
        [d + pd.Timedelta(hours=h) for d in days for h in range(24)]
    )
    n = _flat(index=hours)
    n.add("Generator", "sun", bus="site", p_nom=6.0, p_nom_extendable=False)
    n.generators_t.p_max_pu["sun"] = [float(8 <= h.hour <= 16) for h in hours]
    n.loads_t.p_set["load"] = [
        6.0 + 4.0 * (h.hour == 12) + 0.1 * h.month for h in hours
    ]
    _, cfg = _solve(n, _commercial(_tariff(_item())))
    points = [{"sun": 0.5}]

    def bills(network):
        got = A.solve_aged(network, cfg, points, tmp_path)
        rows = compute_cost_breakdown(got.network, cfg)["commercial"]
        site = billing.bill_site(got.network, cfg.commercial)
        return got.solves, rows["demand_charge"], str(site)

    A.clear_cache()
    first = bills(n)
    n.generators["capital_cost"] = 7.0  # an own cost, which moves no peak
    reused = bills(n)
    A.clear_cache()
    again = bills(n)
    A.clear_cache()
    assert [first[0], reused[0], again[0]] == [1, 0, 1]
    assert first[1:] == reused[1:] == again[1:]
    # At noon the aged sun covers 3 MW instead of 6, so the peak of a month is 7 MW and a tenth per month.
    assert first[1] == pytest.approx(
        12_000.0 * sum(7.0 + 0.1 * m for m in range(1, 13))
    )
