"""E5-21: the ageing of solar and wind in the investment case, worked by hand.

The sites are off the grid: one diesel at `FUEL` EUR per MWh, a flat 1 MW load,
four hours, and solar with 0, 0 to 1 per unit of output. So what ageing costs is
the solar energy that was used and is lost, times the fuel price.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services.results import ageing as A
from services.finance.engine import run_case
from services.finance.sensitivity import degradation_step
from services.results import baseline as B
from tests.test_finance_case_adapter import _fin
from tests.test_value_flow_reconciliation import REF, _solve

pytestmark = pytest.mark.live_solve

FUEL = 100.0
RATE = 0.02
YEARS = 10
COD = date(2030, 1, 1)
#: The loss at the point: half of what is lost in year 10.
HALF = 0.5 * (1.0 - (1.0 - RATE) ** (YEARS - 1))


@pytest.fixture(autouse=True)
def _fresh_cache():
    B.clear_cache()
    A.clear_cache()
    yield
    B.clear_cache()
    A.clear_cache()


def _site(
    *,
    solar_mw=1.0,
    shape=(1.0, 1.0, 0.5, 0.0),
    new=True,
    grid_mw=0.001,
    grid_eur=1e6,
    load_mw=1.0,
    diesel_mw=2.0,
):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", "b")
    n.add("Load", "load", bus="b", p_set=load_mw)
    n.add(
        "Generator",
        "diesel",
        bus="b",
        p_nom=diesel_mw,
        marginal_cost=FUEL,
        overnight_cost=0.0,
        discount_rate=0.07,
    )
    n.add(
        "Generator",
        "pv",
        bus="b",
        carrier="solar",
        p_nom=solar_mw,
        p_max_pu=list(shape),
        overnight_cost=1000.0 if new else 0.0,
        discount_rate=0.07,
    )
    # The connection a value-flow config must name; too dear to use, nothing is bought.
    n.add("Bus", "grid")
    n.add("Generator", "supply", bus="grid", p_nom=1e3)
    n.add(
        "Link", "import", bus0="grid", bus1="b", p_nom=grid_mw, marginal_cost=grid_eur
    )
    owners = [
        {"asset_id": a, "component": "Generator", "owner": "site"}
        for a in ("diesel", "pv")
    ]
    com = {
        "poc_link": "import",
        "value_flows": {
            "template": "single_owner",
            "externals": [
                "retailer",
                "dso",
                "tso",
                "market",
                "tax_authority",
                "capex_supplier",
                "om_contractor",
            ],
            "participants": [{"id": "site", "name": "Site", "role": "site_owner"}],
            "asset_owners": owners,
        },
    }
    return n, com


def _run(
    n,
    com,
    *,
    rate=RATE,
    owner=None,
    ageing=True,
    rates=None,
    budget=None,
    stats=None,
    **solver,
):
    import routers.results as R
    from services.results.finance_case import (
        add_ageing,
        baseline_plan,
        build_finance_case,
    )

    state: dict = {}
    n, cfg = _solve(n, com, state=state, **solver)
    fin = _fin(
        annualise=True,
        analysis_years=YEARS,
        cod_by_asset={g: COD for g in n.generators.index if g != "supply"},
        degradation_by_asset=rates or {"pv": rate, "diesel": 0.0},
    )
    plan = baseline_plan(n, cfg, owner)
    base = B.solve_baseline(n, cfg, plan) if plan.needed else None
    case = build_finance_case(
        n,
        cfg,
        fin,
        result_df=R._result_df,
        baseline=base,
        owner=owner,
        lost_load=state.get("last_lost_load"),
        ageing=ageing and stats is None,
    )
    if stats is None:
        return case
    # The route's own way in: it counts and caps the solves.
    return add_ageing(
        case,
        n,
        cfg,
        fin,
        baseline=base,
        lost_load=state.get("last_lost_load"),
        owner=owner,
        solve_budget=budget,
        stats=stats,
    )


def _year_cost(case, year):
    """What ageing takes off the incremental operating cash in operating `year`."""
    a, b = run_case(_without_ageing(case)), run_case(case)
    i = list(a.tl.years).index(2030 + year - 1)
    return float(a.op_incremental["net"][i] - b.op_incremental["net"][i])


def _without_ageing(case):
    def strip(templates):
        return tuple(
            dataclasses.replace(
                t, lines=tuple(ln for ln in t.lines if not ln.key.startswith("ageing"))
            )
            for t in templates
        )

    return dataclasses.replace(
        case, templates=strip(case.templates), counterfactual=strip(case.counterfactual)
    )


def _lines(case) -> dict:
    return {
        (side, ln.key): ln.amount
        for side in ("templates", "counterfactual")
        for t in getattr(case, side)
        for ln in t.lines
    }


def _ages(case) -> list[str]:
    return [
        ln.key for t in case.templates for ln in t.lines if ln.key.startswith("ageing")
    ]


def _expected(used_mwh_per_day, year):
    """Fuel for the solar energy used and lost in operating `year`, the four
    hours annualised, at the price of that year (2 % a year from 2030):
    straight through the half-loss point."""
    loss = 1.0 - (1.0 - RATE) ** (year - 1)
    return used_mwh_per_day * loss * FUEL * (8760.0 / 4.0) * 1.02 ** (year - 1)


def test_off_grid_new_solar_costs_the_fuel_for_the_energy_lost(reset_backend):
    case = _run(*_site())
    # Used 2.5 MWh of solar in the four hours; nothing was spilled.
    assert _year_cost(case, 1) == pytest.approx(0.0, abs=1.0)
    assert _year_cost(case, YEARS) == pytest.approx(_expected(2.5, YEARS), rel=1e-4)


def test_off_grid_spare_solar_is_lost_for_free(reset_backend):
    # 2 MW of solar: hours 1 and 2 give 2 MW against 1 MW of load (spare), hour 3 0.5 MW.
    case = _run(*_site(solar_mw=2.0, shape=(1.0, 1.0, 0.25, 0.0)))
    assert _year_cost(case, YEARS) == pytest.approx(_expected(0.5, YEARS), rel=1e-4)


# ── a. 0 %: as before ────────────────────────────────────────────────────────


def test_a_rate_of_zero_changes_nothing(reset_backend):
    before = _run(*_site(), rate=0.0, ageing=False)
    after = _run(*_site(), rate=0.0)
    assert _lines(after) == _lines(before)
    assert not [f for f in after.flags if f.startswith("ageing")]


def test_a_solve_at_full_output_gives_the_plans_own_cash(reset_backend):
    import routers.results as R
    from services.adequacy.eh_report import _live_result_df
    from services.results.finance_case import baseline_plan, build_finance_case

    n, cfg = _solve(*_site())
    fin = _fin(
        annualise=True, analysis_years=YEARS, cod_by_asset={"pv": COD, "diesel": COD}
    )
    base = B.solve_baseline(n, cfg, baseline_plan(n, cfg))
    plain = build_finance_case(
        n, cfg, fin, result_df=R._result_df, baseline=base, ageing=False
    )
    full = A.solve_aged(n, cfg, [{"pv": 0.0}], None)
    again = build_finance_case(
        full.network, cfg, fin, result_df=_live_result_df, baseline=base, ageing=False
    )
    assert full.solves == 1
    assert _lines(again) == pytest.approx(_lines(plain), abs=1.0)


# ── c, d. Solar that stands today ────────────────────────────────────────────


def _with_new(n, com, name, **attrs):
    n.add(
        "Generator", name, bus="b", overnight_cost=1000.0, discount_rate=0.07, **attrs
    )
    com["value_flows"]["asset_owners"].append(
        {"asset_id": name, "component": "Generator", "owner": "site"}
    )
    return n, com


def test_solar_that_stands_on_both_sides_costs_nothing(reset_backend):
    case = _run(
        *_with_new(*_site(new=False), "spare", p_nom=1.0, marginal_cost=200.0),
        rates={"pv": RATE, "diesel": 0.0, "spare": 0.0},
    )
    assert _ages(case)
    for year in (2, YEARS):
        assert _year_cost(case, year) == pytest.approx(0.0, abs=1.0)


def test_solar_standing_today_can_raise_the_npv_with_ageing(reset_backend):
    # New wind covers the whole load: the old solar's lost energy costs nothing with the
    # project, and fuel without it.
    case = _run(
        *_with_new(*_site(new=False), "wind", p_nom=1.0),
        rates={"pv": RATE, "diesel": 0.0, "wind": 0.0},
    )
    assert _year_cost(case, YEARS) == pytest.approx(-_expected(2.5, YEARS), rel=1e-4)
    assert (
        run_case(case).metrics["project_pre_tax_npv"]
        > run_case(_without_ageing(case)).metrics["project_pre_tax_npv"]
    )
    assert "ageing_on_both_sides" in case.flags


# ── e. against a separate solve ──────────────────────────────────────────────


def _export(n, com):
    n.add("Link", "export", bus0="b", bus1="grid", p_nom=10.0, marginal_cost=0.01)
    n.generators.loc["supply", "p_min_pu"] = -1.0
    n.links_t["ic_export_price"] = pd.DataFrame({"export": 40.0}, index=n.snapshots)
    com.update(export_link="export", export_price_ref=REF)
    com["value_flows"]["export_revenue_to"] = "asset_owner"
    return n, com


@pytest.mark.parametrize(
    "site",
    [
        pytest.param(lambda: _site(grid_mw=5.0, grid_eur=60.0), id="grid"),
        pytest.param(lambda: _site(grid_mw=0.3, grid_eur=60.0), id="full_connection"),
        pytest.param(
            lambda: _export(*_site(solar_mw=2.0, grid_mw=5.0, grid_eur=150.0)),
            id="exports",
        ),
    ],
)
def test_the_yearly_charge_equals_a_separate_solve(reset_backend, site):
    case = _run(*site())
    plain, _ = _solve(*site())
    cost = float(plain.objective)
    n, com = site()
    n.generators_t.p_max_pu["pv"] *= 1.0 - HALF
    aged, _ = _solve(n, com)
    # The line goes straight through the half-loss point: twice its cost in year 10.
    want = 2.0 * (float(aged.objective) - cost) * (8760.0 / 4.0) * 1.02 ** (YEARS - 1)
    assert want > 1000.0
    assert _year_cost(case, YEARS) == pytest.approx(want, rel=1e-4)


# ── f. the island rule ───────────────────────────────────────────────────────


@pytest.mark.parametrize("skipped", [None, "no_critical_load"])
def test_the_aged_solve_keeps_the_island_rule_or_says_so(
    reset_backend, tmp_path, skipped
):
    from services.pypsa_service import PyPSAService

    n, cfg = _solve(*_site())
    seen = []

    def solve(conf, network, *a, **k):
        seen.append(
            (conf.island_constraints, PyPSAService._solving_ctx.ctx.storage_dir)
        )
        network._island_facts = {"skipped": skipped} if skipped else {}
        return "ok", "optimal"

    conf = dataclasses.replace(cfg, island_constraints=True)
    if skipped is None:
        A.solve_aged(n, conf, [{"pv": HALF}], tmp_path, solve=solve)
    else:
        with pytest.raises(A.AgeingRefused) as refused:
            A.solve_aged(n, conf, [{"pv": HALF}], tmp_path, solve=solve)
        assert refused.value.reason == f"island_rule_dropped:{skipped}"
    assert seen == [(True, tmp_path)]


def test_a_reloaded_dispatch_only_plan_is_not_held_to_the_rule(
    reset_backend, tmp_path, monkeypatch
):
    """Reloaded, the solve's note that it skipped the rule is gone."""
    from services.solver import island as rows

    n, cfg = _solve(*_site())  # nothing extendable
    monkeypatch.setattr(rows, "load_project_island", lambda: {})
    monkeypatch.setattr(rows, "_sizable", lambda network, island: [])
    held = []

    def solve(conf, network, *a, **k):
        held.append(getattr(network, rows.HELD_ATTR, None))
        network._island_facts = {"skipped": "dispatch-only"}
        return "ok", "optimal"

    A.solve_aged(
        n,
        dataclasses.replace(cfg, island_constraints=True),
        [{"pv": HALF}],
        tmp_path,
        solve=solve,
    )
    assert held == [None]


