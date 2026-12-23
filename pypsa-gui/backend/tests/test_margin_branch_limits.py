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

from services.adequacy.report import (
    reserve_margin_payload,
    sanitize_reserve_margin_payload,
)
from services.solver import solve_rules
from services.solver.adequacy import ReserveMarginError, reserve_margin_facts
from services.solver.margin_flow import longer_solve_text
from services.solver_service import _wrap_with_reserve_margin
from services.validation_service import _check_reserve_margin
from tests.test_margin_import_cap import _asset, _cfg, _outage, _per
from tests.test_margin_reach import BEHIND, SITE, _firm, _site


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
        (Supply("up", "grid", 100.0, 0.99),),
        (Arc("poc", "grid", "site", 1.0, 1.0, 0.998), Arc("back", "site", "grid", 1.0)),
        {"site": 30.0},
        {"poc": 40.0, "back": 5.0},
    )
    assert len(program([group]).columns) < 10
    ((one,), _flows) = firm_capacity([group])
    assert one["factor"] * 30 == pytest.approx(40 * 0.99 * 0.998)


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
        "The peak hour 2030-01-01 00:00 decides: 49.5 MW can reach the load at “site”, and with the margin it "
        "needs 66.0 MW. There is too little in all 24 peak hours. Allow more supply, or lower the margin."
        in issue.message
    )
    (row,) = reserve_margin_payload(n, f["stash"])["by_period"]
    assert row["deciding"] == {
        "hour": "2030-01-01 00:00:00",
        "load_mw": 65.0,
        "arrives_mw": pytest.approx(65 * 49.5 / 60),
        "buses": ["site"],
        "reaches_mw": pytest.approx(49.5),
        "needs_mw": pytest.approx(66.0),
        "hours_short": 24,
        "shut": [],  # never open, so no hour is to blame
        "at_limit": [],
        "uncounted": [],
        "next": None,
    }
    n.remove("Load", "own")  # one load: none to name
    payload = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])
    assert payload["by_period"][0]["deciding"]["buses"] == []


def test_what_can_still_be_built_at_the_load_counts_in_what_reaches_it():
    n = _narrow()
    n.add("Generator", "new", bus="site", carrier="gas", p_nom_extendable=True)
    n.generators.loc["new", ["p_nom_max", "capital_cost", "marginal_cost"]] = (
        5.0,
        1e5,
        1.0,
    )
    _outage(n, "generators", "new", 0.0)
    per = _per(reserve_margin_facts(n, _cfg()))
    assert per["max_achievable_mw"] == pytest.approx(64.4)
    assert per["deciding"]["reaches_mw"] == pytest.approx(64.4)
    n.snapshot_weightings.loc[:] = 365.0  # a full year, as the costs of a MW are
    n.generators.at["new", "p_nom_max"] = (
        np.inf
    )  # and the price where nothing but the load side is sized
    cfg = _cfg()
    n.optimize(
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg), solver_name="highs"
    )
    (row,) = reserve_margin_payload(n, n._reserve_margin_targets)["by_period"]
    assert row["price_eur_per_mw"] == pytest.approx(1e5, rel=0.02)
    assert row["price_covers"] == "year"
    n.snapshot_weightings.loc[:] = (
        73.0  # a fifth of it: the solve counts a fifth of the yearly costs
    )
    n.generators.at["new", "capital_cost"] = 2e4
    n.optimize(
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg), solver_name="highs"
    )
    (row,) = reserve_margin_payload(n, n._reserve_margin_targets)["by_period"]
    assert row["price_eur_per_mw"] == pytest.approx(1e5, rel=0.02)


def test_the_results_name_the_hour_its_cause_and_the_next_one():
    """The cable is shut in one hour. In the others the import holds the site down."""
    n = _site([1.0] * 7 + [0.0] + [1.0] * 16)
    n.loads_t.p_set = pd.DataFrame(
        {"site_load": [60.0] * 23 + [50.0]}, index=n.snapshots
    )
    cfg = _cfg()
    cfg.prm_peak_hours = 24
    payload = reserve_margin_payload(n, reserve_margin_facts(n, cfg)["stash"])
    (row,) = payload["by_period"]
    assert row["firm_mw"] == pytest.approx(SITE)
    d = row["deciding"]
    assert (d["hour"], d["shut"], d["at_limit"]) == (
        "2030-01-01 07:00:00",
        ["cable"],
        [],
    )
    assert d["hours_short"] == 1  # 89.1 MW cover the 66 of the others
    assert d["next"] == {
        "hour": "2030-01-01 00:00:00",
        "firm_mw": pytest.approx(SITE + BEHIND),
        "shut": [],
        "at_limit": ["poc"],
    }
    assert not payload.get("judged_by_average")


