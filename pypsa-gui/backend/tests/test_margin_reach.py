"""The reserve margin counts a supply only in the peak hours in which it can reach a load or a critical bus.

By hand (GK A on E1-31): a load of 60 MW, a diesel of 50 MW at the site, 70 MW behind a cable, then a 40 MW
grid import; 1 % outages on both units, none on the import. The cable open gives 49.5 + 39.6; shut, 49.5.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.adequacy.energization import ATTR
from services.adequacy.report import reserve_margin_payload
from services.solver import firm_power, solve_rules
from services.solver.adequacy import left_out_messages, reserve_margin_facts
from services.solver_service import _wrap_with_reserve_margin
from services.validation_service import _check_reserve_margin
from tests.test_firm_power import _cfg as _firm_cfg
from tests.test_margin_import_cap import _asset, _cfg, _net, _outage, _per

HOURS = 24
SITE = 50.0 * 0.99
BEHIND = 40.0 * 0.99


def _site(cable=1.0, *, imports=True, load=60.0):
    """`cable` is the cable's p_max_pu: one figure, or one per hour."""
    n = _net(site_load=load, up=(), links=(("poc", 40.0, 0.0),), hours=HOURS)
    n.add("Generator", "diesel", bus="site", carrier="gas", p_nom=50.0)
    n.add("Bus", "far", carrier="AC")
    n.add("Generator", "unit", bus="far", carrier="gas", p_nom=70.0)
    for name in ("diesel", "unit"):
        _outage(n, "generators", name, 0.01)
    n.add(
        "Link", "cable", bus0="far", bus1="grid", p_nom=100.0, carrier="AC", eh_role=""
    )
    if isinstance(cable, float):
        n.links.at["cable", "p_max_pu"] = cable
    else:
        n.links_t.p_max_pu = pd.DataFrame({"cable": cable}, index=n.snapshots)
    if not imports:
        n.links.at["poc", "eh_role"] = ""
    return n


def _firm(n):
    return _per(reserve_margin_facts(n, _cfg()))["firm_fixed_mw"]


def test_shutting_a_cable_does_not_raise_the_firm_capacity():
    assert _firm(_site()) == pytest.approx(SITE + BEHIND)
    assert _firm(_site(0.0)) == pytest.approx(SITE)


def test_a_cable_shut_for_one_peak_hour_decides():
    """MARGIN-HOUR-1: the hour that is covered least, as with an import that is shut for one hour."""
    assert _firm(_site([0.0] + [1.0] * 23)) == pytest.approx(SITE)


def test_an_import_shut_for_one_hour_keeps_its_own_rule():
    n = _site()
    n.links_t.p_max_pu = pd.DataFrame({"poc": [0.0] + [1.0] * 23}, index=n.snapshots)
    assert _firm(n) == pytest.approx(SITE)


def test_a_cable_shut_only_outside_the_peak_hours_costs_nothing():
    n = _site([0.0] * 12 + [1.0] * 12)
    n.loads_t.p_set = pd.DataFrame(
        {"site_load": [30.0] * 12 + [60.0] * 12}, index=n.snapshots
    )
    assert _per(reserve_margin_facts(n, _cfg()))["n_peak_hours"] == 12
    assert _firm(n) == pytest.approx(SITE + BEHIND)


def test_a_cut_off_supply_does_not_lower_what_the_others_send_through_the_import():
    n = _site(0.0)
    n.add("Generator", "beside", bus="grid", carrier="gas", p_nom=40.0)
    _outage(n, "generators", "beside", 0.01)
    assert _firm(n) == pytest.approx(SITE + BEHIND)


def test_without_an_import_a_shut_cable_counts_nothing_either():
    assert _firm(_site(imports=False)) == pytest.approx(
        SITE + 40.0 * 0.99
    )  # “poc” passes 40
    n = _site(0.0, imports=False)
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["firm_fixed_mw"] == pytest.approx(SITE)
    assert _asset(f, "unit")["derate"] == 0.0


