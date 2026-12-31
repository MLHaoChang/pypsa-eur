"""
Battery wear in the sizing (REAL-RATE issue 05).

WHAT THIS PINS. The LP charges a battery's cells for the larger of two yearly costs: over their stated life
(already in `capital_cost`) and over the life the finance step's curve gives at this use. The expected numbers are
worked out here from the curve's definition: at full depth a cycle uses 1 / (6000 · 0.8^1.5) of the cells and a
year at rest 0.005 / 0.2, so 1/life = 0.025 + cycles / 4293.25.
"""

from __future__ import annotations

import dataclasses
import queue

import pandas as pd
import pypsa
import pytest

from services.solver import battery_wear as W
from services.solver_service import SolverConfig, build_lp_chain
from services.solver.periodized_costs import fill_periodized_cost_defaults

RATE = 0.05
CELLS = 200_000.0  # EUR/MWh
STATED = 25.0


def crf(rate, years):
    return rate / (1 - (1 + rate) ** -years)


def cfg(rule="part_lifetimes", **kw):
    return SolverConfig(discount_rate=RATE, finance={"replacement_rule": rule}, **kw)


def net(days=1, price_gap=300.0, fixed=None, hours=None, cells=CELLS):
    """Cheap power for 4 h a day, dear power for 4 h, no other source: one full cycle a day pays."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24 * days, freq="h"))
    n.snapshot_weightings.loc[:, :] = hours or 8760.0 / (24 * days)
    n.snapshot_weightings["stores"] = 1.0
    n.add("Bus", "b")
    n.add(
        "Load",
        "l",
        bus="b",
        p_set=[1.0 if 4 <= h % 24 < 8 else 0.0 for h in range(24 * days)],
    )
    n.add(
        "Generator",
        "cheap",
        bus="b",
        p_nom=10.0,
        marginal_cost=10.0,
        p_max_pu=[1.0 if h % 24 < 4 else 0.0 for h in range(24 * days)],
    )
    n.add("Generator", "dear", bus="b", p_nom=10.0, marginal_cost=10.0 + price_gap)
    n.add(
        "StorageUnit",
        "bat",
        bus="b",
        max_hours=4.0,
        cyclic_state_of_charge=True,
        p_nom_extendable=fixed is None,
        p_nom=fixed or 0.0,
        p_nom_max=5.0,
        capital_cost=1.0,
    )  # re-derived from the parts by every solve
    for col, v in {
        "inv_power_overnight": 100_000.0,
        "inv_power_lifetime": 10.0,
        "inv_energy_overnight": cells,
        "inv_energy_lifetime": STATED,
    }.items():
        n.storage_units[col] = v
    return n


def two_periods():
    n = net()
    n.set_investment_periods([2030, 2035])
    n.investment_period_weightings["objective"] = [5.0, 3.0]
    n.investment_period_weightings["years"] = [5.0, 5.0]
    n.storage_units[["build_year", "lifetime"]] = [2030, 25.0]
    return n


def run(n, c):
    """The app's own solve, with its restores."""
    import threading

    from services.solver_service import run_simulation

    log = queue.SimpleQueue()
    got = run_simulation(c, n, threading.RLock(), threading.Event(), log)
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    assert got[0] == "ok", (
        got,
        [x for x in lines if "error" in x.lower() or "ERROR" in x],
    )
    return n


def solve(n, c):
    revert = fill_periodized_cost_defaults(n, c)
    try:
        status, cond = n.optimize(
            solver_name="highs",
            extra_functionality=build_lp_chain(n, c, queue.SimpleQueue()),
        )
    finally:
        revert()
    assert (status, cond) == ("ok", "optimal")
    return n


def by_hand(mwh, use, cells=CELLS):
    life = 1 / (0.025 + (use / mwh) / (6000 * 0.8**1.5))
    return mwh * cells * (crf(RATE, min(life, STATED)) - crf(RATE, STATED)), life


def test_the_cells_are_charged_over_the_life_their_use_leaves():
    n = solve(net(), cfg())
    (w,) = W.charged(n)
    assert w["mwh"] == pytest.approx(4.0)
    assert w["mwh_per_year"] == pytest.approx(4 * 365)
    want, life = by_hand(4.0, 4 * 365)
    assert life == pytest.approx(9.09, abs=0.01)
    assert w["life_years"] == pytest.approx(life)
    assert w["eur_per_year"] == pytest.approx(want, rel=0.003)
    assert w["eur_per_year"] <= want  # tangents lie below a convex cost


