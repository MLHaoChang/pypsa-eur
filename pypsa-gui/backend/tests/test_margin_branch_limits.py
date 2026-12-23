"""The reserve margin counts no more of a supply than the branches on its way let through (issue 07).

By hand (GK A on E1-31): a load of 60 MW, a diesel of 50 MW at the site and 70 MW behind a 10 MW cable, 1 % outages
on both. The cable passes 10 MW, so 0.99 x (50 + 10) = 59.4 MW count.
"""

from __future__ import annotations

import pytest

from services.adequacy.report import reserve_margin_payload
from services.solver.adequacy import reserve_margin_facts
from services.solver_service import _wrap_with_reserve_margin
from tests.test_margin_import_cap import _asset, _cfg, _outage, _per
from tests.test_margin_reach import SITE, _firm, _site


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