def test_the_next_hour_has_another_cause_than_the_one_that_decides():
    """The cable is shut in two hours that differ in another connection only: the next cause is in neither."""
    n = _site([1.0] * 7 + [0.0] * 2 + [1.0] * 15, imports=False)
    n.links_t.p_max_pu["poc"] = [1.0] * 8 + [0.5] + [1.0] * 15
    f = reserve_margin_facts(n, _cfg())
    assert len(f["stash"]["periods"]["ALL"]["flow"].groups) == 3
    (row,) = reserve_margin_payload(n, f["stash"])["by_period"]
    d = row["deciding"]
    assert (d["hour"], d["shut"]) == ("2030-01-01 07:00:00", ["cable"])
    assert (d["next"]["shut"], d["next"]["at_limit"]) == ([], ["poc"])


def test_of_alike_hours_the_one_with_the_largest_load_stands_for_all():
    from services.solver.margin_flow import period_flow

    supply = [("unit", "site", 45.0, 1.0)]
    load = np.array([50.0, 60.0])
    for order in ([0, 1], [1, 0]):
        hours = [(np.array([h]), supply) for h in order]
        flow = period_flow(hours, [], {"site": load}, 60.0, 45.0)
        assert len(flow.groups) == 1 and list(flow.hours[0]) == [1, 0]
        assert flow.firm({})["firm_mw"] == pytest.approx(45.0)


def test_the_rows_add_up_to_what_arrives_in_a_deciding_hour_below_the_peak():
    """The cable is shut while the load is 50 of 60 MW: 45 MW from the diesel cover 0.9 of it."""
    n = _site([0.0] + [1.0] * 23)
    n.loads_t.p_set = pd.DataFrame(
        {"site_load": [50.0] + [60.0] * 23}, index=n.snapshots
    )
    n.generators.at["diesel", "p_nom"] = 45 / 0.99
    cfg = _cfg()
    cfg.prm_peak_hours = 24
    payload = reserve_margin_payload(n, reserve_margin_facts(n, cfg)["stash"])
    (row,) = payload["by_period"]
    d = row["deciding"]
    assert (d["load_mw"], d["arrives_mw"]) == (50.0, pytest.approx(45.0))
    assert sum(a["firm_mw"] for a in payload["assets"]) == pytest.approx(45.0)
    assert row["firm_mw"] == pytest.approx(0.9 * 60)


def test_names_and_hours_in_the_texts():
    from services.solver.margin_flow import in_the_hours, quoted

    assert quoted(["a"]) == "“a”" and quoted(["a", "b"]) == "“a” and “b”"
    assert quoted(list("abc")) == "“a”, “b” and “c”"
    assert quoted(list("abcdefg")) == "“a”, “b”, “c”, “d”, “e” and 2 more"
    assert in_the_hours(1, 1) == "the peak hour"
    assert in_the_hours(4, 4) == "all 4 peak hours"
    assert in_the_hours(1, 4) == "1 of the 4 peak hours"


def test_an_older_result_says_that_it_was_judged_by_the_average():
    n = _site()
    payload = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])
    assert not sanitize_reserve_margin_payload(payload)["judged_by_average"]
    for row in payload["by_period"]:
        del row["deciding"]
    assert sanitize_reserve_margin_payload(payload)["judged_by_average"]
    for row in payload["assets"]:  # from before E1-31: neither rule
        del row["peak_hours_reached"]
    assert not sanitize_reserve_margin_payload(payload)["judged_by_average"]