def test_the_objective_is_the_plain_costs_plus_the_wear():
    n = solve(net(), cfg())
    (w,) = W.charged(n)
    p = n.storage_units.at["bat", "p_nom_opt"]
    invest = p * (100_000 * crf(RATE, 10) + 4 * CELLS * crf(RATE, STATED))
    energy = 365 * 4 * 10.0
    assert n.objective == pytest.approx(invest + energy + w["objective_eur"], rel=1e-6)


def test_a_battery_that_only_pays_over_the_stated_life_is_not_built():
    """400 EUR/kW-year less energy: between the cost over 25 years and the cost over 9."""
    cost_25 = 100_000 * crf(RATE, 10) + 4 * CELLS * crf(RATE, STATED)
    cost_9 = 100_000 * crf(RATE, 10) + 4 * CELLS * crf(RATE, 9.09)
    gap = (cost_25 + cost_9) / 2 / (365 * 4)
    plain = solve(net(price_gap=gap), cfg("fixed"))
    assert plain.storage_units.at["bat", "p_nom_opt"] == pytest.approx(1.0)
    worn = solve(net(price_gap=gap), cfg())
    assert worn.storage_units.at["bat", "p_nom_opt"] < 1.0


@pytest.mark.parametrize("cycles", [0.0, 50.0, 160.0, 365.0, 900.0])
def test_the_rows_give_the_larger_of_the_two_costs(cycles):
    lines = W.wear_lines(CELLS, RATE, STATED)
    got = max(0.0, *(a * 1.0 + b * cycles for a, b in lines))
    want = max(0.0, by_hand(1.0, cycles)[0]) if cycles else 0.0
    total = CELLS * crf(RATE, STATED)
    assert got + total == pytest.approx(want + total, rel=0.004)
    assert got <= want + 1e-6


def test_no_wear_row_where_the_finance_step_replaces_nothing_by_wear():
    for c in (cfg("fixed"), dataclasses.replace(cfg(), finance=None)):
        n = net()
        assert W.wrap_lp(n, None, c) is None
        solve(n, c)
        assert W.META_KEY not in n.meta and W.charged(n) == []


def test_cells_without_a_price_change_nothing():
    n = net()
    n.storage_units["inv_energy_overnight"] = float("nan")
    assert W.wrap_lp(n, None, cfg()) is None


def test_a_fixed_battery_is_charged_for_its_use():
    n = solve(net(fixed=1.0), cfg())
    (w,) = W.charged(n)
    assert w["eur_per_year"] == pytest.approx(by_hand(4.0, 4 * 365)[0], rel=0.003)
    idle = solve(net(fixed=1.0, price_gap=20.0), cfg())
    assert W.charged(idle)[0]["mwh_per_year"] < 4 * 365


def test_one_week_and_the_same_week_repeated_to_a_year_give_the_same_battery():
    a = solve(net(days=7), cfg())
    b = solve(net(days=7, hours=1.0), cfg())  # 168 h: a horizon of 168/8760 of a year
    wa, wb = W.charged(a)[0], W.charged(b)[0]
    assert wb["mwh"] == pytest.approx(wa["mwh"])
    assert wb["eur_per_year"] == pytest.approx(wa["eur_per_year"])
    assert wb["objective_eur"] == pytest.approx(wa["objective_eur"] * 168 / 8760)


def test_a_new_solve_without_wear_forgets_the_last_one():
    n = solve(net(), cfg())
    assert W.charged(n)
    solve(n, cfg("fixed"))
    assert W.charged(n) == []


def test_each_period_is_charged_with_its_own_weight():
    n, c = two_periods(), cfg(multi_investment_periods=True)
    revert = fill_periodized_cost_defaults(n, c)
    try:
        n.optimize(
            multi_investment_periods=True,
            solver_name="highs",
            extra_functionality=build_lp_chain(n, c, queue.SimpleQueue()),
        )
    finally:
        revert()
    a, b = W.charged(n)
    assert (a["period"], b["period"]) == (2030, 2035)
    assert (
        a["eur_per_year"] == pytest.approx(b["eur_per_year"]) and a["eur_per_year"] > 0
    )
    assert a["objective_eur"] / b["objective_eur"] == pytest.approx(5 / 3)
    used = (
        n.model.variables[W.VARIABLE].solution.to_series()
        if n.model is not None
        else None
    )
    if used is not None:
        assert used.iloc[0] == pytest.approx(a["eur_per_year"], rel=1e-6)


