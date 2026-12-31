"""The site ends where a line, transformer or link is not in service (E1-55).

The search for what stands behind the meter walked through every branch, so a load and a plant behind a switched-off
feeder, or one that is built later, counted as the site's.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from services.commercial import lp_bindings as lp
from services.commercial import preflight
from services.commercial.participants import meter_sides
from services.results.billing import exported_under_contract, settlement_lines
from services.results.cfe_converters import converters_per_period
from services.results.cfe_score import compute_cfe_score, definition
from services.results import battery_fade, finance_case
from services.results.finance_case import _site_generation, network_rules
from services.results.value_flows import _export_split
from services.solver import cfe_constraint, dc_curtailment, solve_rules
from services.solver_service import SolverConfig
from tests import test_finance_case_adapter as adapter
from tests.test_cfe_constraint import COMMERCIAL, HOURS, LOAD_MW, PV_PU, _site, _solve

FAR_MW = 40.0
F = 0.3
PARSED = lp._parse(COMMERCIAL)
PLAIN = SolverConfig(commercial=COMMERCIAL)


def _with_far(kind: str = "Link", *, staged: bool = False, **feeder):
    """The site, and behind a feeder a bus with a load, a gas unit that can carry it, and a solar plant."""
    n = _site()
    n.add("Bus", "far", carrier="AC")
    pu = pd.Series(PV_PU, index=n.snapshots)
    n.add("Load", "far_load", bus="far", p_set=FAR_MW)
    n.add(
        "Generator",
        "far_gas",
        bus="far",
        carrier="gas",
        p_nom=100.0,
        marginal_cost=45.0,
    )
    n.add("Generator", "far_pv", bus="far", carrier="solar", p_nom=30.0, p_max_pu=pu)
    if kind == "Link":
        feeder = {"p_nom": 200.0, "p_min_pu": -1.0, **feeder}
    else:
        feeder = {"s_nom": 200.0, "x": 0.1, "r": 0.001, **feeder}
    if staged:
        n.set_investment_periods([2030, 2035])
    n.add(kind, "feeder", bus0="site", bus1="far", **feeder)
    return n


def _staged():
    return _with_far(staged=True, build_year=2035, lifetime=30.0)


@pytest.mark.parametrize("kind", ["Link", "Line", "Transformer"])
def test_a_branch_that_is_off_ends_the_site(kind):
    n = _with_far(kind, active=False)
    n.add("Link", "second", bus0="grid", bus1="site", p_nom=10.0, active=False)
    assert lp._meter_sides(n, PARSED) == ({"site"}, set())
    assert lp.meter_bypass_buses(n, PARSED) == []
    assert lp.site_generators(n, PARSED) == ["pv", "gas"]
    assert meter_sides(n, PARSED).site == {"site"}

    n.c[kind].static.loc["feeder", "active"] = True
    n.links.loc["second", "active"] = True
    assert lp._meter_sides(n, PARSED) == ({"site", "far"}, {"grid"})
    assert lp.site_generators(n, PARSED) == ["pv", "gas", "far_gas", "far_pv"]


def test_the_target_buys_nothing_for_what_a_switched_off_feeder_leads_to():
    alone, off = _site(), _with_far(active=False)
    for n in (alone, off):
        status, _, log = _solve(n, min_cfe_share=F)
        assert status == "ok", log
        got = compute_cfe_score(n, PLAIN)["per_period"]["_"]
        assert got["score"] == pytest.approx(F, abs=1e-6)
        assert got["load_mwh"] == pytest.approx(HOURS * LOAD_MW)
    assert off.generators.at["pv", "p_nom_opt"] == pytest.approx(
        alone.generators.at["pv", "p_nom_opt"], rel=1e-6
    )


def test_a_load_that_is_off_is_no_load_of_the_site():
    alone, off = _site(), _site()
    off.add("Load", "idle", bus="site", p_set=50.0, active=False)
    for n in (alone, off):
        status, _, log = _solve(n, min_cfe_share=F)
        assert status == "ok", log
        score = compute_cfe_score(n, PLAIN)["per_period"]["_"]
        assert score["score"] == pytest.approx(F, abs=1e-6)
    assert off.generators.at["pv", "p_nom_opt"] == pytest.approx(
        alone.generators.at["pv", "p_nom_opt"], rel=1e-6
    )


def test_a_feeder_joins_its_buses_from_the_period_it_is_built_in():
    n = _staged()
    assert lp.sites(n, PARSED) == {2030: {"site"}, 2035: {"site", "far"}}
    assert lp.site_generators(n, PARSED, 2030) == ["pv", "gas"]
    status, _, log = _solve(n, min_cfe_share=F, multi_investment_periods=True)
    assert status == "ok", log

    p, level = n.generators_t.p, n.snapshots.get_level_values(0)
    got = compute_cfe_score(n, PLAIN)["per_period"]
    for year, load, clean in (
        (2030, LOAD_MW, p["pv"]),
        (2035, LOAD_MW + FAR_MW, p["pv"] + p["far_pv"]),
    ):
        by_hand = np.minimum(clean[level == year], load).sum() / (load * HOURS)
        assert got[str(year)]["score"] == pytest.approx(by_hand, abs=1e-6)
    # The target's own count is the reported one: it holds in both, exactly in the tighter one.
    scores = [got["2030"]["score"], got["2035"]["score"]]
    assert min(scores) == pytest.approx(F, abs=1e-6)
    assert _site_generation(
        n, PARSED, None, np.asarray(level == 2030)
    ) == pytest.approx(float(p.loc[2030, ["pv", "gas"]].to_numpy().sum()), rel=1e-6)


def test_a_plant_that_burns_fuel_there_counts_from_that_period_on():
    n = _staged()
    n.add("Bus", "fuel", carrier="gas")
    n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=100.0)
    n.add("Link", "chp", bus0="fuel", bus1="far", p_nom=50.0, efficiency=0.4)
    n.links.loc["chp", "build_year"] = 2030
    made = pd.DataFrame({"chp": -10.0}, index=n.snapshots)
    out = lp.site_link_generation(n, PARSED, lambda k: made)
    assert out["chp"].groupby(level=0).sum().to_dict() == {
        2030: 0.0,
        2035: 10.0 * HOURS,
    }


def _ran():
    """The staged site with a result: 10 MW from the site's and 10 MW from the far solar plant, 6 MW exported."""
    n = _staged()
    n.generators_t.p = pd.DataFrame(
        {"pv": 10.0, "gas": 0.0, "far_gas": 0.0, "far_pv": 10.0}, index=n.snapshots
    )
    return n