def test_an_island_with_a_load_of_its_own_adds_nothing_at_the_site():
    n = _site(0.0)
    n.add("Load", "own", bus="far", p_set=5.0)
    # 49.5 MW for the 60 MW at the site: the two loads can grow by 49.5 / 60 together.
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["firm_fixed_mw"] == pytest.approx(65 * SITE / 60)
    assert _asset(f, "unit")["credit_mw"] == pytest.approx(5 * SITE / 60)


# ── the rows, the texts and the other readers ─────────────────────────────


def test_the_rows_add_up_and_say_in_how_many_peak_hours_they_reach_the_site():
    n = _site([0.0] + [1.0] * 23)
    n.links_t.p_max_pu["poc"] = 1.0
    f = reserve_margin_facts(n, _cfg())
    payload = reserve_margin_payload(n, f["stash"])
    rows = {r["name"]: r for r in payload["assets"]}
    assert rows["unit"]["peak_hours_reached"] == 23
    assert rows["diesel"]["peak_hours_reached"] == 24
    assert sum(r["firm_mw"] for r in payload["assets"]) == pytest.approx(SITE)
    assert rows["unit"]["firm_mw"] == 0.0
    assert f["cut_off"] == {} and f["not_counted"] == {}


def test_a_supply_left_out_is_named_with_the_branch_and_its_rating():
    n = _site(0.0)
    f = reserve_margin_facts(n, _cfg())
    assert f["cut_off"] == {"unit": ["cable"]}
    (issue,) = [
        i
        for i in _check_reserve_margin(n, _cfg())
        if i.code == "reserve_margin_supply_not_counted"
    ]
    assert issue.message == (
        "The reserve margin leaves out supply that cannot reach the site: “unit” (behind “cable”). "
        "This connection carries no power in any peak hour. If it should count, let the connection "
        "carry power in those hours."
    )
    n.links.loc["cable", ["p_max_pu", "p_nom"]] = [1.0, 0.0]
    (text,) = left_out_messages(reserve_margin_facts(n, _cfg()))
    assert "“unit” (behind “cable”, rated 0)" in text
    assert text.endswith("If it should count, give the connection a rating above 0.")
    n.remove("Link", "cable")
    (text,) = left_out_messages(reserve_margin_facts(n, _cfg()))
    assert text == (
        "The reserve margin leaves out supply that cannot reach the site: “unit” (no connection "
        "leads from it to a load). If it should count, connect the supply to a load."
    )


def test_only_the_shut_branch_on_the_way_is_named():
    n = _site(0.0)
    n.add("Bus", "dead_end", carrier="AC")
    n.add("Link", "spur", bus0="far", bus1="dead_end", p_nom=0.0, eh_role="")
    n.add("Line", "second", bus0="far", bus1="grid", x=0.1, s_nom=0.0)
    f = reserve_margin_facts(n, _cfg())
    assert f["cut_off"] == {"unit": ["cable", "second"]}
    assert f["rated_zero"] == {"second"}
    assert left_out_messages(f)[0].endswith(
        "If it should count, open the connections in those hours and give those rated 0 a rating."
    )


def test_the_net_load_window_reads_the_same_hours():
    """A profile unit at the site moves the net peak to the second half, when the cable is open."""
    n = _site([0.0] * 12 + [1.0] * 12, imports=False)
    n.add("Generator", "sun", bus="site", carrier="gas", p_nom=20.0)
    _outage(n, "generators", "sun", 0.0)
    n.generators_t.p_max_pu = pd.DataFrame(
        {"sun": [1.0] * 12 + [0.0] * 12}, index=n.snapshots
    )
    payload = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])
    unit = next(r for r in payload["assets"] if r["name"] == "unit")
    assert unit["derate"] == pytest.approx(0.99)
    assert unit["derate_net"] == pytest.approx(0.99)
    # A profile unit behind the cable nets only what arrives.
    n.generators.at["sun", "bus"] = "far"
    (period,) = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])[
        "by_period"
    ]
    assert period["net_window"]["net_peak_mw"] == pytest.approx(60.0)