def test_the_objective_breakdown_names_the_wear_and_leaves_no_gap():
    from services.cost_totals import horizon_system_cost
    from services.results.objective_decomposition import compute_objective_decomposition

    c = cfg()
    n = solve(net(), c)
    (w,) = W.charged(n)
    paid = horizon_system_cost(n, c)
    assert paid == pytest.approx(
        n.objective - w["objective_eur"], rel=1e-6
    )  # no wear in the money paid
    got = compute_objective_decomposition(
        n, {"total": paid, "opex": 365 * 4 * 10.0, "by_period": []}, c
    )
    assert got["battery_wear_eur"] == pytest.approx(w["objective_eur"])
    assert got["residual_gap_eur"] == pytest.approx(0.0, abs=1.0)
    plain = solve(net(), cfg("fixed"))
    assert "battery_wear_eur" not in compute_objective_decomposition(
        plain, {"total": plain.objective, "opex": 0.0, "by_period": []}, cfg("fixed")
    )


def test_a_year_by_year_run_keeps_every_period():
    n = run(two_periods(), cfg(multi_investment_periods=True, solve_strategy="myopic"))
    got = W.charged(n)
    assert [w["period"] for w in got] == [2030, 2035]
    assert all(w["eur_per_year"] > 0 for w in got)


def test_a_battery_bought_in_stages_is_charged_per_stage():
    from services.vintage_service import set_bounds_for_asset

    n = two_periods()
    set_bounds_for_asset(
        n,
        "StorageUnit",
        "bat",
        {
            "2030": {"p_nom_min": 0.4, "p_nom_max": 0.4},
            "2035": {"p_nom_min": 0.6, "p_nom_max": 0.6},
        },
    )
    n = run(n, cfg(multi_investment_periods=True))
    assert not any(
        "@" in name for name in n.storage_units.index
    )  # the stages are gone again
    got = [(w["asset"], w["stage"], w["period"]) for w in W.charged(n)]
    assert ("bat", "bat@2030", 2030) in got and ("bat", "bat@2035", 2035) in got
    assert ("bat", "bat@2035", 2030) not in got  # not bought yet


def test_shallow_cycles_say_that_the_battery_may_be_too_small():
    deep = run(net(days=7), cfg())
    assert W.charged(deep)[0]["may_be_too_small"] is False
    n = net(days=7, fixed=1.0)
    n.loads_t.p_set["l"] = n.loads_t.p_set["l"] * 0.3  # 30 % of the cells a day
    n.snapshot_weightings["objective"] = 3 * 365.0 / 7  # three such cycles a day
    assert W.charged(run(n, cfg()))[0]["may_be_too_small"] is True


def test_the_charge_is_served_per_battery():
    from services.results.objective_decomposition import compute_objective_decomposition

    n = run(net(), cfg())
    got = compute_objective_decomposition(n, None, cfg())
    assert got["battery_wear"] == W.charged(n) != []
    assert "battery_wear" not in compute_objective_decomposition(
        run(net(), cfg("fixed")), None, cfg()
    )


def test_the_record_survives_a_save(tmp_path):
    n = run(net(), cfg())
    n.export_to_netcdf(tmp_path / "n.nc")
    assert W.charged(pypsa.Network(tmp_path / "n.nc")) == W.charged(n)


@pytest.mark.parametrize(
    "carrier, wears", [("battery", 1), ("Li-ion", 1), ("", 1), ("H2", 0), ("PHS", 0)]
)
def test_only_cells_wear(carrier, wears):
    n = net()
    n.add("Carrier", carrier or "x")
    n.storage_units["carrier"] = carrier
    assert len(W.batteries(n, cfg())) == wears


def test_a_running_cost_of_the_batterys_own_is_named():
    n = net()
    n.storage_units["marginal_cost"] = 2.0
    assert W.charged(run(n, cfg()))[0]["own_cost"] == 2.0


def test_a_solve_after_an_older_result_keeps_the_size_before():
    n = run(net(), cfg("fixed"))  # as before this charge existed
    old = float(n.storage_units.at["bat", "p_nom_opt"])
    first = W.charged(run(n, cfg()))[0]
    assert first["before_mw"] == pytest.approx(old)
    assert (
        W.charged(run(n, cfg()))[0]["before_mw"] is None
    )  # both solves count the wear now


def test_a_new_project_has_no_size_before():
    assert W.charged(run(net(), cfg()))[0]["before_mw"] is None