# ── g. two parties, and a contract's end ─────────────────────────────────────


def _two_parties(tenor=10):
    n, com = _site()
    com["value_flows"].update(
        template="btm_ppa",
        participants=[
            {"id": "site", "name": "Site", "role": "offtaker"},
            {"id": "developer", "name": "Dev", "role": "developer"},
        ],
        asset_owners=[
            {"asset_id": "pv", "component": "Generator", "owner": "developer"},
            {"asset_id": "diesel", "component": "Generator", "owner": "site"},
        ],
    )
    com["contracts"] = [
        {
            "type": "ppa",
            "id": "ppa1",
            "kind": "pay_as_produced",
            "price": 50.0,
            "tenor_years": tenor,
            "seller": "developer",
            "buyer": "site",
            "asset_ids": ["pv"],
            "changes_dispatch": False,
        }
    ]
    return n, com


def test_the_parties_parts_add_up_to_the_whole(reset_backend):
    # Each party's own cash (not against its comparison site).
    site, developer = (
        dataclasses.replace(_run(*_two_parties(), owner=o), counterfactual=())
        for o in ("site", "developer")
    )
    # The PPA price stays at 50 while fuel rises 2 % a year.
    paid = _expected(2.5, 5) * 0.5 / 1.02**4
    assert not [
        f for o in (site, developer) for f in o.flags if f.startswith("bought_energy")
    ]
    assert _year_cost(developer, 5) == pytest.approx(paid, rel=1e-4)
    assert _year_cost(site, 5) == pytest.approx(_expected(2.5, 5) - paid, rel=1e-4)