def test_the_export_revenue_is_shared_among_the_plants_of_the_period():
    n = _ran()
    paid = {"2030": np.full(HOURS, 6.0), "2035": np.full(HOURS, 6.0)}
    split = _export_split(n, PARSED, None, None, paid, [])
    pv, far = ("Generator", "pv"), ("Generator", "far_pv")
    assert split["2030"]["export_price"] == pytest.approx({pv: 6.0 * HOURS})
    assert split["2035"]["export_price"] == pytest.approx(
        {pv: 3.0 * HOURS, far: 3.0 * HOURS}
    )


def test_a_ppa_on_what_the_site_uses_pays_for_a_plant_from_the_period_it_is_behind_the_meter():
    n = _ran()
    ppa = {
        "type": "ppa",
        "kind": "as_consumed_btm",
        "price": 20.0,
        "tenor_years": 10,
        "buyer": "site",
        "seller": "epc",
    }
    cfg = lp._parse(
        {
            **COMMERCIAL,
            "contracts": [
                {**ppa, "id": "near", "asset_ids": ["pv"]},
                {**ppa, "id": "far", "asset_ids": ["far_pv"]},
                {
                    **ppa,
                    "id": "all",
                    "kind": "pay_as_produced",
                    "asset_ids": ["far_pv"],
                },
            ],
        }
    )
    pq = {
        "intervals": {"loads": None},
        "commercial_meter": {"export_mw": pd.Series(6.0, index=n.snapshots)},
        "result_df": lambda n, frame, attr, _stage: getattr(n, frame).get(attr),
    }
    lines, flags = settlement_lines(n, cfg, pq)
    assert flags == []
    got = {(x.contract_id, x.period): x.quantity_mwh for x in lines}
    assert got == pytest.approx(
        {
            ("near", 2030): 4.0 * HOURS,
            ("far", 2030): 0.0,
            ("all", 2030): 10.0 * HOURS,
            ("near", 2035): 7.0 * HOURS,
            ("far", 2035): 7.0 * HOURS,
            ("all", 2035): 10.0 * HOURS,
        }
    )


@pytest.mark.parametrize(
    "network, moved",
    [
        (lambda: _with_far(), False),
        (lambda: _with_far(active=False), True),
        (_staged, True),
        (lambda: _with_far(staged=True, build_year=2030, lifetime=30.0), False),
        (_site, False),
    ],
    ids=["in service", "off", "built later", "built at once", "no feeder"],
)
def test_only_where_the_boundary_moved_a_result_reads_out_of_date(network, moved):
    n = network()
    cfg = SolverConfig(
        commercial=COMMERCIAL, min_cfe_share=F, multi_investment_periods=True
    )
    assert ("site_boundary" in solve_rules.touching(n, cfg)) is moved
    assert "site_boundary" not in solve_rules.touching(
        n, PLAIN
    )  # no target: the plan is as before
    assert ("site_boundary" in network_rules(n, COMMERCIAL, {})) is moved