def test_a_battery_without_a_price_for_its_cells_is_named():
    from services.results.objective_decomposition import compute_objective_decomposition

    n = net()
    n.storage_units["carrier"] = "battery"
    n.storage_units["inv_energy_overnight"] = float("nan")
    assert W.not_charged(n, cfg()) == ["bat"]
    assert W.not_charged(n, cfg("fixed")) == []
    assert compute_objective_decomposition(n, None, cfg())[
        "battery_wear_not_charged"
    ] == ["bat"]


def test_the_cost_split_names_the_wear():
    from services.solver.firm_power import cost_split

    n = run(net(), cfg())
    split = cost_split(n, cfg())
    wear = split["residual"]["battery_wear"]
    assert wear == pytest.approx(W.charged(n)[0]["objective_eur"]) and wear > 0
    assert split["residual"]["unexplained"] == pytest.approx(
        0.0, abs=1e-3 * split["objective"]
    )


def _live(net, attr, key, source):
    return getattr(net, attr)[key]


def _economics(n):
    from services.results.asset_economics import compute_asset_economics

    (row,) = compute_asset_economics(n, cfg(), result_df=_live)["storage_units"]
    return row


def test_the_cost_per_mwh_names_the_wear_and_the_battery_breaks_even():
    """At an optimum size the prices repay every cost of the objective, the wear among them: net profit 0."""
    n = run(net(), cfg())
    row, (w,) = _economics(n), W.charged(n)
    assert (
        row["wear_cost_eur"] == pytest.approx(w["eur_per_year"])
        and w["eur_per_year"] > 0
    )
    assert row["net_profit_eur"] == pytest.approx(0.0, abs=1e-3 * row["fixed_cost_eur"])
    paid = row["fixed_cost_eur"] + row["vom_cost_eur"] + row["charge_cost_eur"]
    assert row["lcos_eur_per_mwh"] * row["discharge_mwh"] == pytest.approx(
        paid + row["wear_cost_eur"]
    )
    assert _economics(run(net(), cfg("fixed")))["wear_cost_eur"] == 0.0


def test_the_asset_panel_and_the_carrier_table_give_the_same_cost_per_mwh():
    from services.asset_results import compute as C
    from services.compare.economics import _compute_economics_summary

    n = net()
    n.storage_units["carrier"] = "battery"
    n = run(n, cfg())
    row = _economics(n)
    ctx = C.build_ctx(
        n, "StorageUnit", "bat", source="lopf", sns=n.snapshots, solver_config=cfg()
    )
    assert C.su_wear(ctx) == pytest.approx(row["wear_cost_eur"])
    assert C.su_lcos(ctx) == pytest.approx(row["lcos_eur_per_mwh"])
    table = _compute_economics_summary(
        n, [], False, True, cfg=cfg(), result_df=_live
    ).by_carrier["battery"]
    assert table.lcoe_eur_per_mwh.total == pytest.approx(row["lcos_eur_per_mwh"])
    assert table.wear_cost_meur.total * 1e6 == pytest.approx(row["wear_cost_eur"])
    assert C.su_net_profit(ctx) == pytest.approx(row["net_profit_eur"], abs=1.0)
    half = C.build_ctx(
        n,
        "StorageUnit",
        "bat",
        source="lopf",
        sns=n.snapshots[:12],
        solver_config=cfg(),
    )
    assert C.su_wear(half) == pytest.approx(row["wear_cost_eur"] / 2)


def test_each_period_shows_the_wear_of_its_years():
    n = run(two_periods(), cfg(multi_investment_periods=True))
    row = _economics(n)
    years = n.investment_period_weightings["years"]
    got = {p["period"]: p["wear_cost_eur"] for p in row["by_period"]}
    for w in W.charged(n):
        assert got[w["period"]] == pytest.approx(w["eur_per_year"] * years[w["period"]])
    assert row["wear_cost_eur"] == pytest.approx(sum(got.values()))