def test_a_battery_behind_a_part_time_cable_counts_nothing_in_the_hour_that_decides():
    n = _site([0.0] * 6 + [1.0] * 18, imports=False)
    n.add("StorageUnit", "bess", bus="far", carrier="gas", p_nom=10.0, max_hours=2.0)
    _outage(n, "storage_units", "bess", 0.0)
    f = reserve_margin_facts(n, _cfg())
    row = _asset(f, "bess")
    assert row["derate"] == pytest.approx(0.5) and row["credit_mw"] == 0.0
    assert _per(f)["firm_fixed_mw"] == pytest.approx(SITE)


def test_two_periods_with_the_cable_shut_in_some_hours_of_one():
    n = _site()
    hours = n.snapshots
    n.set_snapshots(pd.MultiIndex.from_product([(2030, 2040), hours]))
    n.investment_periods = [2030, 2040]
    n.links_t.p_max_pu = pd.DataFrame(
        {"cable": [0.0] * 6 + [1.0] * 42}, index=n.snapshots
    )
    f = reserve_margin_facts(n, _cfg())
    assert _per(f, 2030)["firm_fixed_mw"] == pytest.approx(SITE)
    assert _per(f, 2040)["firm_fixed_mw"] == pytest.approx(SITE + BEHIND)
    assert _asset(f, "unit", 2030)["peak_hours_reached"] == 18


def test_a_connection_schedule_on_a_plain_link_shuts_it_until_its_date():
    n = _site(imports=False)
    n.links_t[ATTR] = pd.DataFrame(
        {"cable": [0.0] * 6 + [100.0] * 18}, index=n.snapshots
    )
    assert _firm(n) == pytest.approx(SITE)
    # Shut only while the rest covers the load with room to spare: nothing changes.
    n.loads_t.p_set = pd.DataFrame(
        {"site_load": [20.0] * 6 + [60.0] * 18}, index=n.snapshots
    )
    cfg = _cfg()
    cfg.prm_peak_hours = 24
    f = reserve_margin_facts(n, cfg)
    assert _per(f)["n_peak_hours"] == 24
    assert _per(f)["firm_fixed_mw"] == pytest.approx(SITE + 40 * 0.99)


def test_an_extendable_supply_is_judged_by_the_hour_that_decides_or_is_refused():
    n = _site([0.0] * 6 + [1.0] * 18, imports=False)
    n.generators.loc["unit", ["p_nom_extendable", "p_nom_max"]] = [True, 70.0]
    f = reserve_margin_facts(n, _cfg())
    assert [(m["name"], d) for m, d in f["terms"]["ALL"]] == [
        ("unit", pytest.approx(0.99))
    ]
    assert _per(f)["max_achievable_mw"] == pytest.approx(SITE)
    n.links.at["poc", "eh_role"] = "grid_import"
    f = reserve_margin_facts(n, _cfg())
    assert f["import_group_extendable"] == [{"members": ["unit"], "links": ["poc"]}]
    # Behind the import only outside the peak hours: it has a way of its own in all of them.
    n.loads_t.p_set = pd.DataFrame(
        {"site_load": [30.0] * 12 + [60.0] * 12}, index=n.snapshots
    )
    n.add("Link", "own", bus0="far", bus1="site", p_nom=100.0, eh_role="")
    n.links_t.p_max_pu["own"] = [0.0] * 12 + [1.0] * 12
    f = reserve_margin_facts(n, _cfg())
    assert f["import_group_extendable"] == []
    assert f["terms"]["ALL"][0][1] == pytest.approx(0.99)