def test_a_contract_that_has_ended_no_longer_ages(reset_backend):
    developer = _run(*_two_parties(tenor=5), owner="developer")
    assert _year_cost(developer, 5) > 1000.0
    assert _year_cost(developer, 6) == pytest.approx(0.0, abs=1.0)


# ── h. two stages ────────────────────────────────────────────────────────────


def test_a_unit_of_the_second_stage_has_lost_nothing_in_its_first_year():
    case = SimpleNamespace(
        inputs=SimpleNamespace(
            degradation_by_asset={"pv": RATE, "pv2": RATE}, analysis_years=10
        ),
        cod=COD,
        asset_cod={"pv2": date(2034, 1, 1)},
    )
    first, second = A.half_losses(case, ["pv", "pv2"], [2030, 2035])
    # The first period ends in 2034: pv's fifth year, pv2's first.
    assert first == pytest.approx({"pv": 0.5 * (1 - 0.98**4), "pv2": 0.0})
    assert second == pytest.approx(
        {"pv": 0.5 * (1 - 0.98**9), "pv2": 0.5 * (1 - 0.98**5)}
    )


# ── not established ──────────────────────────────────────────────────────────


def test_a_yearly_target_the_aged_system_misses_is_named_not_counted_as_zero(
    reset_backend,
):
    # 2.5 of the 4 MWh are solar: 62.5 %, under 60 % once the solar has aged.
    case = _run(*_site(new=False), min_renewable_fraction=0.6)
    reason = [f for f in case.flags if f.startswith("ageing_not_established:")]
    assert (
        reason
        and "aged_solve_failed" in reason[0]
        and "min_renewable_fraction" in reason[0]
    )
    metrics = run_case(case).metrics
    assert metrics["project_pre_tax_npv"] is None
    assert metrics["project_pre_tax_npv_without_ageing"] is not None