def test_an_old_running_cost_is_named_before_the_solve_cleared_and_undone(client):
    """WEAR-OLD-1: a hybrid plant saved with the old 2 EUR/MWh. Named, cleared by the button's own call, undoable."""
    import time

    from services.undo_service import COALESCE_WINDOW_S

    got = client.post("/api/projects/from_template/eh_ipp_hybrid", params={"name": "t"})
    assert got.status_code in (200, 201), got.text

    def named():
        issues = client.post("/api/simulation/preflight").json()["issues"]
        return [i for i in issues if i["code"] == "battery_wear_counted_twice"]

    def put(cost):
        r = client.patch(
            "/api/network/_bulk",
            json={
                "component_class": "StorageUnit",
                "names": ["bess"],
                "updates": {"marginal_cost": cost},
            },
        )
        assert r.status_code == 200, r.text

    assert named() == []  # the example itself has none any more
    put(2.0)
    (issue,) = named()
    assert (issue["name"], issue["severity"]) == ("bess", "warning")
    assert "2 EUR/MWh" in issue["message"]
    # Edits closer than the app's coalescing window share one undo step; a press of the button comes later.
    time.sleep(COALESCE_WINDOW_S + 0.1)
    put(0.0)
    assert named() == []
    assert client.post("/api/network/undo").json()["undone"]
    assert len(named()) == 1


def _paid_by_the_lp(n) -> float:
    """The objective's own terms without the wear, by hand: energy bought and the battery's yearly cost, per period."""
    from services.solver.periodized_costs import fill_periodized_cost_defaults as fill

    weight = (
        n.investment_period_weightings["objective"]
        if isinstance(n.snapshots, pd.MultiIndex)
        else pd.Series({None: 1.0})
    )
    hours = n.snapshot_weightings["objective"]
    energy = (n.generators_t.p * n.generators["marginal_cost"]).sum(axis=1) * hours
    revert = fill(n, cfg())
    try:
        yearly = float(
            n.storage_units.at["bat", "capital_cost"]
            * n.storage_units.at["bat", "p_nom_opt"]
        )
    finally:
        revert()
    total = 0.0
    for p, w in weight.items():
        mine = energy if p is None else energy[energy.index.get_level_values(0) == p]
        total += w * (float(mine.sum()) + yearly)
    return total


def test_the_lp_itself_weighs_each_periods_wear():
    """The objective, not the record: it is the plain costs plus W at each period's own weight (5 and 3)."""
    n = run(two_periods(), cfg(multi_investment_periods=True))
    wear = sum(w["objective_eur"] for w in W.charged(n))
    assert wear > 0
    assert n.objective == pytest.approx(_paid_by_the_lp(n) + wear, rel=1e-6)


def test_the_cells_give_more_than_the_battery_delivers():
    """With a discharge loss the cells give 1/0.8 of what arrives, and the LP wears them by that."""
    n = net()
    n.storage_units["efficiency_dispatch"] = 0.8
    n = run(n, cfg())
    (w,) = W.charged(n)
    out = float(
        (
            n.storage_units_t.p["bat"].clip(lower=0) * n.snapshot_weightings.objective
        ).sum()
    )
    assert w["mwh_per_year"] == pytest.approx(out / 0.8)
    assert n.objective == pytest.approx(
        _paid_by_the_lp(n) + w["objective_eur"], rel=1e-6
    )
    # The LP's own variable, not only the record read back from the plan.
    assert w["eur_per_year"] > 0


def test_the_study_cost_is_the_money_paid_plus_the_wear_it_names():
    from services.adequacy.eh_report import compute_tea
    from services.adequacy.front import _annual_costs, _wear_per_year
    from services.adequacy.report import build_adequacy_report

    n = run(net(), cfg())
    (w,) = W.charged(n)
    rep = build_adequacy_report(n, cfg(), {}, {})
    cost = rep["cost"]
    assert cost["battery_wear_eur"] == pytest.approx(w["objective_eur"])
    assert cost["total_system_cost_eur"] == pytest.approx(
        _paid_by_the_lp(n) + cost["battery_wear_eur"], rel=1e-6
    )
    _capex, opex, _total = _annual_costs(n, rep)
    assert _wear_per_year(n) == pytest.approx(w["eur_per_year"])
    fuel = float(
        (
            (n.generators_t.p * n.generators["marginal_cost"]).sum(axis=1)
            * n.snapshot_weightings.objective
        ).sum()
    )
    assert opex == pytest.approx(fuel + w["eur_per_year"], rel=1e-6)
    tea = compute_tea(
        cost_eur=cost["total_system_cost_eur"],
        served_energy_mwh=1460.0,
        wear_eur=cost["battery_wear_eur"],
    )
    assert "wear of battery cells, not a payment" in tea.notes
    plain = build_adequacy_report(run(net(), cfg("fixed")), cfg("fixed"), {}, {})
    assert plain["cost"]["battery_wear_eur"] is None


def test_at_a_rate_of_zero_the_annuity_is_the_plain_share_of_a_life():
    assert W._annuity_and_slope(0.0, 0.1) == (0.1, 1.0)
    near = W._annuity_and_slope(1e-7, 0.1)
    assert near == pytest.approx((0.1, 1.0), rel=1e-5)