def test_the_check_and_the_solve_hold_the_same_figure():
    n = _site([0.0] * 6 + [1.0] * 18, imports=False)
    n.generators["marginal_cost"] = 1.0
    n.add(
        "Generator",
        "new",
        bus="site",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_max=200.0,
        capital_cost=1e5,
    )
    _outage(n, "generators", "new", 0.0)
    cfg = _cfg(1.0)
    per = _per(reserve_margin_facts(n, cfg))
    assert per["firm_fixed_mw"] == pytest.approx(SITE)
    fn = _wrap_with_reserve_margin(n, None, cfg)
    n.optimize(extra_functionality=fn, solver_name="highs")
    assert n.generators.p_nom_opt["new"] == pytest.approx(
        120.0 - per["firm_fixed_mw"], abs=1e-4
    )


@pytest.mark.parametrize("imports", [True, False])
def test_a_supply_without_outage_data_is_asked_for_it_when_one_hour_lets_it_in(imports):
    def facts(cable):
        n = _site(cable, imports=imports)
        n.add("Carrier", "unknown")
        n.generators.loc["unit", "carrier"] = "unknown"
        n.generators.loc["unit", ["outage_rate_value", "mttr_hours"]] = np.nan
        n.generators.loc["unit", "outage_rate_basis"] = ""
        # The peak is in the second half; the cable opens before it.
        n.loads_t.p_set = pd.DataFrame(
            {"site_load": [30.0] * 12 + [60.0] * 12}, index=n.snapshots
        )
        return reserve_margin_facts(n, _cfg())

    shut = facts([0.0] * 24)
    assert shut["unpriceable"] == [] and shut["not_counted"] == {"unit": ["cable"]}
    assert "needs no outage data" in left_out_messages(shut)[0]
    one_hour = facts([1.0] + [0.0] * 23)
    assert one_hour["unpriceable"] == ["unit"] and one_hour["not_counted"] == {}


def test_a_network_without_a_load_is_left_alone():
    n = _site(0.0, imports=False)
    n.remove("Load", "site_load")
    n.buses["eh_critical"] = False
    f = reserve_margin_facts(n, _cfg())
    assert _per(f)["firm_fixed_mw"] == pytest.approx(120.0 * 0.99)
    assert f["cut_off"] == {}


def test_a_weak_unit_behind_the_import_does_not_lower_the_credit():
    """Adequacy-loops issue 08: the import carries the better unit first."""
    firm = {}
    for cable in (1.0, 0.0):
        n = _site(cable)
        n.generators.loc["unit", ["p_nom", "p_max_pu"]] = [100.0, 0.2]
        n.add("Generator", "beside", bus="grid", carrier="gas", p_nom=40.0)
        _outage(n, "generators", "beside", 0.01)
        firm[cable] = _firm(n)
    assert firm == {1.0: pytest.approx(89.1), 0.0: pytest.approx(89.1)}


# ── the property GK A (74) asked for ──────────────────────────────────────


def _random_site(rng):
    """Buses on a random tree of plain Links toward the site or the import; one supply per bus."""
    n = _net(
        site_load=60.0,
        up=(),
        links=(("poc", float(rng.choice([20, 60])), 0.0),),
        hours=6,
    )
    buses = ["site", "grid"]
    for i in range(int(rng.integers(2, 6))):
        n.add("Bus", f"b{i}", carrier="AC")
        n.add("Generator", f"g{i}", bus=f"b{i}", carrier="gas")
        n.generators.at[f"g{i}", "p_nom"] = float(rng.integers(5, 60))
        _outage(n, "generators", f"g{i}", 0.02)
        n.add(
            "Link",
            f"c{i}",
            bus0=f"b{i}",
            bus1=str(rng.choice(buses)),
            p_nom=100.0,
            eh_role="",
        )
        buses.append(f"b{i}")
    pu = rng.random((6, i + 1)) > 0.3
    n.links_t.p_max_pu = pd.DataFrame(
        pu.astype(float), index=n.snapshots, columns=[f"c{k}" for k in range(i + 1)]
    )
    return n


