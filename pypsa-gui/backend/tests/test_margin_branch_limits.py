"""The reserve margin counts no more of a supply than the branches on its way let through (issue 07).

By hand (GK A on E1-31): a load of 60 MW, a diesel of 50 MW at the site and 70 MW behind a 10 MW cable, 1 % outages
on both. The cable passes 10 MW, so 0.99 x (50 + 10) = 59.4 MW count.
"""

from __future__ import annotations

import queue
from itertools import combinations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.report import reserve_margin_payload
from services.solver.adequacy import ReserveMarginError, reserve_margin_facts
from services.solver.margin_flow import longer_solve_text
from services.solver_service import _wrap_with_reserve_margin
from services.validation_service import _check_reserve_margin
from tests.test_margin_import_cap import _asset, _cfg, _outage, _per
from tests.test_margin_reach import BEHIND, SITE, _firm, _random_site, _site


def _narrow(mw=10.0, *, straight=True):
    n = _site(imports=not straight)
    n.links.at["cable", "p_nom"] = mw
    n.links.at["cable", "p_min_pu"] = -1.0
    if straight:
        n.links.at["cable", "bus1"] = "site"
    return n


@pytest.mark.parametrize("straight", [True, False])
def test_a_narrow_cable_lets_through_what_it_can_carry(straight):
    n = _narrow(straight=straight)
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["firm_fixed_mw"] == pytest.approx(59.4)
    rows = {
        r["name"]: r["firm_mw"] for r in reserve_margin_payload(n, f["stash"])["assets"]
    }
    assert rows == {"diesel": pytest.approx(SITE), "unit": pytest.approx(9.9)}


def test_a_supply_cut_off_with_a_small_load_does_not_cover_the_site():
    n = _narrow(0.0)
    n.add("Load", "beside", bus="far", p_set=1.0)
    assert _firm(n) == pytest.approx(61 * SITE / 60)


def test_a_weak_unit_behind_the_import_lowers_nothing():
    n = _site()
    n.generators.at["unit", "p_nom"] = 40.0
    n.add("Generator", "weak", bus="grid", carrier="gas", p_nom=100.0, p_max_pu=0.2)
    _outage(n, "generators", "weak", 0.01)
    assert _firm(n) == pytest.approx(SITE + 39.6)


def test_a_cable_to_be_sized_counts_with_the_size_the_solve_builds():
    n = _narrow()
    n.links.loc["cable", ["p_nom_extendable", "p_nom_max", "capital_cost"]] = [
        True,
        50.0,
        1000.0,
    ]
    cfg = _cfg(0.1)  # 66 MW
    f = reserve_margin_facts(n, cfg)
    assert _per(f)["max_achievable_mw"] == pytest.approx(SITE + 49.5)
    n.optimize(
        solver_name="highs",
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg),
    )
    assert n.links.at["cable", "p_nom_opt"] == pytest.approx((66 - SITE) / 0.99)
    (period,) = reserve_margin_payload(n, n._reserve_margin_targets)["by_period"]
    assert period["firm_mw"] == pytest.approx(66.0) and period["met"]


def test_a_supply_over_hydrogen_counts_with_the_losses_on_its_way():
    n = _site()
    n.remove("Link", "cable")
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "ely", bus0="far", bus1="h2", p_nom=100.0, efficiency=0.7)
    n.add("Link", "fc", bus0="h2", bus1="grid", p_nom=100.0, efficiency=0.5)
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["firm_fixed_mw"] == pytest.approx(SITE + 70 * 0.35 * 0.99)
    assert _asset(f, "unit")["credit_mw"] == pytest.approx(70 * 0.35 * 0.99)


def test_a_way_back_out_of_the_site_makes_no_endless_loop():
    """Power could leave over the way back and come in again over the import, each time with a lower
    availability. That made thousands of flows of three branches, and the check took 20 seconds."""
    from services.solver.deliverable import Arc, Group, Supply, firm_capacity, program

    group = Group(
        1.0,
        (Supply("up", "grid", 100.0, 0.99),),
        (Arc("poc", "grid", "site", 1.0, 1.0, 0.998), Arc("back", "site", "grid", 1.0)),
        {"site": 30.0},
        {"poc": 40.0, "back": 5.0},
    )
    assert len(program([group]).columns) < 10
    assert firm_capacity([group])["firm_mw"] == pytest.approx(40 * 0.99 * 0.998)