def test_only_a_network_with_priced_cells_has_batteries_to_charge():
    assert W.batteries(pypsa.Network(), cfg()) == {}
    plain = net()
    plain.storage_units = plain.storage_units.drop(columns="inv_energy_overnight")
    assert W.batteries(plain, cfg()) == {}
    negative = net()
    negative.storage_units["inv_energy_overnight"] = -1.0
    assert W.batteries(negative, cfg()) == {}
    for life in (float("nan"), 0.0, float("inf")):  # no life of their own to wear out
        n = net()
        n.storage_units["inv_energy_lifetime"] = life
        assert W.batteries(n, cfg()) == {}
    blank = net()
    blank.storage_units["marginal_cost"] = float("nan")
    assert W.batteries(blank, cfg())["bat"]["own_cost"] == 0.0


def test_a_solve_without_a_battery_to_charge_gets_no_wear_variable():
    for build in (
        lambda n: n.remove("StorageUnit", "bat"),
        lambda n: n.storage_units.__setitem__("active", False),
    ):
        n = net()
        build(n)
        n.optimize.create_model()
        assert W.add_rows(n, n.snapshots, cfg()) == 0
        assert W.VARIABLE not in n.model.variables


def test_a_battery_deleted_after_the_solve_stays_in_what_it_charged():
    """The objective still holds its wear; reading the plan again leaves out what is no longer there."""
    n = run(net(), cfg())
    before = W.charged(n)
    n.remove("StorageUnit", "bat")
    assert before and W.charged(n) == before
    assert W._read(n, n.meta[W.META_KEY]) == []


# ── what the reviews of #3213 found untested ─────────────────────────────────


def lp_wear(n) -> float:
    """W as the LP itself chose it, not the record read back from the plan."""
    return float(n.model.variables[W.VARIABLE].solution.sum())


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: net(days=7, hours=1.0), id="a week"),
        pytest.param(lambda: net(fixed=1.0), id="fixed"),
    ],
)
def test_the_lps_own_variable_is_the_yearly_wear(build):
    n = solve(build(), cfg())
    (w,) = W.charged(n)
    assert w["eur_per_year"] > 0
    assert lp_wear(n) == pytest.approx(w["eur_per_year"], rel=1e-6)


def test_the_rows_start_where_the_use_reaches_the_stated_life():
    """At 1/25 = 0.025 + cycles / 4293.25 the wear begins, and just above it the first row alone counts it."""
    start = (1 / STATED - 0.025) * 6000 * 0.8**1.5
    a, b = W.wear_lines(CELLS, RATE, STATED)[0]
    assert a + b * start == pytest.approx(0.0, abs=1e-6)
    at_80 = max(a + b * 80.0 for a, b in W.wear_lines(CELLS, RATE, STATED))
    assert at_80 == pytest.approx(by_hand(1.0, 80.0)[0], rel=0.05)


def test_a_solve_of_half_the_period_is_charged_for_half():
    n = net(days=2, fixed=1.0)
    first = n.snapshots[:24]
    n.optimize(
        snapshots=first,
        solver_name="highs",
        extra_functionality=lambda n, s: W.add_rows(n, s, cfg()),
    )
    paid = (
        (n.generators_t.p * n.generators["marginal_cost"]).sum(axis=1)
        * n.snapshot_weightings["objective"]
    ).loc[first]
    assert lp_wear(n) > 0
    assert n.objective == pytest.approx(paid.sum() + 0.5 * lp_wear(n), rel=1e-6)


def test_the_wear_of_a_horizon_that_is_no_year_is_put_on_the_basis_of_its_fixed_cost():
    (w,) = W.charged(run(net(days=7, hours=1.0), cfg()))
    assert w["basis_eur"] == pytest.approx(w["eur_per_year"] * 168 / 8760)


def test_a_battery_with_a_rate_of_its_own_is_charged_at_it():
    n = net(fixed=1.0)
    n.storage_units["discount_rate"] = 0.10
    life = by_hand(4.0, 4 * 365)[1]
    want = 4.0 * CELLS * (crf(0.10, life) - crf(0.10, STATED))
    assert W.charged(solve(n, cfg()))[0]["eur_per_year"] == pytest.approx(
        want, rel=0.003
    )