@pytest.mark.parametrize("seed", range(40))
def test_shutting_a_branch_never_raises_the_credit(seed):
    """The rows always add up. They are those of the hour that decides, which can be another one after the cut,
    so only their sum can be compared."""
    rng = np.random.default_rng(seed)
    n = _random_site(rng)

    def credits():
        f = reserve_margin_facts(n, _cfg())
        rows = reserve_margin_payload(n, f["stash"])["assets"]
        assert sum(r["firm_mw"] for r in rows) == pytest.approx(
            _per(f)["firm_fixed_mw"]
        )
        return _per(f)["firm_fixed_mw"]

    for link in list(n.links_t.p_max_pu.columns):
        before = credits()
        n.links_t.p_max_pu.loc[n.snapshots[int(rng.integers(6))], link] = 0.0
        assert credits() <= before + 1e-9
    n.links_t.p_max_pu.loc[:, :] = 0.0
    assert credits() == 0.0


def _way(n, bus):
    """The cables from a bus down the tree."""
    out = []
    while bus.startswith("b"):
        out.append(f"c{bus[1:]}")
        bus = n.links.at[out[-1], "bus1"]
    return out


# ── stored plans ──────────────────────────────────────────────────────────


def test_only_a_plan_whose_figure_changed_reads_out_of_date():
    def touched(n, cfg=None):
        return "margin_counts_reach" in solve_rules.touching(n, cfg or _cfg())

    assert not touched(_site())
    assert touched(_site(0.0)) and touched(_site([0.0] + [1.0] * 23))
    off = _cfg(None)
    assert not touched(_site(0.0), off)
    off.firm_power_k = 1
    assert touched(_site(0.0), off)
    # Beside an import, a bypass that is open part of the time now counts in those hours.
    n = _site()
    n.add("Link", "bypass", bus0="grid", bus1="site", p_nom=5.0, eh_role="")
    assert not touched(n)
    n.links_t.p_max_pu = pd.DataFrame({"bypass": [0.0] + [1.0] * 23}, index=n.snapshots)
    assert touched(n)
    # A supply that is not there cuts nothing off.
    n = _site(0.0)
    n.generators.at["unit", "active"] = False
    assert not touched(n)


def _campus():
    """The import leads to a bus with a load that is cut off from the critical bus."""
    n = _site()
    n.add("Bus", "campus", carrier="AC")
    n.add("Load", "campus_load", bus="campus", p_set=5.0)
    n.buses["eh_critical"] = n.buses.index == "site"
    n.links.at["poc", "bus1"] = "campus"
    return n


def _over_hydrogen(import_open=1.0, upstream_load=0.0):
    """The hand case with a hydrogen bus between the 70 MW and the import."""
    n = _site()
    n.remove("Link", "cable")
    n.add("Bus", "h2", carrier="H2")
    for name, a, b in (("electrolyser", "far", "h2"), ("turbine", "h2", "grid")):
        n.add("Link", name, bus0=a, bus1=b, p_nom=100.0, carrier="H2", eh_role="")
    n.links.at["poc", "p_max_pu"] = import_open
    if upstream_load:
        n.add("Load", "upstream", bus="grid", p_set=upstream_load)
    return n