def test_wind_with_one_calm_peak_hour_keeps_its_average_credit():
    n = _site()
    n.add("Generator", "wind", bus="site", carrier="gas", p_nom=20.0)
    _outage(n, "generators", "wind", 0.0)
    n.generators_t.p_max_pu = pd.DataFrame(
        {"wind": [0.0] + [0.8] * 23}, index=n.snapshots
    )
    assert _firm(n) == pytest.approx(SITE + BEHIND + 20 * 0.8 * 23 / 24)
    n.links.at["poc", "p_nom"] = 10.0  # also where a connection binds
    assert _firm(n) == pytest.approx(SITE + 9.9 + 20 * 0.8 * 23 / 24)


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
        assert row["firm_mw"] == 0.0 and row["deciding"]["buses"] == ["alone"]
        return text, row["deciding"]["uncounted"]

    text, uncounted = said()
    assert "decides: nothing feeds the load at “alone”. There" in text
    assert text.endswith("Connect supply that the margin counts to it.")
    assert uncounted == []
    # A fuel cell on stored hydrogen feeds it, which the margin doesn't count.
    n.add("Bus", "h2", carrier="H2")
    n.add("Store", "tank", bus="h2", e_nom=100.0)
    n.add("Link", "fuel_cell", bus0="h2", bus1="alone", p_nom=10.0, eh_role="")
    text, uncounted = said()
    assert (
        "doesn't count feeds the load at “alone”, “tank”." in text
        and "supplied" in text
    )
    assert "nothing feeds" not in text and uncounted == ["tank"]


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
    assert f["deciding"]["ALL"]["buses"] == []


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
    d = f["deciding"]["ALL"]
    assert (d["reaches_mw"], d["needs_mw"]) == (
        pytest.approx(10.0),
        pytest.approx(22.0),
    )
    assert (d["at_limit"], d["hours_short"]) == (["to_a"], 24)


def test_the_solve_covers_the_loads_hour_by_hour():
    n = _taking_turns()
    n.snapshot_weightings.loc[:] = 365.0
    n.generators["marginal_cost"] = 1.0
    n.links["p_nom_extendable"] = True
    n.links["capital_cost"] = 1e3
    cfg = _cfg()
    facts = reserve_margin_facts(n, cfg)
    n.optimize(
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg), solver_name="highs"
    )
    assert n.links.p_nom_opt.to_dict() == {
        "to_a": pytest.approx(22.0, abs=1e-3),
        "to_b": pytest.approx(22.0, abs=1e-3),
    }
    (row,) = reserve_margin_payload(n, facts["stash"])["by_period"]
    assert row["firm_mw"] == pytest.approx(22.0, abs=1e-3) and row["met"]
    # One MW more of the margin takes 1 MW more of both cables.
    assert row["price_eur_per_mw"] == pytest.approx(2e3, rel=1e-3)


def test_the_hour_with_the_peak_decides_where_nothing_changes():
    """Loads of 100 and 50 MW in two peak hours: the cable has to pass 110 MW, and the lower hour adds nothing."""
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


def test_a_bigger_cable_to_one_load_does_not_make_up_for_another():
    """MARGIN-HOUR-1: A's cable stays at 10 MW, so A gets half of its 20 MW, whatever B's cable passes."""
    for together in (False, True):  # needed in different hours, or in the same ones
        n = _taking_turns()
        if together:
            n.loads_t.p_set[:] = 20.0
        n.links.loc["to_b", ["p_nom_extendable", "p_nom_max"]] = [True, 1e3]
        f = reserve_margin_facts(n, _cfg())
        assert _per(f)["max_achievable_mw"] == pytest.approx(20.0 if together else 10.0)
        assert f["deciding"]["ALL"]["buses"] == ["a"]
        (issue,) = [
            i
            for i in _check_reserve_margin(n, _cfg())
            if i.code == "reserve_margin_unreachable"
        ]
        assert "because “to_a” is at its limit." in issue.message
        assert issue.message.endswith(
            "Allow a larger connection or more supply, or lower the margin."
        )


