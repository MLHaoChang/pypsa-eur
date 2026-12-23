"""The reserve margin counts no more of a supply than the branches on its way let through (issue 07).

By hand (GK A on E1-31): a load of 60 MW, a diesel of 50 MW at the site and 70 MW behind a 10 MW cable, 1 % outages
on both. The cable passes 10 MW, so 0.99 x (50 + 10) = 59.4 MW count.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.adequacy.report import reserve_margin_payload
from services.solver.adequacy import ReserveMarginError, reserve_margin_facts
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
        "The load at bus “site” limits it: 49.5 MW can reach it, and with the margin it needs 66.0 MW."
        in issue.message
    )
    (row,) = reserve_margin_payload(n, f["stash"])["by_period"]
    assert row["limiting_loads"] == {
        "buses": ["site"],
        "reaches_mw": pytest.approx(49.5),
        "needs_mw": pytest.approx(66.0),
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
    assert "Nothing feeds the load at bus “alone” in the peak hours." in text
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


def test_a_network_with_too_many_flows_is_refused_by_name(monkeypatch):
    monkeypatch.setattr("services.solver.deliverable._MOST", 3)
    with pytest.raises(ReserveMarginError, match="too much for a network of this size"):
        reserve_margin_facts(_narrow(), _cfg())
    (issue,) = [
        i
        for i in _check_reserve_margin(_narrow(), _cfg())
        if i.code == "reserve_margin_unreadable"
    ]
    assert "lower number of peak hours" in issue.message


def test_two_loads_that_peak_in_different_hours_count_with_their_average_parts():
    """12 hours with 40 MW at the site and 20 MW beyond the cable, 12 hours the other way round: 30 MW each.
    The cable passes 10 MW, so the load beyond it can grow by 0.99 x 10 / 30."""
    n = _narrow()
    n.generators.at["unit", "p_nom"] = 0.0
    n.add("Load", "own", bus="far")
    n.loads_t.p_set = pd.DataFrame(
        {"site_load": [40.0] * 12 + [20.0] * 12, "own": [20.0] * 12 + [40.0] * 12},
        index=n.snapshots,
    )
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["n_peak_hours"] == 24
    assert _per(f)["firm_fixed_mw"] == pytest.approx(60 * 0.99 * 10 / 30)


@pytest.mark.parametrize("seed", range(25))
def test_a_further_unit_never_lowers_the_figure_and_a_shut_branch_never_raises_it(seed):
    """Random sites with unequal availabilities (adequacy-loops issue 08)."""
    rng = np.random.default_rng(seed)
    n = _random_site(rng)
    n.generators["outage_rate_value"] = rng.uniform(0.01, 0.6, len(n.generators))
    before = _firm(n)
    n.add("Generator", "more", bus=rng.choice(n.buses.index), carrier="gas", p_nom=30.0)
    _outage(n, "generators", "more", float(rng.uniform(0.01, 0.9)))
    more = _firm(n)
    assert more >= before - 1e-9
    for link in list(n.links_t.p_max_pu.columns):
        n.links_t.p_max_pu.loc[n.snapshots[int(rng.integers(6))], link] = 0.0
        f = reserve_margin_facts(n, _cfg())
        after = _per(f)["firm_fixed_mw"]
        assert after <= more + 1e-9
        rows = reserve_margin_payload(n, f["stash"])["assets"]
        assert sum(r["firm_mw"] for r in rows) == pytest.approx(after)
        more = after


def test_a_cable_to_be_sized_holds_in_both_of_two_periods_with_a_growing_load():
    n = _site(imports=False)
    n.links.loc["cable", ["bus1", "p_nom", "p_nom_extendable", "capital_cost"]] = [
        "site",
        0.0,
        True,
        1e3,
    ]
    n.generators["marginal_cost"] = 1.0
    n.links.at["poc", "p_nom"] = 0.0
    hours = n.snapshots
    n.set_snapshots(pd.MultiIndex.from_product([(2030, 2040), hours]))
    n.investment_periods = [2030, 2040]
    n.loads_t.p_set = pd.DataFrame(
        {"site_load": [45.0] * 24 + [60.0] * 24}, index=n.snapshots
    )
    cfg = _cfg()
    facts = reserve_margin_facts(n, cfg)
    n.optimize(
        multi_investment_periods=True,
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg),
        solver_name="highs",
    )
    built = n.links.p_nom_opt["cable"]
    assert built == pytest.approx((1.1 * 60 - SITE) / 0.99, abs=1e-3)
    first, second = reserve_margin_payload(n, facts["stash"])["by_period"]
    for row in (first, second):
        assert row["firm_mw"] == pytest.approx(SITE + 0.99 * built, abs=1e-3)
        assert row["met"]
    assert second["binding"] and not first["binding"]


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
    assert "“ab”, “ac”, “cb”" in text and "too high" in text
    n.remove("Line", "ac")
    assert said(n) == []
    n.add("Line", "beside", bus0="far", bus1="site", x=0.1, s_nom=10.0)
    assert "“ab”, “beside”" in said(n)[0]