@pytest.mark.parametrize("upstream_load", [0.0, 1.0])
@pytest.mark.parametrize("import_open", [1.0, 0.0])
def test_a_supply_that_comes_over_hydrogen_counts_for_what_the_import_passes(
    import_open, upstream_load
):
    n = _over_hydrogen(import_open, upstream_load)
    f = reserve_margin_facts(n, _cfg())
    at_site = SITE + BEHIND * import_open
    firm = at_site / 60 * (60 + upstream_load)  # both loads grow together
    assert _per(f)["firm_fixed_mw"] == pytest.approx(firm)
    assert _asset(f, "unit")["credit_mw"] == pytest.approx(firm - SITE)
    assert (f["cut_off"], f["not_counted"], left_out_messages(f)) == ({}, {}, [])
    assert "margin_counts_reach" in solve_rules.touching(n, _cfg())
    # It needs its outage data where it can reach a load.
    n.add("Carrier", "unknown")
    n.generators.loc["unit", "carrier"] = "unknown"
    n.generators.loc["unit", ["outage_rate_value", "mttr_hours"]] = np.nan
    n.generators.loc["unit", "outage_rate_basis"] = ""
    asked = ["unit"] if import_open or upstream_load else []
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == asked


def test_a_second_fuel_cell_straight_to_the_site_adds_its_own_way():
    n = _over_hydrogen()
    n.add("Link", "second", bus0="h2", bus1="site", p_nom=100.0, eh_role="")
    n.links.at["second", "carrier"] = "H2"
    assert _firm(n) == pytest.approx(SITE + 70 * 0.99)
    n.links.at["second", "p_nom"] = 10.0
    assert _firm(n) == pytest.approx(SITE + BEHIND + 10 * 0.99)
    # The firm-power rule counts it too: it has a way that passes no import.
    period, left_out = _firm_power(n)
    assert "unit" in period["fleet"] and "unit" not in left_out


def test_the_highest_figure_is_that_of_the_hour_that_decides_too():
    n = _site([0.0] * 6 + [1.0] * 18)
    assert _per(reserve_margin_facts(n, _cfg()))["max_achievable_mw"] == pytest.approx(
        SITE
    )


def test_the_losses_on_a_way_over_hydrogen_count():
    n = _over_hydrogen()
    n.links.loc[["electrolyser", "turbine"], "efficiency"] = [0.7, 0.5]
    n.links.at["poc", "p_nom"] = 100.0
    assert _firm(n) == pytest.approx(SITE + 70 * 0.99 * 0.7 * 0.5)


def test_a_load_beyond_the_grid_bus_grows_with_the_one_at_the_site():
    n = _over_hydrogen()
    n.add("Bus", "beyond", carrier="AC")
    n.add("Load", "beyond_load", bus="beyond", p_set=1.0)
    n.add("Link", "feeder", bus0="grid", bus1="beyond", p_nom=5.0, eh_role="")
    assert _firm(n) == pytest.approx((SITE + BEHIND) / 60 * 61)


def test_hydrogen_elsewhere_changes_nothing():
    """All of this unit's way is electrical; the hydrogen elsewhere has nothing to do with it."""
    n = _campus()
    before = _firm(n)
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "electrolyser", bus0="site", bus1="h2", p_nom=5.0, eh_role="")
    assert _firm(n) == pytest.approx(before)


def test_the_firm_power_rule_leaves_such_a_supply_out_with_its_reason():
    n = _over_hydrogen()
    period, left_out = _firm_power(n)
    assert "unit" not in period["fleet"]
    assert left_out["unit"] == firm_power.NO_CREDIT["over_other"]
    assert "margin_counts_reach" in solve_rules.touching(n, _firm_cfg(firm_power_k=1))


def test_a_way_over_hydrogen_straight_to_the_site_is_not_under_the_cap():
    n = _over_hydrogen()
    n.links.at["turbine", "bus1"] = "site"
    assert _firm(n) == pytest.approx(SITE + 70.0 * 0.99)


def test_hydrogen_beside_an_electrical_way_adds_what_it_passes():
    """The unit sends 40 MW over the import and 1 MW over its electrolyser."""
    n = _site()
    n.add("Bus", "h2", carrier="H2")
    for name, a, b in (("electrolyser", "far", "h2"), ("turbine", "h2", "site")):
        n.add("Link", name, bus0=a, bus1=b, p_nom=1.0, carrier="H2", eh_role="")
    assert _firm(n) == pytest.approx(SITE + BEHIND + 1 * 0.99)


