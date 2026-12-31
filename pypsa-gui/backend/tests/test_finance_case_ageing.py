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
#: The loss at the first point: half of what is lost in year 10.
HALF = 0.5 * (1.0 - (1.0 - RATE) ** (YEARS - 1))


@pytest.fixture
def project(reset_backend, monkeypatch, tmp_path):
    """A project with a folder: without one no solve is kept."""
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(
        PyPSAService.solve_target_context(), "storage_dir", str(tmp_path)
    )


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


# ── loss points ──


def _spare_then_short(year):
    """1.12 MW of solar against 1 MW in hours 1 and 2: the first 10.7 % lost is
    spare, so the point at half of year 10's loss costs nothing and the one at
    all of it does."""
    loss = lambda k: 1.0 - (1.0 - RATE) ** (k - 1)  # noqa: E731
    full = loss(YEARS)
    at_full = 2.0 * (1.0 - 1.12 * (1.0 - full)) * FUEL * (8760.0 / 4.0)
    # Straight from nothing at half the loss to `at_full` at all of it.
    share = max(loss(year) - full / 2.0, 0.0) / (full / 2.0)
    return at_full * share * 1.02 ** (year - 1)


@pytest.mark.parametrize("year", [2, 7, YEARS])
def test_cost_is_read_along_both_straight_pieces(reset_backend, year):
    case = _run(*_site(solar_mw=1.12, shape=(1.0, 1.0, 0.0, 0.0)))
    assert _spare_then_short(YEARS) > 1000.0
    assert _year_cost(case, year) == pytest.approx(
        _spare_then_short(year), rel=1e-4, abs=1.0
    )
    assert "ageing_between_solves:50+100" in case.flags


def test_more_loss_points_need_no_more_than_the_list(reset_backend, monkeypatch):
    monkeypatch.setattr(A, "LOSS_POINTS", (0.25, 0.5, 0.75, 1.0))
    stats: dict = {}
    case = _run(*_site(), stats=stats)
    assert stats["ageing_solves"] == 4
    assert "ageing_between_solves:25+50+75+100" in case.flags
    assert _year_cost(case, YEARS) == pytest.approx(_expected(2.5, YEARS), rel=1e-4)


def test_the_lines_do_not_grow_with_the_number_of_units(reset_backend):
    """100 units that age hold the line count of one (SECURITY 1)."""

    def built(units):
        n, com = _site(solar_mw=1.0 / units)
        rates = {"pv": RATE, "diesel": 0.0}
        for i in range(1, units):
            name = f"pv{i}"
            n.add(
                "Generator",
                name,
                bus="b",
                carrier="solar",
                p_nom=1.0 / units,
                p_max_pu=[1.0, 1.0, 0.5, 0.0],
                overnight_cost=1000.0,
                discount_rate=0.07,
            )
            com["value_flows"]["asset_owners"].append(
                {"asset_id": name, "component": "Generator", "owner": "site"}
            )
            rates[name] = RATE
        return _run(n, com, rates=rates)

    one, many = built(1), built(100)
    assert len(_ages(many)) == len(_ages(one)) > 0
    assert _year_cost(many, YEARS) == pytest.approx(_expected(2.5, YEARS), rel=1e-4)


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
    year = (8760.0 / 4.0) * 1.02 ** (YEARS - 1)
    assert (float(aged.objective) - cost) * year > 100.0
    # Year 10 is the second loss point itself: all it has lost.
    n, com = site()
    n.generators_t.p_max_pu["pv"] *= 1.0 - 2.0 * HALF
    aged, _ = _solve(n, com)
    want = (float(aged.objective) - cost) * year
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
    first, second = A.period_losses(case, ["pv", "pv2"], [2030, 2035])
    # The first period ends in 2034: pv's fifth year, pv2's first.
    assert first == pytest.approx({"pv": 1 - 0.98**4, "pv2": 0.0})
    assert second == pytest.approx({"pv": 1 - 0.98**9, "pv2": 1 - 0.98**5})