def test_a_switched_off_load_behind_the_meter_marks_a_plan_with_a_target():
    n = _site()
    n.add("Load", "idle", bus="site", p_set=50.0, active=False)
    cfg = SolverConfig(commercial=COMMERCIAL, min_cfe_share=F)
    assert "site_boundary" in solve_rules.touching(n, cfg)


@pytest.mark.parametrize(
    "carrier, plant, moved",
    [
        ("AC", None, False),
        ("AC", ("fuel", "far"), True),
        ("AC", ("fuel", "site"), False),
        ("heat", ("fuel", "far"), False),
        ("heat", ("grid", "far"), True),
    ],
    ids=[
        "nothing there",
        "plant there",
        "plant at the site",
        "boiler",
        "heat pump from the grid",
    ],
)
def test_a_plant_that_burns_fuel_behind_the_feeder_moves_the_boundary_too(
    carrier, plant, moved
):
    n = _site()
    n.add("Carrier", "heat")
    n.add("Bus", "far", carrier=carrier)
    n.add("Bus", "fuel", carrier="gas")
    n.add("Link", "feeder", bus0="site", bus1="far", p_nom=200.0, active=False)
    if plant:
        n.add("Link", "plant", bus0=plant[0], bus1=plant[1], p_nom=50.0)
    assert lp.boundary_moved(n, PARSED) is moved


def test_a_plant_whose_fuel_is_partly_made_from_electricity_is_unknown_only_where_it_delivers_to_the_site():
    n = _staged()
    n.add("Bus", "fuel", carrier="gas")
    n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=100.0)
    n.add("Link", "electrolyser", bus0="far", bus1="fuel", p_nom=10.0)
    n.add("Link", "chp", bus0="fuel", bus1="far", p_nom=50.0, efficiency=0.4)
    made = pd.DataFrame({"chp": 0.0}, index=n.snapshots)
    made.loc[[(2030, n.snapshots[0][1]), (2035, n.snapshots[0][1])], "chp"] = -10.0
    out = lp.site_link_generation(n, PARSED, lambda k: made)["chp"]
    assert out.loc[2030].eq(0.0).all()
    assert out.loc[2035].isna().tolist() == [True] + [False] * (HOURS - 1)


def _never_joined():
    """A feeder to "mid" in 2030 only, and one from there to "far" from 2035 on: "far" is never the site's."""
    n = _staged()
    n.add("Bus", "mid", carrier="AC")
    n.links.loc["feeder", "bus0"] = "mid"
    n.add(
        "Link",
        "first",
        bus0="site",
        bus1="mid",
        p_nom=200.0,
        p_min_pu=-1.0,
        build_year=2030,
        lifetime=5.0,
    )
    return n


def test_a_bus_that_only_feeders_of_different_periods_would_reach_is_never_the_sites():
    alone, n = _site(), _never_joined()
    n.add("Bus", "fuel", carrier="gas")
    n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=100.0)
    n.add("Link", "chp", bus0="fuel", bus1="far", p_nom=50.0, efficiency=0.4)
    alone.set_investment_periods([2030, 2035])
    assert lp.sites(n, PARSED) == {2030: {"site", "mid"}, 2035: {"site"}}
    assert lp._meter_sides(n, PARSED) == ({"site", "mid"}, set())
    assert meter_sides(n, PARSED).site == {"site", "mid"}
    assert lp.site_generators(n, PARSED) == ["pv", "gas"]
    assert lp.site_generating_ports(n, PARSED) == {}
    for net in (alone, n):
        status, _, log = _solve(net, min_cfe_share=F, multi_investment_periods=True)
        assert status == "ok", log
    got = compute_cfe_score(n, PLAIN)["per_period"]
    assert [got[y]["load_mwh"] for y in ("2030", "2035")] == [HOURS * LOAD_MW] * 2
    assert n.generators.at["pv", "p_nom_opt"] == pytest.approx(
        alone.generators.at["pv", "p_nom_opt"], rel=1e-6
    )


def test_a_connection_past_the_meter_in_one_period_is_named():
    n = _staged()
    n.add(
        "Link",
        "second",
        bus0="grid",
        bus1="far",
        p_nom=10.0,
        build_year=2030,
        lifetime=5.0,
    )
    assert lp.meter_bypass_buses(n, PARSED) == []
    n.links.loc["second", "lifetime"] = 30.0
    assert lp.meter_bypass_buses(n, PARSED) == ["grid"]
    assert "far" in meter_sides(n, PARSED).bypass