def test_more_unserved_load_is_named_in_mwh(reset_backend):
    case = _run(
        *_site(
            solar_mw=100.0, shape=(1.0, 1.0, 0.5, 0.5), load_mw=100.0, diesel_mw=50.0
        ),
        voll=10_000.0,
    )
    got = [
        float(f.split(":")[1])
        for f in case.flags
        if f.startswith("ageing_unserved_mwh:")
    ]
    # Hours 3 and 4: 50 MW of solar and 50 MW of diesel against 100 MW; the solar ages.
    assert got == [pytest.approx(2 * 50.0 * HALF, abs=0.05)]
    # Four hours, not a year: the flag says what the figure is counted over.
    assert any(
        f.startswith("ageing_unserved_mwh:") and f.endswith(":periods")
        for f in case.flags
    )


def test_the_up_step_of_the_sensitivity_ages_a_unit_whose_stated_rate_is_0():
    """E5-21: the step moves a stated 0 up, so the second solve must take the unit."""
    n = SimpleNamespace(generators=pd.DataFrame(index=["solar", "wind"]))
    stated = {"degradation_by_asset": {"solar": 0.005, "wind": 0.0}}
    up, _ = degradation_step(stated, 0.001)
    assert A.ageing_units(n, SimpleNamespace(**stated)) == ["solar"]
    assert A.ageing_units(n, SimpleNamespace(**up)) == ["solar", "wind"]