def test_a_load_that_is_dark_in_one_of_several_hours_decides():
    n = _taking_turns()
    n.links["p_nom"] = 25.0
    n.links_t.p_max_pu = pd.DataFrame(
        {"to_a": [0.0] * 3 + [1.0] * 21}, index=n.snapshots
    )
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["firm_fixed_mw"] == 0.0
    dark = f["deciding"]["ALL"]
    assert (dark["buses"], dark["reaches_mw"], dark["hours_short"]) == (["a"], 0.0, 3)
    assert dark["needs_mw"] == pytest.approx(22.0) and dark["shut"] == ["to_a"]
    assert dark["next"]["firm_mw"] == pytest.approx(25.0)
    (issue,) = [
        i
        for i in _check_reserve_margin(n, _cfg())
        if i.code == "reserve_margin_unreachable"
    ]
    assert (
        "nothing feeds the load at “a”, because “to_a” is shut. There is too little in 3 of the 24 peak hours."
        in issue.message
    )
    assert issue.message.endswith(
        "Open “to_a” in that hour, or connect supply that the margin counts to it."
    )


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
    monkeypatch.setattr("services.solver.margin_flow._SECONDS_AT_450_000", 1e12)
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
    assert "roughly 1 min" in longer_solve_text([450_000], 1500)
    assert "roughly 10 min" in longer_solve_text([2_000_000], 6600)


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
    assert "“ab”, “ac” and “cb”" in text and "can't choose its way" in text
    payload = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])
    assert payload["warning"] == text
    n.lines.at["ac", "active"] = False
    assert said(n) == []
    n.add("Line", "beside", bus0="far", bus1="site", x=0.2, s_nom=10.0)
    assert "“ab” and “beside”" in said(n)[0]
    n.lines["s_nom"] = 1e4  # no line in the ring can reach its limit
    assert said(n) == []


def _by_cuts(n, hour):
    """The hour's factor by hand: for every set of buses, what is inside it plus what its Links let in,
    against the load inside. Lossless Links and supplies without outages only."""
    buses = list(n.buses.index)
    load = {b: 0.0 for b in buses}
    for name, bus in n.loads.bus.items():
        load[bus] += n.loads_t.p_set[name].iloc[hour]
    supply = n.generators.groupby("bus").p_nom.sum()
    limits = n.links.p_nom * n.links_t.p_max_pu.iloc[hour].reindex(
        n.links.index
    ).fillna(1.0)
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
    # Whole MW, with another total in every hour. Some hours leave a load out.
    first = np.where(rng.random(6) < 0.3, 0, rng.integers(1, 60, 6))
    second = rng.integers(0, 40, 6)
    third = np.where(first + second == 0, 1, rng.integers(0, 60, 6))
    shape = np.column_stack([first, second, third]).astype(float)
    for i in range(3):
        n.add(
            "Load",
            f"l{i}",
            bus=buses[i],
            p_set=pd.Series(shape[:, i], index=n.snapshots),
        )
    for i in range(3):
        n.add(
            "Generator",
            f"g{i}",
            bus=str(rng.choice(buses)),
            carrier="gas",
            p_nom=float(rng.uniform(20, 80)),
            outage_rate_value=0.0,
            outage_rate_basis="EFORd",
        )
    limits = {}
    for i in range(9):
        a, b = rng.choice(buses, 2, replace=False)
        n.add(
            "Link",
            f"k{i}",
            bus0=a,
            bus1=b,
            p_nom=float(rng.uniform(10, 60)),
            carrier="AC",
        )
        if rng.random() < 0.5:
            limits[f"k{i}"] = rng.choice([0.0, 0.5, 1.0], size=6)
    n.links_t.p_max_pu = pd.DataFrame(limits, index=n.snapshots)
    cfg = _cfg()
    cfg.prm_peak_hours = 6
    f = reserve_margin_facts(n, cfg)
    assert _per(f)["n_peak_hours"] == 6
    lowest = min(_by_cuts(n, h) for h in range(6))
    assert _per(f)["firm_fixed_mw"] == pytest.approx(
        lowest * shape.sum(axis=1).max(), abs=1e-4
    )


# ── GK A (74) on the PR: losses of an import, the mark, and the faults no test had noticed ──