def test_a_ppa_on_what_the_site_uses_is_zero_in_a_period_without_a_plant_there():
    n = _ran()
    n.remove("Generator", ["pv", "gas"])
    cfg = lp._parse(
        {
            **COMMERCIAL,
            "contracts": [
                {
                    "type": "ppa",
                    "kind": "as_consumed_btm",
                    "id": "far",
                    "price": 20.0,
                    "tenor_years": 10,
                    "buyer": "site",
                    "seller": "epc",
                    "asset_ids": ["far_pv"],
                }
            ],
        }
    )
    pq = {
        "intervals": {"loads": None},
        "commercial_meter": {"export_mw": pd.Series(6.0, index=n.snapshots)},
        "result_df": lambda n, frame, attr, _stage: getattr(n, frame).get(attr),
    }
    lines, flags = settlement_lines(n, cfg, pq)
    assert flags == []
    got = {x.period: (x.quantity_mwh, x.amount, x.flags) for x in lines}
    assert got[2030] == (0.0, 0.0, [])
    assert got[2035][0] == pytest.approx(4.0 * HOURS)


def test_the_target_counts_a_plant_only_from_the_period_it_is_behind_the_meter():
    """Without its load the far bus only helps: the first period then sizes the site's own solar plant."""
    alone, n = _site(), _staged()
    n.loads.loc["far_load", "active"] = False
    alone.set_investment_periods([2030, 2035])
    for net in (alone, n):
        status, _, log = _solve(net, min_cfe_share=F, multi_investment_periods=True)
        assert status == "ok", log
    assert compute_cfe_score(n, PLAIN)["per_period"]["2030"]["score"] == pytest.approx(
        F, abs=1e-6
    )
    assert n.generators.at["pv", "p_nom_opt"] == pytest.approx(
        alone.generators.at["pv", "p_nom_opt"], rel=1e-6
    )


def test_a_solve_of_one_period_reads_the_hours_of_that_period():
    n = _staged()
    d = definition(n, PARSED)
    for year, load in ((2030, LOAD_MW), (2035, LOAD_MW + FAR_MW)):
        own = n.snapshots[n.snapshots.get_level_values(0) == year]
        assert cfe_constraint._load_mw(n, d, own).tolist() == [load] * HOURS
        assert np.all(cfe_constraint._at(n, d, "far_pv", own)) == (year == 2035)


def test_the_most_the_supply_could_match_counts_what_is_there_in_the_period():
    n = _staged()
    n.generators.loc["pv", "p_nom_max"] = 50.0
    n.add(
        "Generator",
        "idle_pv",
        bus="site",
        carrier="solar",
        p_nom=20.0,
        active=False,
        p_max_pu=n.generators_t.p_max_pu["pv"],
    )
    cfg = SolverConfig(commercial=COMMERCIAL, min_cfe_share=F)
    sun = sum(PV_PU)
    assert cfe_constraint.max_matched_mwh(n, cfg) == pytest.approx(
        {2030: 50.0 * sun, 2035: 80.0 * sun}
    )


def test_what_was_curtailed_comes_off_only_where_the_load_is_the_sites(monkeypatch):
    n = _staged()
    load, unit = dc_curtailment.COOLING_LOAD, dc_curtailment.GENERATOR
    n.add("Load", load, bus="far", p_set=20.0)
    n.add("Generator", unit, bus="far", p_nom=20.0)
    cut = pd.Series(5.0, index=n.snapshots)
    monkeypatch.setattr(
        dc_curtailment, "curtailed_by_load", lambda _n: ({load: cut}, [])
    )
    hours = definition(n, PARSED).hours
    assert hours[unit].tolist() == [False] * HOURS + [True] * HOURS
    n.generators_t.p = pd.DataFrame(0.0, index=n.snapshots, columns=n.generators.index)
    got = compute_cfe_score(n, PLAIN)["per_period"]
    assert got["2030"]["load_mwh"] == pytest.approx(HOURS * LOAD_MW)
    assert got["2035"]["load_mwh"] == pytest.approx(HOURS * (LOAD_MW + FAR_MW + 15.0))


@pytest.mark.parametrize("unknown", [2030, 2035])
def test_an_unknown_load_counts_only_where_the_load_is_the_sites(unknown):
    n = _staged()
    served = pd.DataFrame({"site_load": LOAD_MW, "far_load": FAR_MW}, index=n.snapshots)
    served.loc[(unknown, n.snapshots[0][1]), "far_load"] = np.nan
    n.loads_t.p = served
    n.generators_t.p = pd.DataFrame(10.0, index=n.snapshots, columns=n.generators.index)
    out = compute_cfe_score(n, PLAIN)
    assert out["per_period"]["2030"]["score"] is not None
    assert (out["per_period"]["2035"]["score"] is None) == (unknown == 2035)
    assert ("load_not_established:far_load" in out["flags"]) == (unknown == 2035)


def test_what_a_converter_draws_counts_only_where_it_is_behind_the_meter():
    n = _staged()
    n.add("Carrier", "H2")
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "h2_load", bus="h2", p_set=1.0)
    n.add("Link", "electrolyser", bus0="far", bus1="h2", p_nom=50.0, efficiency=0.7)
    drawn = converters_per_period(n, PARSED, lp.sites(n, PARSED)).electric
    assert drawn["electrolyser"].tolist() == [0.0] * HOURS + [1.0] * HOURS


