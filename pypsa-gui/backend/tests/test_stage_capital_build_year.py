"""E1-26: a stage that limits per period built costs from its build year, and ends with its life.

The solve sizes such an asset as one row per build year and folds them into the asset afterwards.
Every surface that spreads capital over the periods must charge what the solve paid for."""

from __future__ import annotations

import time

import pandas as pd
import pytest

from project_templates.eh_templates import BUILDERS
from services import period_utils
from services.commercial.participants import MeterSides
from services.compare.capacity import _compute_capacity_summary
from services.compare.economics import _compute_economics_summary
from services.cost_totals import horizon_system_cost
from services.results.asset_economics import compute_asset_economics
from services.results.cost_breakdown import compute_cost_breakdown
from services.results.objective_decomposition import compute_objective_decomposition
from services.results.statistics import compute_statistics
from services.results.value_flows import _asset_costs
from services.vintage_service import set_bounds_for_asset
from services.solver.periodized_costs import periodized_cost_view
from tests.test_co2_in_the_total import _network, _solve
from tests.test_fom_reconciliation import _live

YEARS = {2030: 5.0, 2035: 3.0}
RATE = 900.0  # EUR/MW/yr


def _staged(
    cls: str = "Generator",
    *,
    size: float = 0.0,
    lifetime: float = float("inf"),
    available: float = 1.0,
    load: float = 8.0,
):
    """2 MW may be built in 2030 and 3 MW in 2035, and both are; `size` MW stand from 2030."""
    n = _network(tuple(YEARS))
    n.loads["p_set"] = load
    kw = {
        "carrier": "Gas",
        "p_nom": size,
        "p_nom_min": size,
        "p_nom_max": 5.0 + size,
        "p_nom_extendable": True,
        "capital_cost": RATE,
        "marginal_cost": 5.0,
        "lifetime": lifetime,
        "build_year": 2030,
    }
    if cls == "Link":
        n.add("Bus", "gas")
        n.add("Generator", "supply", bus="gas", carrier="Gas", p_nom=100.0)
        n.add("Link", "x", bus0="gas", bus1="b", **kw)
    else:
        profile = pd.Series(available, index=n.snapshots) if available != 1.0 else 1.0
        n.add("Generator", "x", bus="b", p_max_pu=profile, **kw)
    bounds = {"2030": {"p_nom_max": 2.0}, "2035": {"p_nom_max": 3.0}}
    set_bounds_for_asset(n, cls, "x", bounds)
    cfg, _, _ = _solve(
        n, voll=0.0, multi_investment_periods=True, investment_periods=list(YEARS)
    )
    stages = n.meta["vintage_results"][cls]["x"]["periods"]
    assert [(s["build_year"], s["p_nom_opt"]) for s in stages] == [
        (2030, 2.0),
        (2035, 3.0),
    ]
    return n, cfg


#: MW in service per period: (class, standing size, lifetime) -> {period: MW}
CASES = {
    "stages": (("Generator", 0.0, float("inf")), {2030: 2.0, 2035: 5.0}),
    "standing_size": (("Generator", 1.0, float("inf")), {2030: 3.0, 2035: 6.0}),
    "first_stage_retires": (("Generator", 1.0, 5.0), {2030: 3.0, 2035: 3.0}),
    "link": (("Link", 0.0, float("inf")), {2030: 2.0, 2035: 5.0}),
}


@pytest.fixture(params=list(CASES))
def case(request):
    (cls, size, lifetime), mw = CASES[request.param]
    n, cfg = _staged(cls, size=size, lifetime=lifetime)
    share = 7.0 * 4 / 8760.0  # the solve charges the hours it models
    capex = {str(p): mw[p] * RATE * share * YEARS[p] for p in YEARS}
    return n, cfg, cls, capex


def test_the_breakdown_is_what_the_solve_paid(case):
    n, cfg, _, capex = case
    cb = compute_cost_breakdown(n, cfg)
    assert {str(r["period"]): r["capex"] for r in cb["by_period"]} == pytest.approx(
        capex, abs=1e-3
    )
    dec = compute_objective_decomposition(n, cb, cfg)
    assert dec["residual_gap_eur"] == pytest.approx(0.0, abs=1e-3)
    assert horizon_system_cost(n, cfg) == pytest.approx(cb["total"], abs=1e-3)


def test_every_other_surface_agrees(case):
    n, cfg, cls, capex = case
    total = sum(capex.values())
    econ = _compute_economics_summary(
        n, list(YEARS), True, True, prices_from_state=False, cfg=cfg
    )
    booked = econ.by_carrier["gas"].capex_meur
    assert {p: v * 1e6 for p, v in booked.by_period.items()} == pytest.approx(
        capex, abs=1e-3
    )
    cap = _compute_capacity_summary(n, list(YEARS), True, True, cfg=cfg)
    assert cap.capex_meur_by_carrier["gas"].total * 1e6 == pytest.approx(total, abs=1.0)
    if cls == "Link":
        unit = next(r for r in econ.per_asset_lcoh if r.name == "x")
        assert unit.capex_meur.total * 1e6 == pytest.approx(total, abs=1e-3)
    rows = compute_asset_economics(n, cfg, result_df=_live)
    x = next(r for r in rows[f"{cls.lower()}s"] if r["name"] == "x")
    assert x["fixed_cost_eur"] == pytest.approx(total, abs=1e-2)


def test_the_ledger_books_a_stage_on_its_asset(case):
    n, cfg, cls, capex = case
    sides = MeterSides(
        site=set(), grid=set(n.buses.index), bypass=set(), meter_links=set()
    )
    rows = [a for a in _asset_costs(n, cfg, None, sides) if a.component == cls]
    assert "x" in {a.name for a in rows} and all("built" not in a.name for a in rows)
    x = next(a for a in rows if a.name == "x")
    assert {p: v * YEARS[int(p)] for p, v in x.capex.items()} == pytest.approx(
        capex, abs=1e-3
    )