def _behind(mw=100.0, load=100.0, *, sent=200.0, hours=4, role="", **link):
    """``mw`` at bus “far”, and one Link of ``sent`` MW to the load at “site”. No outages."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.add("Bus", ["far", "site"], carrier="AC")
    n.add("Load", "l", bus="site", p_set=load)
    n.add("Generator", "unit", bus="far", carrier="gas", p_nom=mw)
    _outage(n, "generators", "unit", 0.0)
    n.add("Link", "way", bus0="far", bus1="site", p_nom=sent, carrier="AC", **link)
    n.links["eh_role"] = role
    return n


def _marked(n, margin=0.1):
    return "margin_branch_limits" in solve_rules.touching(n, _cfg(margin))


@pytest.mark.parametrize("role", ["", "grid_import"])
def test_the_losses_of_a_grid_import_count_like_those_of_any_link(role):
    n = _behind(role=role, efficiency=0.9)
    assert _firm(n) == pytest.approx(90.0)
    assert _marked(n)
    n.links.at["way", "p_nom"] = 50.0  # and its limit holds what it sends
    assert _firm(n) == pytest.approx(45.0)
    # Before, an import's efficiency lowered its limit only: where that binds, the figure stays.
    assert _marked(n) == (role == "")


def _two_sites(tie=10.0):
    """Two loads of 50 MW and a unit to be sized at each, the one at “b” three times as dear."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", ["a", "b"], carrier="AC")
    n.add("Line", "tie", bus0="a", bus1="b", s_nom=tie, x=0.1, r=0.0)
    for bus, cost in (("a", 1.0), ("b", 3.0)):
        n.add("Load", f"load_{bus}", bus=bus, p_set=50.0)
        n.add(
            "Generator",
            f"new_{bus}",
            bus=bus,
            carrier="gas",
            p_nom_extendable=True,
            p_nom_max=500.0,
            capital_cost=cost,
        )
        _outage(n, "generators", f"new_{bus}", 0.0)
    return n


def test_a_plan_whose_sizes_sit_in_the_wrong_place_reads_out_of_date():
    n = _two_sites()
    assert _marked(n)
    n.generators["p_nom_extendable"] = False
    n.generators["p_nom"] = [110.0, 0.0]  # what the old rule built
    assert _firm(n) == pytest.approx(20.0)


def test_the_mark_reaches_the_plans_the_rule_changes_and_no_other(monkeypatch):
    assert _marked(_narrow())  # a narrow cable
    assert _marked(_behind(efficiency=0.98))  # a lossy one
    n = _site()  # what the import let in was averaged
    n.add("Generator", "weak", bus="grid", carrier="gas", p_nom=100.0, p_max_pu=0.2)
    _outage(n, "generators", "weak", 0.01)
    assert _marked(n)
    # Nothing holds anything back, one availability behind the import, or no margin: not marked.
    assert not _marked(_site())
    assert not _marked(_behind())
    assert not _marked(_two_sites(tie=5e3))
    assert not _marked(_narrow(), None)
    # What takes too long to work out counts as changed.
    monkeypatch.setattr(
        "services.solver.margin_flow.only_imports_bind",
        lambda *a, **k: (_ for _ in ()).throw(TimeoutError),
    )
    assert _marked(_site())
    monkeypatch.undo()
    facts = reserve_margin_facts
    monkeypatch.setattr(
        "services.solver.adequacy.reserve_margin_facts",
        lambda n, cfg, seconds=None, **k: facts(n, cfg, seconds=0.0, **k),
    )
    assert _marked(_site())


def test_a_strong_line_that_is_shut_in_one_hour_is_not_taken_as_always_there():
    n = _behind(70.0, 60.0)
    n.remove("Link", "way")
    n.add("Line", "way", bus0="far", bus1="site", s_nom=1e3, x=0.1, r=0.0)
    n.add("Generator", "own", bus="site", carrier="gas", p_nom=50.0)
    _outage(n, "generators", "own", 0.0)
    assert _firm(n) == pytest.approx(120.0)
    n.lines_t.s_max_pu = pd.DataFrame({"way": [1.0, 0.0, 1.0, 1.0]}, index=n.snapshots)
    assert _firm(n) == pytest.approx(50.0)