@pytest.mark.parametrize("kind", ["Link", "Line", "Transformer"])
def test_power_does_not_come_back_through_a_branch_that_is_off(kind):
    n = _with_far(kind)
    site = {"site", "far"}
    assert preflight._returning_buses(n, PARSED, site) == site
    n.add("Bus", "store", carrier="battery")
    n.add(kind, "bay", bus0="far", bus1="store", **_two_way(kind))
    site.add("store")
    assert preflight._returning_buses(n, PARSED, site) == site
    n.c[kind].static.loc["bay", "active"] = False
    assert preflight._returning_buses(n, PARSED, site) == {"site", "far"}


def _two_way(kind):
    return (
        {"p_nom": 10.0, "p_min_pu": -1.0}
        if kind == "Link"
        else {"s_nom": 10.0, "x": 0.1}
    )


def test_a_charger_and_a_discharger_of_different_periods_bring_no_power_back():
    n = _staged()
    n.add("Carrier", "battery")
    n.add("Bus", "cell", carrier="battery")
    n.add(
        "Link", "in", bus0="site", bus1="cell", p_nom=5.0, build_year=2030, lifetime=5
    )
    n.add("Link", "out", bus0="cell", bus1="site", p_nom=5.0, build_year=2035)
    back = [
        preflight._returning_buses(n, PARSED, site, year)
        for year, site in lp.sites(n, PARSED).items()
    ]
    assert back == [{"site"}, {"site", "far"}]


@pytest.mark.parametrize(
    "network, periods",
    [
        (lambda: _with_far(active=False), [None]),
        (lambda: _with_far(staged=True, active=False), [2030, 2035]),
        (_never_joined, [2030, 2035]),
    ],
    ids=["off", "off in every period", "never joined"],
)
def test_a_ppa_on_what_the_site_uses_pays_nothing_for_a_plant_never_behind_the_meter(
    network, periods
):
    n = network()
    n.generators_t.p = pd.DataFrame(10.0, index=n.snapshots, columns=n.generators.index)
    n.remove("Generator", ["pv", "gas"])
    ppa = {
        "type": "ppa",
        "kind": "as_consumed_btm",
        "id": "far",
        "price": 20.0,
        "tenor_years": 10,
        "buyer": "site",
        "seller": "epc",
        "asset_ids": ["far_pv"],
    }
    pq = {
        "intervals": {"loads": None},
        "commercial_meter": {"export_mw": pd.Series(6.0, index=n.snapshots)},
        "result_df": lambda n, frame, attr, _stage: getattr(n, frame).get(attr),
    }
    lines, _ = settlement_lines(n, lp._parse({**COMMERCIAL, "contracts": [ppa]}), pq)
    assert [(x.period, x.quantity_mwh, x.amount) for x in lines] == [
        (p, 0.0, 0.0) for p in periods
    ]


# ── the investment case ──────────────────────────────────────────────────────


def _row(**tie):
    """The site, a and b in a row of lines, a battery at b and a link from the grid to b."""
    n = _site()
    for bus in ("a", "b"):
        n.add("Bus", bus, carrier="AC")
    n.add("Line", "one", bus0="site", bus1="a", x=0.1, s_nom=50.0)
    n.add("Line", "two", bus0="a", bus1="b", x=0.1, s_nom=50.0)
    n.add("StorageUnit", "battery", bus="b", p_nom=5.0)
    n.add("Link", "tie", bus0="grid", bus1="b", p_nom=10.0, **tie)
    return n


def _second_supply(**feeder):
    """A priced supply behind a link on the grid's side of the meter."""
    n = _site()
    n.add("Bus", "plant", carrier="AC")
    n.add("Generator", "supply2", bus="plant", p_nom=50.0, marginal_cost=70.0)
    n.add("Link", "far_side", bus0="plant", bus1="grid", p_nom=50.0, **feeder)
    return n


@pytest.mark.parametrize("network", [_row, _second_supply])
def test_a_stored_case_reads_out_of_date_where_a_bus_changes_its_side(network):
    assert "site_boundary" not in network_rules(network(), COMMERCIAL, {})
    off = network(active=False)
    assert not lp.boundary_moved(off, PARSED)
    assert network_rules(off, COMMERCIAL, {})["site_boundary"] == 1


def test_a_switched_off_branch_to_an_empty_bus_leaves_a_stored_case():
    n = _site()
    n.add("Bus", "empty", carrier="AC")
    n.add("Link", "spur", bus0="site", bus1="empty", p_nom=5.0, active=False)
    assert "site_boundary" not in network_rules(n, COMMERCIAL, {})


