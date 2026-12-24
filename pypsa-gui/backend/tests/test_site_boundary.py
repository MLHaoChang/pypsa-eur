"""The site ends where a line, transformer or link is not in service (E1-55).

The search for what stands behind the meter walked through every branch, so a load and a plant behind a switched-off
feeder, or one that is built later, counted as the site's.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.commercial import lp_bindings as lp
from services.commercial import preflight
from services.commercial.participants import meter_sides
from services.results.billing import settlement_lines
from services.results.cfe_converters import converters_per_period
from services.results.cfe_score import compute_cfe_score, definition
from services.results.finance_case import _site_generation, network_rules
from services.results.value_flows import _export_split
from services.solver import cfe_constraint, dc_curtailment, solve_rules
from services.solver_service import SolverConfig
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