def test_a_supply_without_a_size_limit_behind_a_cable_leaves_the_check_standing():
    """PyPSA's default is no limit; the check must not disappear over it."""
    n = _site(imports=False)
    n.links["p_nom"] = np.inf
    n.add(
        "Generator",
        "new",
        bus="far",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=1.0,
    )
    _outage(n, "generators", "new", 0.02)
    assert _per(reserve_margin_facts(n, _cfg()))["max_achievable_mw"] == np.inf


def test_the_check_and_the_results_name_the_load_that_limits():
    n = _site(0.0)
    n.add("Load", "own", bus="far", p_set=5.0)
    f = reserve_margin_facts(n, _cfg())
    (issue,) = [
        i
        for i in _check_reserve_margin(n, _cfg())
        if i.code == "reserve_margin_unreachable"
    ]
    assert (
        "The load at bus “site” limits it in 24 of the 24 peak hours. At worst 49.5 MW can reach it, "
        "and with the margin it needs 66.0 MW."
        in issue.message
    )
    (row,) = reserve_margin_payload(n, f["stash"])["by_period"]
    assert row["limiting_loads"] == {
        "buses": ["site"],
        "reaches_mw": pytest.approx(49.5),
        "needs_mw": pytest.approx(66.0),
        "hours": 24,
        "uncounted": [],
    }
    n.remove("Load", "own")  # one load: the figure is its own
    f = reserve_margin_facts(n, _cfg())
    assert f["limiting"] == {}


def test_an_import_without_outage_data_is_named():
    n = _site()
    n.links.at["poc", "outage_rate_value"] = np.nan
    n.links.at["poc", "outage_rate_basis"] = ""
    (issue,) = [
        i
        for i in _check_reserve_margin(n, _cfg())
        if i.code == "reserve_margin_import_without_outage_data"
    ]
    assert "always available" in issue.message and "“poc”" in issue.message
    payload = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])
    assert payload["imports_without_data"] == ["poc"]


@pytest.mark.parametrize("site_load", [True, False])
def test_a_load_nothing_feeds_is_told_from_one_the_margin_cannot_judge(site_load):
    n = _site()
    if not site_load:
        n.remove("Load", "site_load")
    n.add("Bus", "alone", carrier="AC")
    n.add("Load", "own", bus="alone", p_set=5.0)

    def said():
        f = reserve_margin_facts(n, _cfg())
        (text,) = [
            i.message
            for i in _check_reserve_margin(n, _cfg())
            if i.code == "reserve_margin_unreachable"
        ]
        (row,) = reserve_margin_payload(n, f["stash"])["by_period"]
        assert row["firm_mw"] == 0.0 and row["limiting_loads"]["buses"] == ["alone"]
        return text, row["limiting_loads"]["uncounted"]

    text, uncounted = said()
    assert "Nothing feeds the load at bus “alone” in 24 of the 24 peak hours." in text
    assert uncounted == []
    # A fuel cell on stored hydrogen feeds it, which the margin doesn't count.
    n.add("Bus", "h2", carrier="H2")
    n.add("Store", "tank", bus="h2", e_nom=100.0)
    n.add("Link", "fuel_cell", bus0="h2", bus1="alone", p_nom=10.0, eh_role="")
    text, uncounted = said()
    assert "feeds the load at bus “alone”: “tank”." in text and "supplied" in text
    assert "Nothing feeds" not in text and uncounted == ["tank"]


def test_a_load_that_is_0_in_all_peak_hours_limits_nothing():
    n = _site()
    n.add("Bus", "alone", carrier="AC")
    n.add("Load", "own", bus="alone")
    n.loads_t.p_set = pd.DataFrame(
        {"site_load": [60.0] * 12 + [30.0] * 12, "own": [0.0] * 12 + [5.0] * 12},
        index=n.snapshots,
    )
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["firm_fixed_mw"] == pytest.approx(SITE + BEHIND)
    assert f["limiting"] == {}