def test_the_commodity_price_waits_where_the_supply_changes_between_the_periods():
    n = _second_supply(build_year=2035, lifetime=30.0)
    n.generators.loc["supply2", "marginal_cost"] = 50.0  # the grid's own price
    n.set_investment_periods([2030, 2035])
    gens, why = finance_case._supply(n, finance_case._stages(n, PARSED))
    assert sorted(gens) == ["grid_supply", "supply2"]
    assert why == "supply_changes_between_periods"
    n.links.loc["far_side", "build_year"] = 2030
    gens, why = finance_case._supply(n, finance_case._stages(n, PARSED))
    assert (sorted(gens), why) == (["grid_supply", "supply2"], None)


def test_a_lossy_feeder_refuses_the_comparison_only_where_it_feeds_a_load():
    n = _staged()
    n.links.loc["feeder", ["p_min_pu", "efficiency"]] = [0.0, 0.9]
    loads = {"site", "far"}
    assert not finance_case._lossy_poc(n, PARSED, loads, 2030)
    assert finance_case._lossy_poc(n, PARSED, loads, 2035)


def _with_building(joined: str | None, at: str):
    """The two-period edge site and a 0.5 MW building with a heat pump: on its own grid connection until 2040 and on the site's
    feeder from then on ("later"), behind that feeder in both periods ("always"), or not there (None)."""
    n = adapter._network(multi=True)
    if joined is None:
        return n
    n.add("Bus", "building", carrier="AC")
    n.add("Load", "building_load", bus="building", p_set=0.5)
    n.add("Carrier", "heat")
    n.add("Bus", "heat", carrier="heat")
    n.add("Load", "heat_load", bus="heat", p_set=0.6)
    n.add("Link", "heat_pump", bus0="building", bus1="heat", p_nom=1.0, efficiency=3.0)
    year = 2040 if joined == "later" else 2030
    n.add(
        "Link",
        "feeder",
        bus0=at,
        bus1="building",
        p_nom=5.0,
        p_min_pu=-1.0,
        build_year=year,
    )
    if joined == "later":
        n.add(
            "Link",
            "own",
            bus0="grid",
            bus1="building",
            p_nom=5.0,
            build_year=2030,
            lifetime=10.0,
        )
    return n


def _comparison(n):
    """{period: {line: amount}} of the bill of the comparison site, and the flags."""
    solved, cfg = adapter._solve(n, adapter._commercial(adapter.OWNED), multi=True)
    case = adapter._case(solved, cfg, adapter._fin(annualise=True))
    bills = {
        t.first_year: {
            k: line.amount
            for k, line in adapter._lines(t).items()
            if k.startswith("bill:")
        }
        for t in case.counterfactual
    }
    return bills, case.flags


@pytest.mark.live_solve
@pytest.mark.parametrize("at", ["poc", "site"])
def test_the_comparison_bill_has_a_building_from_the_period_it_is_behind_the_meter(
    reset_backend, at
):
    without, _ = _comparison(_with_building(None, at))
    always, _ = _comparison(_with_building("always", at))
    got, flags = _comparison(_with_building("later", at))
    assert got[2030] == pytest.approx(without[2030])
    assert got[2040] == pytest.approx(always[2040])
    # 0.5 MW and 0.6 / 3 MW for the heat pump, at the energy price of 150, the levy of 20 and 108,000 per MW
    more = {k: got[2040][k] - without[2040][k] for k in without[2040]}
    assert more["bill:energy"] == pytest.approx(-0.7 * 8760 * 150)
    assert more["bill:levy"] == pytest.approx(-0.7 * 8760 * 20)
    assert more["bill:demand"] == pytest.approx(-0.7 * 108_000)
    assert not [f for f in flags if f.startswith("counterfactual_not_established")]


@pytest.mark.live_solve
def test_the_site_of_today_sheds_and_buys_only_for_what_is_behind_the_meter(
    reset_backend,
):
    """The comparison as the site stands today: 1 MW less for the building and its heat in every hour counts in
    2040 alone, the period they are the site's."""
    price, lhv = 5.0, 33.33
    bought = {
        "load": "heat_load",
        "price_eur_per_kg": price,
        "lhv_kwh_per_kg": lhv,
        "co2_t_per_kg": 0.0,
        "source": "test",
    }
    commercial = adapter._commercial(adapter.OWNED, reference_purchases=[bought])
    n, cfg = adapter._solve(
        _with_building("later", "site"), commercial, multi=True, voll=1000.0
    )

    def lost(mw):
        names = ["building_load", "heat_load"]
        return {"lost_load_t": pd.DataFrame(mw, index=n.snapshots, columns=names)}

    today = SimpleNamespace(
        network=n,
        lost_load=lost(1.0),
        digest="today",
        plan=SimpleNamespace(flags=(), removed=(), kept=(), fixed=()),
    )
    case = adapter._case(
        n, cfg, adapter._fin(annualise=True), lost_load=lost(0.0), baseline=today
    )
    got = {t.first_year: adapter._lines(t) for t in case.counterfactual}
    shed, purchase = (
        "counterfactual:shed_at_voll",
        "counterfactual:purchase:heat_load",
    )
    assert not {shed, purchase} & {k for k, x in got[2030].items() if x.amount}
    assert got[2040][shed].amount == pytest.approx(-1000.0 * 8760.0, rel=1e-6)
    assert got[2040][purchase].amount == pytest.approx(
        -8760.0 * 1000.0 / lhv * price, rel=1e-6
    )