# ── not established ──────────────────────────────────────────────────────────


def test_a_yearly_target_the_aged_system_misses_is_left_out_and_named(reset_backend):
    # 2.5 of the 4 MWh are solar: 62.5 %, under 60 % once the solar has aged.
    case = _run(*_site(new=False), min_renewable_fraction=0.6)
    assert not _not_established(case)
    # The solar stands on both sides: read the project's alone.
    case = dataclasses.replace(
        case, counterfactual=_without_ageing(case).counterfactual
    )
    assert _year_cost(case, YEARS) == pytest.approx(_expected(2.5, YEARS), rel=1e-4)
    flag, *_ = [f for f in case.flags if f.startswith("ageing_missed_target:")]
    _, side, target, reached, asked = flag.split(":")
    assert (side, target, float(asked)) == ("plan", "min_renewable_fraction", 0.6)
    assert float(reached) == pytest.approx(0.625 * (1 - 2 * HALF), abs=1e-4)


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
    assert got == [pytest.approx(4 * 50.0 * HALF, abs=0.05)]  # at all the loss
    # Four hours, not a year: the flag says what the figure is counted over.
    assert any(
        f.startswith("ageing_unserved_mwh:") and f.endswith(":hours")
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


@pytest.mark.parametrize(
    "column, value, reused",
    [
        pytest.param("capital_cost", 5e4, True, id="capex"),
        pytest.param("fom_cost", 2e4, True, id="opex"),
        pytest.param("marginal_cost", 1.0, False, id="operating_cost"),
    ],
)
def test_a_changed_cost_gives_the_same_lines_with_and_without_reuse(
    project, column, value, reused
):
    """A stored aged solve serves a change that cannot alter operation, and the
    case is priced as if it had solved again."""

    def changed():
        n, com = _site(grid_mw=0.3, grid_eur=60.0)
        n.generators.loc["pv", column] = value
        return n, com

    _run(*_site(grid_mw=0.3, grid_eur=60.0))
    stats: dict = {}
    warm = _lines(_run(*changed(), stats=stats))
    assert (stats["ageing_solves"] == 0) is reused
    A.clear_cache()
    assert warm == pytest.approx(_lines(_run(*changed())), rel=1e-9)


def test_a_battery_keeps_the_plans_life_and_the_case_says_so(reset_backend):
    n, com = _site()
    assert "ageing_battery_life_from_plan" not in _run(n, com).flags
    n, com = _site()
    n.add("StorageUnit", "bat", bus="b", p_nom=0.5, max_hours=2, build_year=2030)
    com["value_flows"]["asset_owners"].append(
        {"asset_id": "bat", "component": "StorageUnit", "owner": "site"}
    )
    assert "ageing_battery_life_from_plan" in _run(n, com).flags


@pytest.mark.parametrize("budget, solved", [(1, 0), (2, 2), (None, 2)])
def test_the_aged_solve_is_counted_budgeted_and_cached(project, budget, solved):
    """Off grid with new solar there is one side to solve, once per loss point:
    budget 2 is enough, 1 is not, and a second case takes both from the cache."""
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


def test_the_npv_without_ageing_stands_with_its_figure_without_end_value(monkeypatch):
    from models.finance import TerminalValueRule

    case, _ = _add(monkeypatch, solve_budget=0)
    rule = TerminalValueRule(method="fixed", value=1_000_000.0)
    case = dataclasses.replace(
        case, inputs=case.inputs.model_copy(update={"terminal_value": rule})
    )
    bare = dataclasses.replace(
        case,
        inputs=case.inputs.model_copy(update={"terminal_value": TerminalValueRule()}),
    )
    m = run_case(case).metrics
    got = m["project_pre_tax_npv_without_end_value_without_ageing"]
    want = run_case(_without_ageing(bare)).metrics["project_pre_tax_npv"]
    assert got == pytest.approx(want)
    assert got != pytest.approx(m["project_pre_tax_npv_without_ageing"])
    # No tax is stated here, so after tax neither figure is established.
    assert m["project_post_tax_npv_without_end_value_without_ageing"] is None


# ── h. solves that stopped early, raised or cannot be set up ────────────────


def _not_established(case) -> list[str]:
    said = "ageing_not_established:"
    return [f.removeprefix(said) for f in case.flags if f.startswith(said)]


def _add(monkeypatch, *, prepare=None, conf=None, **kw):
    """`add_ageing` on the off-grid site, after `prepare(n, base)` of its solved plan."""
    import routers.results as R
    from services.results.finance_case import add_ageing, build_finance_case

    n, cfg = _solve(*_site())
    fin = _fin(
        annualise=True,
        analysis_years=YEARS,
        cod_by_asset={"pv": COD, "diesel": COD},
        degradation_by_asset={"pv": RATE, "diesel": 0.0},
    )
    case = build_finance_case(
        n, cfg, fin, result_df=R._result_df, baseline=None, ageing=False
    )
    if prepare is not None:
        prepare(n)
    stats: dict = kw.pop("stats", {})
    out = add_ageing(
        case,
        n,
        dataclasses.replace(cfg, **(conf or {})),
        fin,
        stats=stats,
        **kw,
    )
    return out, stats


def test_an_aged_solve_stopped_at_its_limit_is_not_used(reset_backend, monkeypatch):
    case, stats = _add(monkeypatch, solve=lambda *a, **k: ("ok", "time_limit"))
    assert _not_established(case) == ["aged_solve_stopped:time_limit"]
    assert stats["ageing_solves"] == 1


def test_a_plan_stopped_at_its_limit_says_nothing_about_ageing(
    reset_backend, monkeypatch
):
    from services.solver import stopped_solves

    def stop(n):
        n.meta[stopped_solves.META_KEY] = "time_limit"

    case, stats = _add(monkeypatch, prepare=stop)
    assert _not_established(case) == ["plan_solve_stopped:time_limit"]
    assert stats["ageing_solves"] == 0


def test_a_comparison_solve_stopped_at_its_limit_says_nothing_about_ageing(
    reset_backend, monkeypatch
):
    from services.solver import stopped_solves

    real = B.solve_baseline

    def stopped(*a, **k):
        base = real(*a, **k)
        base.network.meta[stopped_solves.META_KEY] = "time_limit"
        return base

    monkeypatch.setattr(B, "solve_baseline", stopped)
    n, com = _site()
    _with_new(n, com, "wind", p_nom=1.0)
    case = _run(n, com, stats={})
    assert _not_established(case) == ["today_solve_stopped:time_limit"]


def test_a_solve_keeps_on_its_network_that_it_stopped_early(monkeypatch):
    from services.solver import stopped_solves

    n, com = _site()
    n.meta[stopped_solves.META_KEY] = "time_limit"  # an earlier solve's
    n, _ = _solve(n, com)
    assert stopped_solves.stopped(n) is None
    monkeypatch.setattr(stopped_solves, "seen", lambda: "time_limit")
    n, _ = _solve(*_site())
    assert stopped_solves.stopped(n) == "time_limit"


def test_a_stop_with_a_plan_in_hand_is_noted():
    """What linopy reports "ok" at a limit: kept by `stopped_solves`, and noted."""
    import linopy
    from linopy.constants import Result, Solution, Status

    from services.solver import stopped_solves

    m = linopy.Model()
    x = m.add_variables(lower=0, name="x")
    m.add_constraints(x >= 1, name="c")
    m.add_objective(x)
    primal = pd.Series([1.0]).to_numpy()
    held = Solution(primal=primal, dual=pd.Series([1.0]).to_numpy(), objective=1.0)
    stopped_solves.begin()
    m.assign_result(Result(Status.from_termination_condition("time_limit"), held))
    assert stopped_solves.seen() == "time_limit"
    stopped_solves.begin()
    assert stopped_solves.seen() is None


def test_a_solve_that_raises_is_not_counted_as_none(reset_backend, monkeypatch):
    """It may have optimised first: the reservation stays charged."""

    def solve(*a, **k):
        raise RuntimeError("after the solver")

    stats: dict = {}
    with pytest.raises(RuntimeError):
        _add(monkeypatch, solve=solve, stats=stats)
    assert "ageing_solves" not in stats


@pytest.mark.parametrize("error", ["refusal", "value"])
def test_unreadable_island_settings_leave_ageing_unknown(
    reset_backend, monkeypatch, error
):
    from services.solver import island as rows

    def read():
        raise (rows.IslandRefusal("bad") if error == "refusal" else ValueError("bad"))

    monkeypatch.setattr(rows, "load_project_island", read)
    case, stats = _add(monkeypatch, conf={"island_constraints": True})
    assert _not_established(case) == ["island_settings_unreadable"]
    assert stats["ageing_solves"] == 0


# ── a yearly target the aged side cannot meet ────────────────────────────────

#: t CO2 per MWh and EUR per MWh of the two fired units: the cheap one emits more.
COAL, GAS = (1.0, 10.0), (0.4, 100.0)
CO2_HOURLY = 1.1  # t over the four hours that the cap allows


def _two_emitters():
    """Solar (1, 1, 0.5, 0 MW) against a 1 MW load: 1.5 MWh are fired. Under the
    cap 0.83 MWh of them must be gas; with aged solar no mix meets it."""
    n, com = _site(new=False)
    n.remove("Generator", "diesel")
    n.add("Carrier", "coal", co2_emissions=COAL[0])
    n.add("Carrier", "gas", co2_emissions=GAS[0])
    com["value_flows"]["asset_owners"] = [
        a for a in com["value_flows"]["asset_owners"] if a["asset_id"] != "diesel"
    ]
    for name, (_co2, cost) in (("coal", COAL), ("gas", GAS)):
        n.add(
            "Generator",
            name,
            bus="b",
            carrier=name,
            p_nom=1.0,
            marginal_cost=cost,
            overnight_cost=0.0,
            discount_rate=0.07,
        )
        com["value_flows"]["asset_owners"].append(
            {"asset_id": name, "component": "Generator", "owner": "site"}
        )
    return n, com


def _capped(how, **solver):
    n, com = _two_emitters()
    rates = {"pv": RATE, "coal": 0.0, "gas": 0.0}
    # 1.5 MWh fired with at most `limit` t: coal at 1.5 MWh of it would be 1.5 t.
    limit = 1.5 * GAS[0] + 0.01
    if how == "goal":
        got = _run(n, com, rates=rates, co2_limit_t_per_yr=limit * 8760 / 4, **solver)
        return got, limit
    n.add(
        "GlobalConstraint",
        "co2",
        type="primary_energy",
        carrier_attribute="co2_emissions",
        sense="<=",
        constant=limit,
    )
    return _run(n, com, rates=rates, **solver), limit


@pytest.mark.parametrize("how", ["goal", "constraint"])
def test_a_missed_target_never_lowers_the_running_costs(reset_backend, how):
    case, limit = _capped(how)
    # The solar stands today too, so the two sides age alike: read the project's alone.
    case = dataclasses.replace(
        case, counterfactual=_without_ageing(case).counterfactual
    )
    # Without the cap the plan and the aged side both burn coal: ageing costs the
    # solar energy lost times the coal price, not a switch from gas to coal.
    assert _year_cost(case, YEARS) == pytest.approx(
        _expected(2.5, YEARS) * COAL[1] / FUEL, rel=1e-4
    )
    assert (
        run_case(case).metrics["project_pre_tax_npv"]
        < run_case(_without_ageing(case)).metrics["project_pre_tax_npv"]
    )
    flag, today = [f for f in case.flags if f.startswith("ageing_missed_target:")]
    assert today == flag.replace(":plan:", ":today:")
    _, side, target, reached, asked = flag.split(":")
    assert side == "plan"
    hourly = 1.5 + 2.5 * 2 * HALF  # t: coal for all that is fired at full loss
    if how == "goal":
        assert target == "co2_limit_t_per_yr"
        assert float(reached) == pytest.approx(hourly * 2190, rel=1e-4)
        assert float(asked) == pytest.approx(limit * 2190, rel=1e-4)
    else:
        assert target == "co2 (a year)"
        assert float(reached) == pytest.approx(hourly, rel=1e-4)
        assert float(asked) == pytest.approx(limit)


def test_a_missed_unserved_load_limit_names_the_unserved_mwh(reset_backend):
    n, com = _site(
        solar_mw=100.0,
        shape=(1.0, 1.0, 0.5, 0.5),
        load_mw=100.0,
        diesel_mw=50.0,
        new=False,
    )
    # The plan serves everything; the aged solar leaves hours 3 and 4 short.
    case = _run(n, com, voll=10_000.0, ens_cap_permyriad=1.0)
    flag, *_ = [f for f in case.flags if f.startswith("ageing_missed_target:")]
    _, side, target, reached, _asked = flag.split(":")
    assert (side, target) == ("plan", "ens_cap_permyriad")
    assert float(reached) == pytest.approx(2 * 50.0 * 2 * HALF * 2190, rel=1e-4)


# With load shedding allowed the aged side has a solution that keeps the target, by
# switching load off: ageing must cost the same as where nothing may be switched off.
@pytest.mark.parametrize("how", ["goal", "constraint"])
def test_a_target_is_never_kept_by_switching_load_off(reset_backend, how):
    case, _ = _capped(how, voll=10_000.0)
    case = dataclasses.replace(
        case, counterfactual=_without_ageing(case).counterfactual
    )
    assert _year_cost(case, YEARS) == pytest.approx(
        _expected(2.5, YEARS) * COAL[1] / FUEL, rel=1e-4
    )
    assert any(f.startswith("ageing_missed_target:plan:") for f in case.flags)
    assert not any(f.startswith("ageing_unserved_mwh") for f in case.flags)


# The aged site cannot serve its load with or without the target: the unserved
# energy is ageing's own, and a target that is still kept is not named.
@pytest.mark.parametrize(
    "target",
    [{"co2_limit_t_per_yr": 1e9}, {"ens_cap_permyriad": 9000.0}],
    ids=["co2", "ens"],
)
def test_load_unserved_without_the_target_too_is_named_and_no_target_missed(
    reset_backend, target
):
    n, com = _site(
        solar_mw=100.0,
        shape=(1.0, 1.0, 0.5, 0.5),
        load_mw=100.0,
        diesel_mw=50.0,
        new=False,
    )
    case = _run(n, com, voll=10_000.0, **target)
    assert not [f for f in case.flags if f.startswith("ageing_missed_target:")]
    assert any(f.startswith("ageing_unserved_mwh:") for f in case.flags)
    assert not _not_established(case)


# The plan's side: the aged solve with the target, then two aged and one at full
# output without it. The comparison site is the same network, so only its attempt
# with the target runs again.
@pytest.mark.parametrize("budget, solved", [(5, True), (4, False)])
def test_leaving_the_targets_out_takes_its_solves_from_the_budget(
    project, budget, solved
):
    stats: dict = {}
    case = _run(
        *_site(new=False), min_renewable_fraction=0.6, budget=budget, stats=stats
    )
    assert (not _not_established(case)) is solved
    assert stats["ageing_solves"] == budget
    if not solved:
        assert "no_solve_left_in_run_budget" in _not_established(case)[0]


@pytest.mark.parametrize(
    "rates, ages",
    [
        ({"pv": 0.005}, True),
        ({"pv": [0.0, 0.01]}, True),
        ({"pv": 0.0}, False),
        ({}, False),
    ],
)
def test_only_a_case_with_an_ageing_unit_reads_out_of_date(rates, ages):
    from services.finance.investment_case_runner import assumptions_digest
    from services.results.finance_case import network_rules

    n, com = _site()
    finance = {"degradation_by_asset": rates}
    rules = network_rules(n, com, finance)
    assert rules.get("ageing") == (1 if ages else None)

    def key(network):
        return assumptions_digest(
            finance=finance,
            commercial=None,
            dispatch=None,
            packs={},
            network_rules=network,
        )[0]

    before = {k: v for k, v in rules.items() if k != "ageing"}
    assert (key(rules) != key(before)) is ages


def test_a_line_that_only_one_loss_point_has_is_read():
    """A line can first appear at the full loss (a purchase the half never needs)."""
    from services.finance.case import TemplateLine

    bought = TemplateLine("energy:bought", "energy", -10.0, "energy")
    lines = A._aged_lines(
        SimpleNamespace(lines=()),
        SimpleNamespace(lines=()),
        [SimpleNamespace(lines=()), SimpleNamespace(lines=(bought,))],
        ["pv"],
        [{"pv": 1.0}, {"pv": 2.0}],
        {"pv": 1.0},
        {"pv": pd.Series([2.0]).to_numpy()},
        pd.Series([2030]).to_numpy(),
    )
    assert [ln.key for ln in lines] == [
        "ageing:2:energy:bought",
        "ageing_base:2:energy:bought",
    ]


# One side cannot keep the target with aged output, the other keeps it by paying
# more: both are solved without it, so neither is charged for the target.
def test_both_sides_leave_the_targets_out_when_one_has_to(reset_backend):
    cap = {"co2_limit_t_per_yr": (1.5 * GAS[0] + 0.01) * 8760 / 4}
    loose = {"co2_limit_t_per_yr": 1.0 * 8760 / 4}  # aged, all gas is 0.77 t
    sides = []
    for target, gas_mw in ((cap, 1.0), (loose, 2.0)):
        n, com = _two_emitters()
        n.generators.loc["gas", "p_nom"] = gas_mw
        state: dict = {}
        n, cfg = _solve(n, com, state=state, **target)
        sides.append((n, cfg, state.get("last_lost_load")))

    (project, today), solves = A.solve_sides(
        sides, [[{"pv": HALF}], [{"pv": 2 * HALF}]], None
    )

    assert project.missed and today.missed == ()
    cost = today.aged[-1].network.objective - today.full.network.objective
    assert cost == pytest.approx(2.5 * 2 * HALF * COAL[1], rel=1e-4)
    assert solves <= 8


def test_less_product_made_with_aged_output_is_named_with_its_value(reset_backend):
    n, com = _site(load_mw=0.0, diesel_mw=0.5, new=False)
    n.add("Bus", "nh3")
    n.buses.loc["nh3", "lost_production_value"] = 500.0
    n.buses.loc["nh3", "mwh_per_t"] = 0.005
    n.add("Load", "delivery", bus="nh3", p_set=1.0)
    n.add("Link", "unit", bus0="b", bus1="nh3", p_nom=1.0)
    case = _run(n, com)
    flag, today = [f for f in case.flags if f.startswith("ageing_lost_product")]
    key, tonnes, eur, over, product = flag.split(":")
    assert (key, over, product) == ("ageing_lost_product", "hours", "nh3")
    # Only hour 3 has solar below the delivery with nothing to spare.
    lost_mwh = 0.5 * 2 * HALF
    assert float(tonnes) == pytest.approx(lost_mwh / 0.005, abs=0.06)
    assert float(eur) == pytest.approx(lost_mwh * 500.0, abs=0.06)
    assert today == flag.replace("ageing_lost_product:", "ageing_lost_product_today:")