def test_a_new_rate_solves_the_aged_side_again(reset_backend):
    """The same plan with another rate is another aged solve: the cache holds both."""
    _run(*_site(), rate=RATE)
    again = _run(*_site(), rate=2 * RATE)
    A.clear_cache()
    assert _lines(again) == _lines(_run(*_site(), rate=2 * RATE))


def test_a_battery_keeps_the_plans_life_and_the_case_says_so(reset_backend):
    n, com = _site()
    assert "ageing_battery_life_from_plan" not in _run(n, com).flags
    n, com = _site()
    n.add("StorageUnit", "bat", bus="b", p_nom=0.5, max_hours=2, build_year=2030)
    com["value_flows"]["asset_owners"].append(
        {"asset_id": "bat", "component": "StorageUnit", "owner": "site"}
    )
    assert "ageing_battery_life_from_plan" in _run(n, com).flags


@pytest.mark.parametrize("budget, solved", [(0, 0), (1, 1), (None, 1)])
def test_the_aged_solve_is_counted_budgeted_and_cached(reset_backend, budget, solved):
    """Off grid with new solar there is one side to solve: budget 1 is enough,
    0 is not, and a second case takes the solve from the cache."""
    stats: dict = {}
    case = _run(*_site(), budget=budget, stats=stats)
    assert stats["ageing_solves"] == solved
    # The new solar is not on the comparison site: nothing there ages.
    assert "ageing_on_both_sides" not in case.flags
    said = [f for f in case.flags if "no_solve_left_in_run_budget" in f]
    assert bool(said) is (solved == 0)
    if solved:
        again: dict = {}
        assert _lines(_run(*_site(), budget=0, stats=again)) == _lines(case)
        assert again["ageing_solves"] == 0


def test_each_period_and_unit_gives_its_own_energy():
    """Two investment periods: a period's energy is its own hours, weighted."""
    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], pd.RangeIndex(2)]))
    n.snapshot_weightings.loc[:, "generators"] = [1.0, 2.0, 3.0, 4.0]
    n.add("Bus", "b")
    for name, size in (("pv", 10.0), ("wind", 1.0)):
        n.add("Generator", name, bus="b", p_nom=size)
        n.generators.loc[name, "p_nom_opt"] = size
    n.generators_t.p_max_pu = pd.DataFrame(
        {"pv": [0.5, 1.0, 0.0, 0.25], "wind": [1.0, 0.0, 1.0, 1.0]},
        index=n.snapshots,
    )
    assert A.available(n, ["pv", "wind"]) == [
        {"pv": 25.0, "wind": 1.0},
        {"pv": 10.0, "wind": 7.0},
    ]