def test_supply_to_be_sized_at_the_load_is_judged_in_every_hour():
    """20 MW arrive while the load is 60, none while it is 50: with 10 % margin 55 MW are needed, not 66."""
    n = _behind(70.0, 60.0, sent=20.0)
    n.links_t.p_max_pu = pd.DataFrame({"way": [1.0, 1.0, 1.0, 0.0]}, index=n.snapshots)
    n.loads_t.p_set = pd.DataFrame({"l": [60.0, 60.0, 60.0, 50.0]}, index=n.snapshots)
    n.add("Generator", "new", bus="site", carrier="gas", p_nom_extendable=True)
    n.generators["marginal_cost"] = 1.0
    n.generators.at["new", "capital_cost"] = 1e3
    _outage(n, "generators", "new", 0.0)
    cfg = _cfg()
    cfg.prm_peak_hours = 4
    n.optimize(
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg), solver_name="highs"
    )
    assert n.generators.p_nom_opt["new"] == pytest.approx(55.0, abs=1e-3)


def test_a_lossy_link_that_runs_both_ways_keeps_its_losses():
    n = _behind(efficiency=0.9, p_min_pu=-1.0)
    assert _firm(n) == pytest.approx(90.0)


def test_an_efficiency_that_changes_by_the_hour_counts_in_its_hour():
    n = _behind()
    n.links_t.efficiency = pd.DataFrame(
        {"way": [1.0, 0.5, 1.0, 1.0]}, index=n.snapshots
    )
    assert _firm(n) == pytest.approx(50.0)


def test_a_link_that_runs_backward_gives_no_more_than_was_sent():
    from services.adequacy.supply_reach import branch_ways

    n = _behind(efficiency=0.5, p_min_pu=-1.0)
    _ext, ways = branch_ways(n, "links", "way")
    assert ways["far", "site"][1].tolist() == [0.5] * 4
    assert (
        ways["site", "far"][1].tolist() == [1.0] * 4
    )  # PyPSA would give twice as much
    n.loads.at["l", "bus"], n.generators.at["unit", "bus"] = "far", "site"
    assert _firm(n) == pytest.approx(100.0)


def test_the_hours_that_are_short_count_the_margin_too():
    n = _behind(61.0, 60.0, sent=61.0)
    (row,) = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])[
        "by_period"
    ]
    assert row["firm_mw"] == pytest.approx(61.0)  # 60 are covered, 66 are not
    assert row["deciding"]["hours_short"] == 4


def test_a_ring_of_links_gets_no_warning():
    """Links can be steered, so power does choose its way there."""
    n = _behind()
    n.add("Bus", "mid", carrier="AC")
    for a, b in (("far", "mid"), ("mid", "site")):
        n.add("Link", f"{a}_{b}", bus0=a, bus1=b, p_nom=10.0, carrier="AC", eh_role="")
    assert reserve_margin_facts(n, _cfg())["warning"] is None


def test_a_schedule_on_a_link_to_be_sized_is_in_mw_of_todays_size():
    from services.adequacy.supply_reach import branch_ways
    from tests.test_margin_reach import ATTR

    n = _behind(sent=40.0)
    n.links_t[ATTR] = pd.DataFrame({"way": [20.0, 40.0, 40.0, 40.0]}, index=n.snapshots)
    assert branch_ways(n, "links", "way")[1]["far", "site"][0].tolist() == [
        20,
        40,
        40,
        40,
    ]
    n.links.at["way", "p_nom_extendable"] = True
    extendable, ways = branch_ways(n, "links", "way")
    assert extendable and ways["far", "site"][0].tolist() == [0.5, 1.0, 1.0, 1.0]


def test_only_an_import_that_the_figure_rests_on_is_named_as_always_available():
    n = _behind(role="grid_import")
    n.add("Generator", "own", bus="site", carrier="gas", p_nom=60.0)
    _outage(n, "generators", "own", 0.0)
    assert reserve_margin_facts(n, _cfg())["imports_without_data"] == ["way"]
    n.remove("Generator", "unit")
    assert reserve_margin_facts(n, _cfg())["imports_without_data"] == []
    # Nor when the site's own unit could send power out and take it in again.
    n.add("Link", "out", bus0="site", bus1="far", p_nom=50.0, carrier="AC", eh_role="")
    assert reserve_margin_facts(n, _cfg())["imports_without_data"] == []