def test_the_rows_add_up_and_stay_the_same_from_run_to_run():
    """Two equal units at different buses share the import: the first in the list counts first."""
    n = _site()
    n.add("Generator", "beside", bus="grid", carrier="gas", p_nom=70.0)
    _outage(n, "generators", "beside", 0.01)
    runs = [reserve_margin_facts(n, _cfg()) for _ in range(3)]
    for f in runs:
        credit = {a["name"]: a["credit_mw"] for a in f["stash"]["assets"]}
        assert credit == {
            "diesel": pytest.approx(SITE),
            "unit": pytest.approx(BEHIND),
            "beside": pytest.approx(0.0, abs=1e-6),
        }
        assert sum(credit.values()) == pytest.approx(_per(f)["firm_fixed_mw"])


def test_a_check_that_would_take_too_long_leaves_the_figure_to_the_solve(monkeypatch):
    n = _narrow()
    monkeypatch.setattr("services.validation_service._MARGIN_CHECK_SECONDS", 0.0)
    codes = {i.code for i in _check_reserve_margin(n, _cfg())}
    assert "reserve_margin_left_to_the_solve" in codes
    assert "reserve_margin_unreachable" not in codes
    # The solve and the results never stop early.
    assert _per(reserve_margin_facts(n, _cfg()))["firm_fixed_mw"] == pytest.approx(59.4)


def _taking_turns():
    """A needs 20 MW in the first half of the peak hours, B in the second. Each sits behind its own 10 MW cable."""
    n = _site(imports=False)
    n.remove("Generator", "diesel")
    n.remove("Load", "site_load")
    n.remove("Link", ["cable", "poc"])
    for name, mw in (("a", [20.0] * 12 + [0.0] * 12), ("b", [0.0] * 12 + [20.0] * 12)):
        n.add("Bus", name, carrier="AC")
        n.add("Link", f"to_{name}", bus0="far", bus1=name, p_nom=10.0, eh_role="")
        n.add("Load", f"load_{name}", bus=name, p_set=pd.Series(mw, index=n.snapshots))
    n.generators.at["unit", "outage_rate_value"] = 0.0
    return n


def test_a_surplus_in_one_hour_does_not_serve_another_load_in_another_hour():
    """GK A's case: 10 MW reach the 20 MW in every hour, though on average each cable carries its load."""
    f = reserve_margin_facts(_taking_turns(), _cfg())
    assert _per(f)["n_peak_hours"] == 24
    assert _per(f)["firm_fixed_mw"] == pytest.approx(10.0)
    assert f["limiting"]["ALL"] == {
        "buses": ["a"],
        "reaches_mw": pytest.approx(10.0),
        "needs_mw": pytest.approx(22.0),
        "hours": 12,
        "uncounted": [],
    }


def test_the_solve_covers_the_loads_hour_by_hour():
    n = _taking_turns()
    n.generators["marginal_cost"] = 1.0
    n.links["p_nom_extendable"] = True
    n.links["capital_cost"] = 1e3
    cfg = _cfg()
    facts = reserve_margin_facts(n, cfg)
    n.optimize(
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg), solver_name="highs"
    )
    assert n.links.p_nom_opt.sum() == pytest.approx(44.0, abs=1e-3)
    (row,) = reserve_margin_payload(n, facts["stash"])["by_period"]
    assert row["firm_mw"] == pytest.approx(22.0, abs=1e-3) and row["met"]


def test_every_hours_loads_are_scaled_to_the_peak():
    """Loads of 100 and 50 MW in two peak hours: the cable has to pass 110 MW, as with 100 MW in both."""
    n = _site(imports=False)
    n.remove("Generator", "diesel")
    n.set_snapshots(n.snapshots[:2])
    n.loads_t.p_set = pd.DataFrame({"site_load": [100.0, 50.0]}, index=n.snapshots)
    n.generators["p_nom"] = 1e3
    n.generators["outage_rate_value"] = 0.0
    n.generators["marginal_cost"] = 1.0
    n.links.loc[["cable", "poc"], "p_nom"] = 1e3
    n.links.at["cable", "p_nom_extendable"] = True
    n.links.at["cable", "capital_cost"] = 1e3
    cfg = _cfg()
    cfg.prm_peak_hours = 2
    assert _per(reserve_margin_facts(n, cfg))["n_peak_hours"] == 2
    n.optimize(
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg), solver_name="highs"
    )
    assert n.links.p_nom_opt["cable"] == pytest.approx(110.0, abs=1e-3)