def test_a_charge_a_quarter_above_the_curve_is_named():
    n = net(days=7, fixed=1.0)
    n.loads_t.p_set["l"] = n.loads_t.p_set["l"] * 0.6
    n.snapshot_weightings["objective"] = 3 * 365.0 / 7
    assert W.charged(run(n, cfg()))[0]["may_be_too_small"] is True


def test_only_a_battery_the_solve_sizes_without_wear_is_named():
    n = net()
    n.storage_units["carrier"] = "battery"
    assert W.not_charged(n, cfg()) == []  # it is counted
    n.storage_units["inv_energy_overnight"] = float("nan")
    n.storage_units["p_nom_extendable"] = False
    assert W.not_charged(n, cfg()) == []
    n.storage_units[["p_nom_extendable", "carrier"]] = [True, "H2"]
    assert W.not_charged(n, cfg()) == []


def test_the_system_cost_check_and_the_front_know_the_wear():
    from types import SimpleNamespace

    from harness.system_cost_calculations import _extra_terms
    from services.adequacy.front import _wear_per_year

    def ctx(n):
        return SimpleNamespace(network=n, solver_state={"solver_config": cfg()})

    worn, plain = run(net(), cfg()), run(net(), cfg("fixed"))
    assert _extra_terms(ctx(worn)) is True and _extra_terms(ctx(plain)) is False
    plain.meta[W.META_KEY] = (
        "damaged"  # its wear isn't known, so the check can't claim there is none
    )
    assert _extra_terms(ctx(plain)) is True
    assert _wear_per_year(plain) is None
    two = run(two_periods(), cfg(multi_investment_periods=True))
    total = sum(w["objective_eur"] for w in W.charged(two))
    assert _wear_per_year(two) == pytest.approx(total / 8)  # weights 5 and 3


@pytest.mark.parametrize(
    "column, value, what",
    [
        ("inv_energy_lifetime", 1e-300, "lifetime"),
        ("inv_energy_lifetime", 1e300, "lifetime"),
        ("inv_energy_lifetime", 0.0, "lifetime"),
        ("discount_rate", -1.0, "discount rate"),
        ("discount_rate", 1e9, "discount rate"),
    ],
)
def test_cells_with_an_impossible_life_or_rate_are_named_not_charged(
    column, value, what
):
    from services.results.objective_decomposition import compute_objective_decomposition
    from services.validation_service import _check_battery_own_running_cost

    n = net()
    n.storage_units["carrier"] = "battery"
    n.storage_units[column] = value
    for c in (cfg(), cfg(inflation_rate=0.02)):
        assert W.batteries(n, c) == {} and W.out_of_range(n, c)["bat"]["what"] == what
        (issue,) = _check_battery_own_running_cost(n, c)
        assert (issue.code, issue.name) == ("battery_wear_not_counted", "bat")
        assert what in issue.message
        got = compute_objective_decomposition(n, None, c)
        assert got["battery_wear_not_charged"] == ["bat"]
        rule = got["battery_wear_out_of_range"]["bat"]["rule"]
        assert rule in issue.message  # Results and Issues give the same cause


ROUTES = (
    "asset_economics",
    "objective_decomposition",
    "firm_power",
    "economics_by_carrier",
)