@pytest.mark.parametrize("available", [1.0, 0.6])
@pytest.mark.parametrize("ran", [None, 0.5])
def test_the_statistics_table_counts_what_stands(available, ran):
    """Size, capital and what could have run move to the build year; the results stay."""
    n, cfg = _staged(size=1.0, available=available)
    if ran is not None:  # x held back, g in its place
        n.generators_t.p["x"], n.generators_t.p["g"] = ran, 8.0 - ran
    with periodized_cost_view(n, cfg) as view:
        plain = view.statistics()
    gas = next(r for r in compute_statistics(n, cfg) if r["level_1"] == "Gas")
    assert [gas[f"Optimal Capacity | {p}"] for p in YEARS] == [13.0, 16.0]
    # g's 10 MW and x's 3 or 6 MW could run, and 8 MW did, for 4 hours of weight 7
    left = [(10.0 + mw * available - 8.0) * 28.0 for mw in (3.0, 6.0)]
    assert [gas[f"Curtailment | {p}"] for p in YEARS] == pytest.approx(left)
    for same in ("Supply", "Operational Expenditure", "Revenue", "Installed Capacity"):
        for p in YEARS:
            assert gas[f"{same} | {p}"] == pytest.approx(
                plain.loc[("Generator", "Gas"), (same, p)]
            )


@pytest.mark.parametrize("life", [20.0, 5.0])
def test_the_breakdown_is_that_of_one_plant_per_stage(life):
    """The same system written out: every figure of the breakdown is the same, the upfront capital
    and the expansion too. A stage with a shorter life costs less per year, not less to buy."""
    n, cfg = _staged(size=6.0, lifetime=20.0, load=14.0)
    n.meta["vintage_results"]["Generator"]["x"]["periods"][0]["lifetime"] = life
    n.generators.loc["g", "overnight_cost"] = (
        0.0  # one unknown cost hides the whole class
    )
    n.model.solver_model = None  # a solved network can only be copied without it
    twin = n.copy()
    twin.meta.pop("vintage_results")
    row = {"bus": "b", "carrier": "Gas", "capital_cost": RATE, "p_nom_extendable": True}
    for year, mw, years in ((2030, 2.0, life), (2035, 3.0, 20.0)):
        twin.add(
            "Generator",
            f"x{year}",
            build_year=year,
            lifetime=years,
            p_nom_max=mw,
            **row,
        )
        twin.generators.loc[f"x{year}", "p_nom_opt"] = mw
    twin.generators.loc["x", "p_nom_opt"] = 6.0
    ours, theirs = compute_cost_breakdown(n, cfg), compute_cost_breakdown(twin, cfg)
    twin.generators.loc["x2030", "lifetime"] = 20.0
    upfront = compute_cost_breakdown(twin, cfg)
    theirs |= {k: upfront[k] for k in ("capex_lifetime", "capex_expansion_lifetime")}
    money = [k for k, v in theirs.items() if isinstance(v, float)]
    assert {
        "capex",
        "capex_expansion",
        "capex_lifetime",
        "capex_expansion_lifetime",
    } <= set(money)
    assert {k: ours[k] for k in money} == pytest.approx({k: theirs[k] for k in money})
    with periodized_cost_view(n, cfg, stages=True) as view:  # and not a second time
        years = period_utils.active_period_years(view, "Generator")
    assert years.loc["x"].tolist() == list(YEARS.values())


def test_the_solved_network_keeps_its_rows():
    n, cfg = _staged()
    before = n.generators.copy()
    compute_statistics(n, cfg)
    compute_cost_breakdown(n, cfg)
    assert n.generators.equals(before) and "vintage_results" in n.meta


def test_what_is_no_stage_is_not_read_as_one():
    n, _ = _staged()
    entry = n.meta["vintage_results"]["Generator"]["x"]
    entry["periods"].append({**entry["periods"][0], "p_nom_opt": 0.0})  # a period it built nothing
    assert len(period_utils.stages_of(n, "Generator", "x")) == 2
    entry["source"] = "myopic"  # when a myopic run chose the size
    assert period_utils.stages_of(n, "Generator", "x") == []
    del entry["source"]
    n.generators.loc["x", "p_nom_opt"] = 4.0  # resized since the solve that built the stages
    assert period_utils.stages_of(n, "Generator", "x") == []
    n.meta["vintage_results"]["Generator"]["gone"] = entry  # its asset was deleted since
    assert period_utils.stages_of(n, "Generator", "gone") == []


@pytest.mark.live_solve
@pytest.mark.parametrize("template", sorted(BUILDERS))
def test_every_templates_total_is_its_objective(client, session_ctx, template):
    """What the solve paid and what the page says it costs, for each hub template as it ships."""
    name = "Total"
    for url in (
        f"/api/projects/from_template/{template}?name={name}",
        f"/api/projects/{name}",
    ):
        assert client.post(url).status_code < 300
    assert client.post("/api/simulation/run").status_code < 300
    end = time.time() + 550
    while (status := client.get("/api/simulation/status").json())["status"] in (
        "running",
        "queued",
    ):
        assert time.time() < end, "the solve did not end"
        time.sleep(0.2)
    assert status["status"] == "completed", status
    dec = client.get("/api/results/objective_decomposition").json()
    assert dec["residual_gap_eur"] == pytest.approx(0.0, abs=1.0)
    cost = client.get("/api/results/cost_breakdown").json()
    assert dec["cost_breakdown_total"] == pytest.approx(cost["total"])