def test_the_solve_meets_the_margin_on_average_over_the_peak_hours():
    """A's cable stays at 10 MW, so its hours give half the 20 MW. B's has to make up for it: the average of 10
    and what B's hours give must be 22 MW, so B's cable passes 34 MW."""
    n = _taking_turns()
    n.generators["marginal_cost"] = 1.0
    n.add("Generator", "at_a", bus="a", carrier="gas", p_nom=10.0, marginal_cost=9.0)
    n.generators.loc["at_a", ["outage_rate_value", "outage_rate_basis"]] = [
        1.0,
        "EFORd",
    ]
    n.links.at["to_b", "p_nom_extendable"] = True
    n.links.at["to_b", "capital_cost"] = 1e3
    n.optimize(
        extra_functionality=_wrap_with_reserve_margin(n, None, _cfg()),
        solver_name="highs",
    )
    assert n.links.p_nom_opt["to_b"] == pytest.approx(34.0, abs=1e-3)


def test_a_load_that_is_dark_in_one_of_several_hours_takes_away_that_hour():
    n = _taking_turns()
    n.links["p_nom"] = 20.0
    n.links_t.p_max_pu = pd.DataFrame(
        {"to_a": [0.0] * 3 + [1.0] * 21}, index=n.snapshots
    )
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["firm_fixed_mw"] == pytest.approx(20.0 * 21 / 24)
    dark = f["limiting"]["ALL"]
    assert (dark["buses"], dark["reaches_mw"], dark["hours"]) == (["a"], 0.0, 3)
    assert dark["needs_mw"] == pytest.approx(22.0)
    (issue,) = [
        i
        for i in _check_reserve_margin(n, _cfg())
        if i.code == "reserve_margin_unreachable"
    ]
    assert "Nothing feeds the load at bus “a” in 3 of the 24 peak hours." in issue.message


def test_a_solve_with_too_many_flows_is_refused_by_name(monkeypatch):
    n = _narrow()
    n.links.at["cable", "p_nom_extendable"] = True
    monkeypatch.setattr("services.solver.margin_flow.MOST_IN_SOLVE", 3)
    with pytest.raises(ReserveMarginError, match="planned for 3"):
        reserve_margin_facts(n, _cfg())
    (issue,) = [
        i
        for i in _check_reserve_margin(n, _cfg())
        if i.code == "reserve_margin_unreadable"
    ]
    assert "lower number of peak hours" in issue.message
    assert "change what is calculated" in issue.message
    n.links.at["cable", "p_nom_extendable"] = False  # nothing to choose: hour by hour
    assert _per(reserve_margin_facts(n, _cfg()))["firm_fixed_mw"] == pytest.approx(59.4)


def test_the_check_and_the_log_say_how_much_longer_the_solve_takes(monkeypatch):
    n = _taking_turns()
    n.links["p_nom_extendable"] = True
    n.links["capital_cost"] = 1e3
    codes = [i.code for i in _check_reserve_margin(n, _cfg())]
    assert "reserve_margin_longer_solve" not in codes  # below a minute
    monkeypatch.setattr("services.solver.margin_flow._SECONDS_AT_150_000", 1e12)
    (issue,) = [
        i
        for i in _check_reserve_margin(n, _cfg())
        if i.code == "reserve_margin_longer_solve"
    ]
    said = queue.SimpleQueue()
    wrapped = _wrap_with_reserve_margin(n, None, _cfg(), said)
    n.optimize(extra_functionality=wrapped, solver_name="highs")
    lines = [str(said.get()) for _ in range(said.qsize())]
    assert "2 different combinations of loads" in issue.message
    assert any(issue.message in line for line in lines)


def test_the_expected_time_follows_the_measurement():
    assert longer_solve_text([60_000], 200) is None
    assert "roughly 25 min" in longer_solve_text([450_000], 1500)
    assert "roughly 8 h" in longer_solve_text([2_000_000], 6600)