def test_a_damaged_wear_record_is_named_and_breaks_no_page(client, session_ctx):
    """The record travels with an imported project, so any of it may be anything."""
    import copy
    import json

    from tests.test_short_lived_cells import _wait

    r = client.post("/api/projects/from_template/eh_microgrid", params={"name": "d"})
    assert r.status_code in (200, 201), r.text
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait(client, "/api/simulation/status")["status"] == "completed"
    n = session_ctx(client).network
    whole = copy.deepcopy(n.meta[W.META_KEY])
    rows = whole["charged"]
    raw = {k: v for k, v in whole.items() if k != "charged"}
    name = next(iter(raw["batteries"]))

    def row(**change):
        return {**whole, "charged": [{**rows[0], **change}, *rows[1:]]}

    def cells(**change):
        return {
            **raw,
            "batteries": {name: {**raw["batteries"][name], **change}},
        }

    damaged = [
        "text",
        7,
        None,
        [1, 2],
        {},
        {**whole, "charged": "text"},
        {**whole, "charged": {"a": 1}},
        {**whole, "charged": ["text"]},
        {**whole, "charged": [{}]},
        {**whole, "charged": rows * 5000},
        *(
            {**whole, "charged": [{k: v for k, v in rows[0].items() if k != gone}]}
            for gone in rows[0]
        ),
        *(
            row(**{key: bad})
            for key in ("mwh", "eur_per_year", "objective_eur", "basis_eur", "own_cost")
            for bad in ("text", float("nan"), float("inf"), 1e300, None, [1], True)
        ),
        row(life_years="text"),
        row(before_mw=float("inf")),
        row(period="2030"),
        row(period=1.5),
        row(may_be_too_small="yes"),
        row(asset=3),
        row(asset="a" * 5000),
        row(asset="\ud800"),
        row(stage="s" * 5000),
        {**raw, "batteries": "text"},
        {**raw, "factor": [1]},
        {**raw, "factor": {str(i): 1.0 for i in range(100_000)}},
        {**raw, "batteries": {name: "text"}},
        cells(lines="text"),
        cells(lines=[[1.0]]),
        cells(lines=[["a", "b"]]),
        cells(stated_years=0.0),
        cells(stated_years="text"),
        cells(rate=-1.0),
        cells(price=float("nan")),
        cells(own_cost="text"),
        {**raw, "basis": "text"},
    ]

    def strict(text):
        return json.loads(text, parse_constant=lambda c: pytest.fail(c))

    for record in damaged:
        n.meta[W.META_KEY] = copy.deepcopy(record)
        shown = str(record)[:120]
        assert W.charged(n) == [] and W.unreadable(n), shown
        got = {}
        for route in ROUTES:
            r = client.get(f"/api/results/{route}")
            assert r.status_code == 200, (route, shown, r.text[:200])
            got[route] = strict(r.text)
        assert got["objective_decomposition"]["battery_wear_unreadable"] is True
        assert "battery_wear" not in got["objective_decomposition"]
        assert got["asset_economics"]["battery_wear_unreadable"] is True
        split = got["firm_power"]["cost_split"]["residual"]
        assert split["battery_wear_unreadable"] is True

    issues = client.post("/api/simulation/preflight").json()["issues"]
    assert "battery_wear_unreadable" in [i["code"] for i in issues]

    # An unknown field is left out, and what `_read` works out again is the same.
    n.meta[W.META_KEY] = row(extra="x" * 100_000)
    assert W.charged(n) == rows and not W.unreadable(n)
    n.meta[W.META_KEY] = raw
    assert W.charged(n) == rows and not W.unreadable(n)
    n.meta[W.META_KEY] = whole
    assert (
        "battery_wear_unreadable"
        not in client.get("/api/results/objective_decomposition").json()
    )


def test_only_a_plan_sized_without_the_wear_it_would_now_count_reads_out_of_date():
    """A result from before the wear was counted; no project that a new solve would treat the same."""
    from services.solver import solve_rules

    old = net()  # no record: solved before
    assert solve_rules.outdated(old, cfg()) == ("battery_wear",)
    solve_rules.record(old, cfg())
    assert solve_rules.outdated(old, cfg()) == ()

    assert solve_rules.outdated(net(), cfg("fixed")) == ()
    for column, value in (
        ("inv_energy_overnight", float("nan")),
        ("inv_energy_lifetime", 1e300),
        ("discount_rate", 1e6),  # named, never charged
        ("carrier", "H2"),
    ):
        n = net()
        n.storage_units[column] = value
        assert W.batteries(n, cfg()) == {}
        assert solve_rules.outdated(n, cfg()) == (), column


def test_the_value_flow_names_the_wear_beside_the_ledger_per_year():
    """The wear is in what the solve minimised and is no payment: said beside the ledger, on the cost total's
    basis, as the CO2 price is."""
    from services.results.objective_decomposition import compute_objective_decomposition
    from services.results.value_flows import _disclosures

    c = cfg(multi_investment_periods=True, solve_strategy="myopic")
    n = run(two_periods(), c)
    got = _disclosures(n, c, None)
    ((_, mine),) = W.by_asset(n).items()
    for p in (2030, 2035):
        assert got[str(p)]["battery_wear"] > 0
        assert got[str(p)]["battery_wear"] * 5.0 == pytest.approx(mine[p])
    out = compute_objective_decomposition(n, {}, c)
    assert out["battery_wear_total_eur"] == pytest.approx(sum(mine.values()))

    plain = solve(net(), cfg("fixed"))
    assert "battery_wear" not in _disclosures(plain, cfg("fixed"), None)["_"]
    assert "battery_wear_total_eur" not in compute_objective_decomposition(
        plain, {}, cfg("fixed")
    )
    plain.meta[W.META_KEY] = "damaged"
    assert _disclosures(plain, cfg("fixed"), None)["_"]["battery_wear"] is None