@pytest.mark.parametrize("seed", range(25))
def test_hydrogen_on_the_way_without_losses_counts_as_much_as_electricity(seed):
    """Random ways of three supplies over a bus in between, by hydrogen or by electricity."""
    rng = np.random.default_rng(seed)
    n = _site(0.0)
    n.add("Load", "upstream", bus="grid", p_set=float(rng.integers(0, 3)))
    n.links.at["poc", "p_max_pu"] = float(rng.choice([0.0, 0.5, 1.0]))
    for i in range(3):
        n.add("Bus", f"far{i}", carrier="AC")
        n.add("Bus", f"mid{i}", carrier="AC")
        n.add("Generator", f"g{i}", bus=f"far{i}", p_nom=float(rng.integers(5, 60)))
        _outage(n, "generators", f"g{i}", 0.01)
        ends = ("grid", "site", *(f"mid{j}" for j in range(i)))
        for name, a, b in (
            (f"in{i}", f"far{i}", f"mid{i}"),
            (f"out{i}", f"mid{i}", rng.choice(ends)),
        ):
            n.add("Link", name, bus0=a, bus1=b, p_nom=100.0, eh_role="")
            n.links_t.p_max_pu[name] = np.where(rng.random(HOURS) < 0.8, 1.0, 0.0)
    electric = _firm(n)
    n.buses.loc[["mid0", "mid1", "mid2"], "carrier"] = "H2"
    assert _firm(n) == pytest.approx(electric, abs=1e-6)
    n.links.loc[["in0", "in1", "in2"], "efficiency"] = 0.7
    assert _firm(n) <= electric + 1e-6


@pytest.mark.parametrize(
    "profile, share", [(None, 1.0), ([0.5] * 21 + [1.0] * 3, (9 * 0.5 + 3 * 1.0) / 12)]
)
def test_the_net_load_window_averages_as_the_margin_does(profile, share):
    """The window is the second half of the day; the cable is open in its last six hours. The credit is the
    average over the window, and nothing when the cable is shut in all of it."""
    n = _site([0.0] * 18 + [1.0] * 6, imports=False)
    n.generators.at["unit", "p_nom"] = 1.0
    n.add("Generator", "sun", bus="site", carrier="gas", p_nom=20.0)
    _outage(n, "generators", "sun", 0.0)
    n.generators_t.p_max_pu = pd.DataFrame(
        {"sun": [1.0] * 12 + [0.0] * 12}, index=n.snapshots
    )
    if profile:
        n.generators_t.p_max_pu["unit"] = profile
    cfg = _cfg()
    cfg.prm_peak_hours = 12
    payload = reserve_margin_payload(n, reserve_margin_facts(n, cfg)["stash"])
    unit = next(r for r in payload["assets"] if r["name"] == "unit")
    assert unit["derate_net"] == pytest.approx(0.99 * share)
    n.links_t.p_max_pu["cable"] = [1.0] * 12 + [0.0] * 12
    payload = reserve_margin_payload(n, reserve_margin_facts(n, cfg)["stash"])
    unit = next(r for r in payload["assets"] if r["name"] == "unit")
    assert unit["derate_net"] == 0.0


def test_a_link_beside_the_import_that_was_read_otherwise_marks_the_plan():
    def touched(n):
        return "margin_counts_reach" in solve_rules.touching(n, _cfg())

    n = _site()
    n.add("Link", "bypass", bus0="grid", bus1="site", p_nom=5.0, eh_role="")
    assert not touched(n)
    n.links_t[ATTR] = pd.DataFrame({"bypass": [0.0] * HOURS}, index=n.snapshots)
    assert touched(n)
    # A second port that is fed, and the same port without an efficiency.
    n = _site()
    n.add("Bus", "aux", carrier="AC")
    n.add("Link", "bypass", bus0="grid", bus1="aux", bus2="site", p_nom=5.0, eh_role="")
    n.links.at["bypass", "efficiency2"] = 1.0
    assert not touched(n)
    n.links.at["bypass", "efficiency2"] = 0.0
    assert touched(n)