def test_a_ring_of_lines_is_named_because_the_flow_cannot_choose_its_way():
    """By hand: a 10 MW line beside a way of two lines, all with the same impedance. The power flow lets 15 MW
    through, the margin counts 110."""

    def said(n):
        return [
            i.message
            for i in _check_reserve_margin(n, _cfg())
            if i.code == "reserve_margin_ring"
        ]

    n = _site(imports=False)
    n.remove("Link", ["cable", "poc"])
    n.add("Line", "ab", bus0="far", bus1="site", x=0.1, s_nom=10.0)
    assert said(n) == []
    n.add("Line", "ac", bus0="far", bus1="grid", x=0.1, s_nom=100.0)
    n.add("Line", "cb", bus0="grid", bus1="site", x=0.1, s_nom=100.0)
    (text,) = said(n)
    assert "“ab”, “ac”, “cb”" in text and "can't choose its way" in text
    payload = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])
    assert payload["warning"] == text
    n.lines.at["ac", "active"] = False
    assert said(n) == []
    n.add("Line", "beside", bus0="far", bus1="site", x=0.2, s_nom=10.0)
    assert "“ab”, “beside”" in said(n)[0]
    n.lines["s_nom"] = 1e4  # no line in the ring can reach its limit
    assert said(n) == []


def _by_cuts(n, hour):
    """The hour's firm capacity by hand: for every set of buses, what is inside it plus what its Links let in,
    against the load inside. Lossless Links and supplies without outages only."""
    buses = list(n.buses.index)
    load = {b: 0.0 for b in buses}
    for name, bus in n.loads.bus.items():
        load[bus] += n.loads_t.p_set[name].iloc[hour]
    supply = n.generators.groupby("bus").p_nom.sum()
    limits = n.links.p_nom * n.links_t.p_max_pu.iloc[hour].reindex(n.links.index).fillna(1.0)
    factor = np.inf
    for k in range(1, len(buses) + 1):
        for inside in combinations(buses, k):
            needs = sum(load[b] for b in inside)
            if needs <= 0:
                continue
            gets = sum(float(supply.get(b, 0.0)) for b in inside)
            gets += sum(
                limits[lk]
                for lk in n.links.index
                if n.links.bus1[lk] in inside and n.links.bus0[lk] not in inside
            )
            factor = min(factor, gets / needs)
    return factor


@pytest.mark.parametrize("seed", range(25))
def test_every_peak_hour_counts_with_its_own_loads(seed):
    """Loads of different shapes and changing Link limits, against a count over all cuts, hour by hour."""
    rng = np.random.default_rng(seed)
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    n.add("Carrier", ["gas", "AC"])
    buses = [f"b{i}" for i in range(5)]
    n.add("Bus", buses, carrier="AC")
    # Whole MW with the same total, so that every hour is a peak hour. Some hours leave a load out.
    first = np.where(rng.random(6) < 0.3, 0, rng.integers(1, 60, 6))
    second = rng.integers(0, 40, 6)
    shape = np.column_stack([first, second, 100 - first - second]).astype(float)
    for i in range(3):
        n.add("Load", f"l{i}", bus=buses[i], p_set=pd.Series(shape[:, i], index=n.snapshots))
    for i in range(3):
        n.add(
            "Generator", f"g{i}", bus=str(rng.choice(buses)), carrier="gas", p_nom=float(rng.uniform(20, 80)),
            outage_rate_value=0.0, outage_rate_basis="EFORd",
        )
    limits = {}
    for i in range(9):
        a, b = rng.choice(buses, 2, replace=False)
        n.add("Link", f"k{i}", bus0=a, bus1=b, p_nom=float(rng.uniform(10, 60)), carrier="AC")
        if rng.random() < 0.5:
            limits[f"k{i}"] = rng.choice([0.0, 0.5, 1.0], size=6)
    n.links_t.p_max_pu = pd.DataFrame(limits, index=n.snapshots)
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["n_peak_hours"] == 6
    by_hand = [100.0 * _by_cuts(n, h) for h in range(6)]
    assert _per(f)["firm_fixed_mw"] == pytest.approx(np.mean(by_hand), abs=1e-4)
