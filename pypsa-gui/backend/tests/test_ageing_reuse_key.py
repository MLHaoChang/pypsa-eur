"""E5-21: which changes keep a stored ageing solve (they cannot alter
operation) and which solve again."""

from __future__ import annotations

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


def _config():
    from services.solver_service import SolverConfig

    return SolverConfig()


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
def test_a_change_that_cannot_alter_operation_keeps_the_solve(change, tmp_path):
    n = _net()
    before = A._key(n, _config(), [], tmp_path)
    change(n)
    assert A._key(n, _config(), [], tmp_path) == before is not None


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
        lambda n: n.snapshot_weightings.__setitem__("objective", 2.0),
        lambda n: n.snapshot_weightings.__setitem__("stores", 2.0),
        lambda n: n.loads_t.p_set.__setitem__("l", [1.0, 2.0]),
        lambda n: n.generators_t.p_max_pu.__setitem__("g", [1.0, 0.5]),
    ],
)
def test_a_change_that_can_alter_operation_solves_again(change, tmp_path):
    n = _net()
    before = A._key(n, _config(), [], tmp_path)
    change(n)
    assert A._key(n, _config(), [], tmp_path) != before


def test_other_weights_of_the_investment_periods_solve_again(tmp_path):
    n = _net()
    n.set_investment_periods([2030, 2040])
    before = A._key(n, _config(), [], tmp_path)
    n.investment_period_weightings["objective"] = [1.0, 0.5]
    assert A._key(n, _config(), [], tmp_path) != before


def _cfg(price, dispatch, kind="ppa", **finance):
    from services.solver_service import SolverConfig

    contract = {"id": "p", "type": kind, "price": price, "changes_dispatch": dispatch}
    return SolverConfig(commercial={"contracts": [contract]}, finance=finance or None)


def _keyed(cfg, home, n=None, points=()):
    return A._key(n or _net(), cfg, points, home)


def test_only_a_ppa_that_changes_dispatch_is_keyed_on_its_price(tmp_path):
    cheap = _cfg(50, False, wacc=0.07)
    assert _keyed(cheap, tmp_path) == _keyed(_cfg(60, False, wacc=0.1), tmp_path)
    assert _keyed(_cfg(50, True), tmp_path) != _keyed(_cfg(60, True), tmp_path)
    # The case still reads the price from the settings themselves.
    assert cheap.commercial["contracts"][0]["price"] == 50


def test_another_contracts_price_and_another_loss_solve_again(tmp_path):
    toll = _cfg(50, False, "toll")
    assert _keyed(toll, tmp_path) != _keyed(_cfg(60, False, "toll"), tmp_path)
    assert _keyed(toll, tmp_path) != _keyed(toll, tmp_path, points=[{"g": 0.1}])


def test_the_goal_keeps_the_solve(tmp_path):
    from services.solver_service import SolverConfig

    goal = SolverConfig(target_lole_h=3.0)
    assert _keyed(goal, tmp_path) == _keyed(_config(), tmp_path)


def test_the_replacement_rule_that_prices_battery_wear_solves_again(tmp_path):
    cells = _cfg(50, False, replacement_rule="part_lifetimes")
    assert _keyed(cells, tmp_path) != _keyed(_cfg(50, False), tmp_path)


def test_another_project_with_the_same_plan_solves_for_itself(tmp_path):
    A.clear_cache()
    n, cfg = _wearing()
    homes = [tmp_path / x for x in ("a", "b")]
    for home in homes:
        home.mkdir()
    points = [{"cheap": 0.1}]
    assert [A.solve_aged(n, cfg, points, h).solves for h in (*homes, *homes)] == [
        1,
        1,
        0,
        0,
    ]
    # Without a folder nothing is kept.
    assert [A.solve_aged(n, cfg, points, None).solves for _ in range(2)] == [1, 1]
    A.clear_cache()


def test_a_cost_column_that_is_gone_today_is_gone_from_the_stored_solve(tmp_path):
    A.clear_cache()
    n, cfg = _wearing()
    n.storage_units["inv_power_fom_share"] = 0.42
    A.solve_aged(n, cfg, [{"cheap": 0.1}], tmp_path)
    del n.storage_units["inv_power_fom_share"]
    got = A.solve_aged(n, cfg, [{"cheap": 0.1}], tmp_path)
    assert got.solves == 0
    assert "inv_power_fom_share" not in got.network.storage_units.columns
    A.clear_cache()


def test_a_reused_solve_has_the_size_flags_of_today(tmp_path):
    """The aged solve holds every size, so whether the plan chose it doesn't matter there; the case reads it."""
    A.clear_cache()
    n, cfg = _wearing()
    n.generators["p_nom_opt"] = n.generators["p_nom"]
    for sized, solves in ((True, 1), (False, 0)):
        n.generators["p_nom_extendable"] = sized
        got = A.solve_aged(n, cfg, [{"cheap": 0.1}], tmp_path)
        assert got.solves == solves
        assert set(got.network.generators["p_nom_extendable"]) == {sized}
    A.clear_cache()