@pytest.mark.live_solve
def test_the_comparison_buys_the_heat_of_the_owners_heat_pump_only_from_that_period_on(
    reset_backend,
):
    pump = {"component": "Link", "asset_id": "heat_pump", "owner": "site"}
    bought = {
        "load": "heat_load",
        "price_eur_per_kg": 5.0,
        "lhv_kwh_per_kg": 33.33,
        "co2_t_per_kg": 0.0,
        "source": "test",
    }
    owned = adapter.OWNED | {"asset_owners": [*adapter.OWNED["asset_owners"], pump]}
    commercial = adapter._commercial(owned, reference_purchases=[bought])
    n, cfg = adapter._solve(_with_building("later", "site"), commercial, multi=True)
    started = dict.fromkeys(("pv", "bess", "heat_pump"), adapter.COD)
    fin = adapter._fin(annualise=True, cod_by_asset=started)
    case = adapter._case(n, cfg, fin)
    paid = {
        t.first_year: {k: x.amount for k, x in adapter._lines(t).items()}
        for t in case.counterfactual
    }
    purchase = "counterfactual:purchase:heat_load"
    assert not paid[2030].get(purchase)
    assert paid[2040][purchase] == pytest.approx(-0.6 * 8760.0 * 1000.0 / 33.33 * 5.0)


@pytest.mark.live_solve
def test_a_battery_shares_the_import_only_with_those_behind_the_meter(reset_backend):
    n = _with_building("later", "site")
    n.add(
        "StorageUnit", "second", bus="building", p_nom=5.0, max_hours=2.0, active=True
    )
    n, cfg = adapter._solve(n, adapter._commercial(adapter.OWNED), multi=True)

    def paid(charge):
        n.storage_units_t.p_store["second"] = charge
        case = adapter._case(n, cfg, adapter._fin(annualise=True))
        return {
            t.first_year: t.storage["bess"].charge_import_cost for t in case.templates
        }

    alone, beside = paid(0.0), paid(500.0)
    assert alone[2030] > 0.0 and beside[2030] == pytest.approx(alone[2030])
    assert beside[2040] < 0.5 * alone[2040]


@pytest.mark.live_solve
def test_what_charged_a_battery_is_open_while_it_is_not_behind_the_meter(reset_backend):
    n = _with_building("later", "site")
    n.storage_units.loc["bess", "bus"] = "building"
    n, cfg = adapter._solve(n, adapter._commercial(adapter.OWNED), multi=True)
    n.storage_units_t.p_store["bess"] = 1.0
    case = adapter._case(n, cfg, adapter._fin(annualise=True))
    first, second = (t.storage["bess"] for t in case.templates)
    assert (first.charge_import_cost, first.charge_surplus_cost) == (None, None)
    assert second.charge_import_cost is not None
    assert "lcos_not_applicable:bess" in case.flags


def test_a_two_way_converter_of_any_period_is_named_once():
    n = _staged()
    n.add("Carrier", "H2")
    n.add("Bus", "h2", carrier="H2")
    for name, bus in (("here", "site"), ("there", "far")):
        n.add("Link", name, bus0=bus, bus1="h2", p_nom=5.0, p_min_pu=-1.0)
    found = converters_per_period(n, PARSED, lp.sites(n, PARSED))
    assert found.reversible == ["here", "there"]


def test_only_the_meter_links_stay_when_they_are_off():
    from services.commercial.participants import in_service_branches

    n = _staged()
    n.add("Line", "imp_line", bus0="grid", bus1="site", active=False)
    n.add("Link", "off", bus0="grid", bus1="site", active=False)
    n.add("Link", "meter", bus0="grid", bus1="site", active=False)
    left = in_service_branches(n, ["meter", "imp_line"])
    assert "meter" in left.links.index and "off" not in left.links.index
    assert "imp_line" not in left.lines.index


def test_a_feeder_that_is_off_in_every_period_moved_the_boundary():
    n = _staged()
    n.links.loc["feeder", ["build_year", "active"]] = [2030, True]
    assert not lp.boundary_moved(n, PARSED)
    n.links.loc["feeder", "active"] = False
    assert n.loads["bus"].isin(["far"]).any()
    assert lp.boundary_moved(n, PARSED)