def test_a_profile_is_averaged_over_the_hours_with_an_open_cable():
    n = _site([0.0] * 18 + [1.0] * 6, imports=False)
    n.generators_t.p_max_pu = pd.DataFrame(
        {"unit": [0.0] * 18 + [1.0] * 6}, index=n.snapshots
    )
    unit = _asset(reserve_margin_facts(n, _cfg()), "unit")
    assert unit["derate"] == pytest.approx(0.99 * 6 / 24)


def test_the_net_load_leaves_out_what_a_shut_cable_holds_back():
    """The unit could give 20 MW in the first half, but its cable opens for the second, where it gives 10."""
    n = _site([0.0] * 12 + [1.0] * 12, imports=False)
    n.generators.at["unit", "p_nom"] = 20.0
    n.generators_t.p_max_pu = pd.DataFrame(
        {"unit": [1.0] * 12 + [0.5] * 12}, index=n.snapshots
    )
    stash = reserve_margin_facts(n, _cfg())["stash"]
    (period,) = reserve_margin_payload(n, stash)["by_period"]
    assert period["net_window"]["net_peak_mw"] == pytest.approx(60.0)


def _firm_power(n):
    for i in range(4):  # enough at the site that the rule can hold without the unit
        n.add("Generator", f"spare{i}", bus="site", carrier="gas", p_nom=40.0)
    f = firm_power.facts(n, _firm_cfg(firm_power_k=1))
    (period,) = f["periods"].values()
    return period, {r["name"]: r["reason"] for r in f["not_credited"]}


def test_two_direct_cables_that_take_turns_count_for_the_firm_power_rule():
    n = _site()  # its cable to the grid bus stays open
    for name, open_ in (
        ("am", [1.0] * 12 + [0.0] * 12),
        ("pm", [0.0] * 12 + [1.0] * 12),
    ):
        n.add("Link", name, bus0="far", bus1="site", p_nom=100.0, eh_role="")
        n.links_t.p_max_pu[name] = open_
    period, left_out = _firm_power(n)
    assert "unit" in period["fleet"] and "unit" not in left_out
    # One hour without either: behind the import in that hour, so it doesn't count.
    n.remove("Generator", [f"spare{i}" for i in range(4)])
    n.links_t.p_max_pu.loc[n.snapshots[0], "am"] = 0.0
    period, left_out = _firm_power(n)
    assert "unit" not in period["fleet"]
    assert left_out["unit"] == firm_power.NO_CREDIT["behind_import"]


def test_a_load_reached_through_an_import_beside_the_site_is_no_way_for_firm_power():
    period, left_out = _firm_power(_campus())
    assert left_out["unit"] == firm_power.NO_CREDIT["cut_off"]


def test_a_branch_that_comes_later_marks_the_plan_only_when_it_is_shut_in_its_own_period():
    n = _site()
    n.set_snapshots(pd.MultiIndex.from_product([(2030, 2035), n.snapshots]))
    n.investment_periods = [2030, 2035]
    n.add(
        "Link",
        "later",
        bus0="grid",
        bus1="site",
        p_nom=5.0,
        eh_role="",
        build_year=2035,
        lifetime=50,
    )
    n.add(
        "Line",
        "line",
        bus0="far",
        bus1="grid",
        x=0.1,
        s_nom=50.0,
        build_year=2035,
        lifetime=50,
    )
    cfg = _cfg()
    assert "margin_counts_reach" not in solve_rules.touching(n, cfg)
    n.lines_t.s_max_pu = pd.DataFrame({"line": [1.0] * 47 + [0.0]}, index=n.snapshots)
    assert "margin_counts_reach" in solve_rules.touching(n, cfg)