def test_a_larger_frequency_cut_solves_again(tmp_path, monkeypatch):
    """The case of GK A2: 10 MW of load, a battery, a genset that runs, and supply that is dear in the second hour. A cut
    there asks for more room to give; it stands in the project's file alone."""
    import json

    from services.solver import island
    from services.solver_service import SolverConfig
    from tests.test_island_rows import _genset, _hub, _seamless, _units

    A.clear_cache()
    n = _hub(load=10.0, hours=2, gensets=[("g1", 5.0)])
    n.storage_units.loc["bess", ["p_nom_extendable", "p_nom", "p_nom_opt"]] = [
        False,
        12.0,
        12.0,
    ]
    n.storage_units.loc[
        "bess", ["cyclic_state_of_charge", "state_of_charge_initial"]
    ] = [False, 24.0]
    n.generators_t.marginal_cost["supply"] = [10.0, 500.0]
    settings = _seamless(_units(gensets={"g1": _genset()}))
    monkeypatch.setattr(
        island,
        "load_project_island",
        lambda: {**settings, "cuts": island.load_applied_cuts(tmp_path, n.snapshots)},
    )
    cfg = SolverConfig(island_constraints=True)

    def bought(required):
        cut = {
            "period": int(n.snapshots[0].year),
            "hour": 1,
            "scenario": "seamless",
            "kind": "headroom_up",
            "required": required,
        }
        (tmp_path / "island_cuts.json").write_text(
            json.dumps({"cuts": [cut], "trials": []})
        )
        got = A.solve_aged(n, cfg, [{"g1": 0.0}], tmp_path)
        return got.solves, float(got.network.storage_units_t.p["bess"].iloc[1])

    (first, much), (again, same), (second, less) = (bought(x) for x in (1.0, 1.0, 14.0))
    assert (first, again, second) == (1, 0, 1)
    assert less < same - 1.0 and much == same
    A.clear_cache()


def test_a_plan_without_the_island_rows_does_not_take_a_solve_with_them(
    tmp_path, monkeypatch
):
    """The same sizes, bought by one plan and given to the other: only the plan that could buy them holds the rows."""
    from services.solver import island
    from services.solver_service import SolverConfig
    from tests.test_island_rows import _genset, _hub, _seamless, _units

    A.clear_cache()
    settings = _seamless(_units(gensets={"g1": _genset()}))
    monkeypatch.setattr(island, "load_project_island", lambda: settings)
    cfg = SolverConfig(island_constraints=True)

    def solved(bought):
        n = _hub(load=10.0, hours=2, gensets=[("g1", 5.0)])
        n.storage_units.loc["bess", ["p_nom_extendable", "p_nom", "p_nom_opt"]] = [
            bought,
            12.0,
            12.0,
        ]
        got = A.solve_aged(n, cfg, [{"g1": 0.0}], tmp_path)
        return got.solves, hasattr(got.network, island.HELD_ATTR)

    assert [solved(b) for b in (True, False, True, False)] == [
        (1, True),
        (1, False),
        (0, True),
        (0, False),
    ]
    A.clear_cache()


def test_a_reserve_that_cannot_be_held_is_refused_after_a_plan_that_ignores_it(
    tmp_path, monkeypatch
):
    """The case of the second pass: 40 MW asked of a battery of 12 MW. With a fixed battery nothing asks for it."""
    import json

    from services.solver import island
    from services.solver_service import SolverConfig
    from tests.test_island_rows import _genset, _hub, _seamless, _units

    A.clear_cache()
    n = _hub(load=10.0, hours=2, gensets=[("g1", 5.0)])
    n.storage_units.loc["bess", ["p_nom_extendable", "p_nom", "p_nom_opt"]] = [
        False,
        12.0,
        12.0,
    ]
    cut = {
        "period": int(n.snapshots[0].year),
        "hour": 1,
        "scenario": "seamless",
        "kind": "headroom_up",
        "required": 40.0,
    }
    (tmp_path / "island_cuts.json").write_text(
        json.dumps({"cuts": [cut], "trials": []})
    )
    settings = _seamless(_units(gensets={"g1": _genset()}))
    monkeypatch.setattr(
        island,
        "load_project_island",
        lambda: {**settings, "cuts": island.load_applied_cuts(tmp_path, n.snapshots)},
    )
    cfg = SolverConfig(island_constraints=True)
    assert A.solve_aged(n, cfg, [{"g1": 0.0}], tmp_path).solves == 1
    n.storage_units.loc["bess", "p_nom_extendable"] = True
    with pytest.raises(A.AgeingRefused, match="aged_solve_failed:infeasible"):
        A.solve_aged(n, cfg, [{"g1": 0.0}], tmp_path)
    A.clear_cache()


def test_a_reused_solve_brings_the_load_it_left_unserved(tmp_path):
    from services.solver_service import SolverConfig

    A.clear_cache()
    n = _net()
    n.generators.loc["g", ["p_nom", "p_nom_opt"]] = 2.0
    n.storage_units.loc["s", ["p_nom", "p_nom_opt", "max_hours"]] = [0.1, 0.1, 1.0]
    n.loads.loc["l", "p_set"] = 3.0
    del n.storage_units["inv_energy_overnight"]
    cfg = SolverConfig(voll=1000.0)
    first, again = (A.solve_aged(n, cfg, [{"g": 0.1}], tmp_path) for _ in range(2))
    assert (first.solves, again.solves) == (1, 0)
    left = [x.lost_load["lost_load_t"] for x in (first, again)]
    assert left[0].to_numpy().sum() > 2.0
    pd.testing.assert_frame_equal(*left)
    A.clear_cache()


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
def test_a_rate_that_prices_battery_wear_solves_again(settings, tmp_path):
    from services.solver.battery_wear import batteries

    n, base = _wearing()
    _, moved = _wearing(**settings)
    assert batteries(n, base) != batteries(n, moved)
    assert _keyed(base, tmp_path, n) != _keyed(moved, tmp_path, n)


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
    monkeypatch.setattr(A, "_STORE", A.solved_networks.Store(most=2))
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