def test_a_stored_case_with_a_ppa_on_a_plant_away_from_the_meter_reads_out_of_date():
    """The plant stands on the grid side, no branch is off: only what the PPA pays changed."""
    n = _site()
    n.add("Generator", "outside", bus="grid", carrier="solar", p_nom=5.0)

    def rules(kind, plant):
        ppa = {"type": "ppa", "kind": kind, "id": "x", "price": 20.0, "tenor_years": 10}
        ppa |= {"buyer": "site", "seller": "epc", "asset_ids": [plant]}
        return network_rules(n, {**COMMERCIAL, "contracts": [ppa]}, {})

    assert rules("as_consumed_btm", "outside") == {"site_boundary": 1}
    assert rules("as_consumed_btm", "pv") == rules("pay_as_produced", "outside") == {}
    n.generators.loc["outside", "active"] = False
    assert "site_boundary" not in rules("as_consumed_btm", "outside")


def test_a_contract_takes_no_export_revenue_while_its_plant_is_not_behind_the_meter():
    """E5-09: what a contract sells comes off the market revenue only where it can leave by the site's export."""
    n = _ran()
    n.links_t["p0"] = pd.DataFrame({COMMERCIAL["export_link"]: 6.0}, index=n.snapshots)
    ppa = {
        "type": "ppa",
        "kind": "pay_as_produced",
        "price": 20.0,
        "tenor_years": 10,
        "buyer": "town",
        "seller": "site",
        "id": "far",
        "asset_ids": ["far_pv"],
    }
    commercial = {**COMMERCIAL, "contracts": [ppa]}
    parsed = lp._parse(commercial)
    amounts, unmatched = exported_under_contract(
        n,
        SolverConfig(commercial=commercial),
        contracts=parsed.contracts,
        price=np.full(len(n.snapshots), 50.0),
        result_df=lambda n, frame, attr, _stage: getattr(n, frame).get(attr),
        years=[2030],
        in_force=lambda c, y: True,
        outside=set(),
        sellers={"far": ("site", np.ones(len(n.snapshots)))},
    )
    assert amounts["far", 2030][2030] == 0.0 and unmatched["far", 2030] == 0.0
    assert amounts["far", 2035][2030] == pytest.approx(6.0 * 50.0 * HOURS)


def test_a_battery_ages_the_sites_cash_only_from_the_period_it_is_behind_the_meter():
    n = _ran()
    n.add("StorageUnit", "bess", bus="far", p_nom=5.0, max_hours=2.0)
    n.links["p_nom_opt"] = n.links["p_nom"]
    others = n.generators.index.difference(n.generators_t.p.columns)
    n.generators_t.p = n.generators_t.p.assign(**dict.fromkeys(others, 6.0))
    ones = pd.DataFrame({"bess": 1.0}, index=n.snapshots)
    n.storage_units_t["p_store"] = ones * 0.0
    n.storage_units_t["p_dispatch"] = n.storage_units_t["p"] = ones
    out = PARSED.export_link
    flows = {**dict.fromkeys(lp.import_links(PARSED), 0.0), out: 6.0}
    n.links_t["p0"] = pd.DataFrame(flows, index=n.snapshots)
    n.links_t["p1"] = -n.links_t["p0"]
    n.links_t["ic_energy_price"] = pd.DataFrame({out: -50.0}, index=n.snapshots)
    n.meta["ic_links"] = {"priced": [out]}
    batteries = [("StorageUnit", "bess")]
    got = battery_fade.without(
        n, PARSED, finance_case._stages(n, PARSED), batteries, battery_fade.live
    )
    assert not isinstance(got, str), got
    assert got.share == {"2030": {"bess": 0.0}, "2035": {"bess": 1.0}}
    left = got.frames["links_t", "p0"][out]
    assert (left.loc[2030] == 6.0).all() and (left.loc[2035] == 5.0).all()


def test_the_assets_without_an_owner_are_read_by_the_branches_in_service(monkeypatch):
    """The list of built assets without an owner takes its sides from the branches in service (`meter_sides`), as the
    rest of the case does, not from every branch."""
    import types

    from services.commercial import participants as P
    from services.results import finance_case as F

    searched = []
    search = P.classify_buses

    def spy(net, commercial):
        searched.append("feeder" in net.links.index)
        return search(net, commercial)

    monkeypatch.setattr(P, "classify_buses", spy)
    n = _with_far("Link", active=False)
    n.generators["capital_cost"] = 10.0
    vf = types.SimpleNamespace(asset_owners=[], externals=[])
    found = F._built_without_owner(n, PARSED, vf)
    assert ("Generator", "gas") in found and ("Generator", "grid_supply") not in found
    assert searched and not any(searched)  # never through the feeder that is off
