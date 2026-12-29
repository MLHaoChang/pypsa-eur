"""The reserve margin does not ask for outage data of a supply that no ``grid_import`` Link lets in.

A supply whose import has no capacity in any hour earns no firm credit whatever its outage rate, so a
missing rate is no reason to refuse the margin. It is named as not counted instead. One hour in which the
import can carry power, or a second way to the site, brings the question back.
"""

from __future__ import annotations

import math
import queue

import pytest

from services.adequacy.rare_outages import SEVERAL
from services.solver.adequacy import not_counted_message
from services.solver_service import _wrap_with_reserve_margin, reserve_margin_facts
from services.validation_service import _check_reserve_margin
from tests.test_adequacy_margin_loop import _poll
from tests.test_margin_import_cap import (
    _asset,
    _cfg,
    _loop_setup,
    _net,
    _per,
    _series,
    _two_periods,
)

UNPRICEABLE = "reserve_margin_unpriceable_assets"
NOT_COUNTED = "reserve_margin_supply_not_counted"


def _no_data(n, name="up", comp="generators"):
    df = getattr(n, comp)
    df.at[name, "outage_rate_value"] = math.nan
    df.at[name, "outage_rate_basis"] = ""
    df.at[name, "mttr_hours"] = math.nan
    # A carrier with no class average either: nothing at all is known.
    n.add("Carrier", "import supply")
    df.at[name, "carrier"] = "import supply"
    return n


def _open(n, link="poc"):
    n.links.at[link, "p_max_pu"] = 0.0
    return n


def _codes(n):
    return {i.code: i for i in _check_reserve_margin(n, _cfg())}


def test_a_supply_behind_an_open_import_needs_no_outage_data():
    f = reserve_margin_facts(_open(_no_data(_net())), _cfg())
    assert f["unpriceable"] == []
    assert f["not_counted"] == {"up": ["poc"]}
    row = _asset(f, "up")
    assert row["derate"] == 0.0 and row["source"] == "missing"
    assert _per(f)["firm_fixed_mw"] == 0.0


def test_it_is_named_as_not_counted_in_the_checks_and_in_the_solve_log():
    n = _open(_no_data(_net()))
    issue = _codes(n)[NOT_COUNTED]
    assert UNPRICEABLE not in _codes(n)
    assert issue.severity == "warning"
    assert "up" in issue.message and "poc" in issue.message
    n.generators["marginal_cost"] = 1.0
    n.optimize.create_model()
    log = queue.SimpleQueue()
    _wrap_with_reserve_margin(n, None, _cfg(), log_queue=log)(n, n.snapshots)
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    assert any(issue.message in x for x in lines), lines


def test_the_text_for_one_supply_and_for_several():
    assert not_counted_message({"mainland_supply": ["subsea_tie"]}) == (
        "The reserve margin leaves out supply that cannot reach the site: “mainland_supply” (behind "
        "“subsea_tie”). This grid import carries no power in any hour when the supply could run, so the "
        "supply needs no outage data. If it should count, let the import carry power in those hours and "
        "enter outage data for the supply."
    )
    several = not_counted_message({f"s{i}": ["a", "b"] for i in range(7)})
    assert (
        "“s4” (behind “a”, “b”) and 2 more. These grid imports carry no power in any hour when"
        in several
    )
    assert (
        "the supplies could run, so the supplies need no outage data. If they should count"
        in several
    )
    assert several.endswith(
        "let the imports carry power in those hours and enter outage data for the supplies."
    )
    assert "s5" not in several
    assert "“e”, “f”" not in not_counted_message({"s": list("abcdef")})
    assert "“e” and 1 more)" in not_counted_message({"s": list("abcdef")})
    assert "“d”, “e”)" in not_counted_message({"s": list("abcde")})


def test_the_other_supply_is_credited_as_if_the_open_one_were_not_there():
    n = _open(_no_data(_net()))
    n.add("Generator", "local", bus="site", carrier="gas", p_nom=50.0)
    n.generators.loc["local", ["outage_rate_value", "mttr_hours"]] = [0.05, 10.0]
    n.generators.at["local", "outage_rate_basis"] = "FOR"
    with_it = _per(reserve_margin_facts(n, _cfg()))
    n.remove("Generator", "up")
    alone = _per(reserve_margin_facts(n, _cfg()))
    for key in ("firm_fixed_mw", "max_achievable_mw", "required_mw"):
        assert with_it[key] == pytest.approx(alone[key])


@pytest.mark.parametrize(
    "shut",
    [
        lambda n: n.links.__setitem__("p_nom", 0.0),
        lambda n: n.links.__setitem__("efficiency", 0.0),
        lambda n: n.links.__setitem__("active", False),
    ],
)
def test_every_way_an_import_carries_nothing_counts(shut):
    n = _no_data(_net())
    shut(n)
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == []


# ── where the data is still needed ────────────────────────────────────────


def test_an_import_open_in_all_but_one_hour_still_needs_the_data():
    n = _no_data(_net())
    n.links_t.p_max_pu["poc"] = [0.0, 0.0, 0.5, 0.0]
    f = reserve_margin_facts(n, _cfg())
    assert f["unpriceable"] == ["up"] and f["not_counted"] == {}


def test_a_second_import_that_carries_power_still_needs_the_data():
    n = _open(_no_data(_net(links=(("poc", 40.0, 0.002), ("poc_b", 5.0, 0.002)))))
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_a_bypass_that_carries_power_in_one_hour_still_needs_the_data():
    n = _open(_no_data(_net()))
    n.add("Link", "bypass", bus0="grid", bus1="site", p_nom=5.0, carrier="AC")
    n.links_t.p_max_pu["bypass"] = [0.0, 1.0, 0.0, 0.0]
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_an_import_shut_in_the_first_period_only_still_needs_the_data():
    n, _ = _two_periods(_no_data(_net()))
    n.links.at["poc", "build_year"] = 2035
    n.links.at["poc", "lifetime"] = 100
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_a_supply_with_a_site_side_connection_still_needs_the_data():
    n = _open(_no_data(_net()))
    n.generators.at["up", "bus"] = "site"
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_an_import_whose_schedule_opens_it_later_still_needs_the_data(monkeypatch):
    import numpy as np

    from services.adequacy import energization

    n = _no_data(_net())
    monkeypatch.setattr(
        energization, "energization_mw", lambda n, lk: np.array([0.0, 0.0, 0.0, 10.0])
    )
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]
    monkeypatch.setattr(energization, "energization_mw", lambda n, lk: np.zeros(4))
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == []


def test_a_schedule_the_solve_does_not_read_shuts_nothing(monkeypatch):
    """The solve skips the schedule of an import without a size, and may then build one."""
    import numpy as np

    from services.adequacy import energization

    monkeypatch.setattr(energization, "energization_mw", lambda n, lk: np.zeros(4))
    n = _no_data(_net(links=(("poc", 0.0, 0.002),)))
    n.links.at["poc", "p_nom_extendable"] = True
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_an_extendable_supply_is_still_refused():
    n = _open(_no_data(_net()))
    n.generators.at["up", "p_nom_extendable"] = True
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_a_wrong_rate_that_was_entered_is_still_refused():
    n = _open(_net())
    n.generators.at["up", "outage_rate_value"] = 1.5
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_only_the_hours_being_solved_are_read():
    n, _ = _two_periods(_no_data(_net()))
    n.links_t.p_max_pu["poc"] = [0.0] * 4 + [1.0] * 4
    first, second = n.snapshots[:4], n.snapshots[4:]
    assert reserve_margin_facts(n, _cfg(), first)["unpriceable"] == []
    assert reserve_margin_facts(n, _cfg(), second)["unpriceable"] == ["up"]
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_a_battery_that_shares_the_supplys_name_is_judged_on_its_own():
    n = _open(_no_data(_net()))
    n.add("StorageUnit", "up", bus="site", carrier="AC", p_nom=5.0, max_hours=4.0)
    f = reserve_margin_facts(n, _cfg())
    assert f["unpriceable"] == ["up"] and f["not_counted"] == {"up": ["poc"]}


def test_a_supply_with_outage_data_is_not_named():
    f = reserve_margin_facts(_open(_net()), _cfg())
    assert f["not_counted"] == {} and f["unpriceable"] == []
    assert NOT_COUNTED not in _codes(_open(_net()))


def test_only_the_supply_without_data_is_named():
    n = _open(_no_data(_net(up=(("up", 100.0, 0.01), ("known", 50.0, 0.01)))))
    f = reserve_margin_facts(n, _cfg())
    assert f["not_counted"] == {"up": ["poc"]} and f["unpriceable"] == []


def test_nothing_is_logged_when_every_supply_counts():
    lines = []
    reserve_margin_facts(_net(), _cfg(), emit=lines.append)
    assert not [x for x in lines if "leaves out" in x]


def test_a_refused_supply_has_no_asset_row():
    f = reserve_margin_facts(_no_data(_net()), _cfg())
    assert f["unpriceable"] == ["up"] and f["stash"]["assets"] == []


@pytest.mark.parametrize("most, unpriceable", [(50.0, ["up"]), (0.0, [])])
def test_an_import_the_solve_sizes_counts_at_what_it_may_become(most, unpriceable):
    n = _no_data(_net(links=(("poc", 0.0, 0.002),)))
    n.links.at["poc", "p_nom_extendable"] = True
    n.links.at["poc", "p_nom_max"] = most
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == unpriceable


@pytest.mark.parametrize("kind", ["forward", "reverse"])
@pytest.mark.parametrize("best, unpriceable", [(1.0, ["up"]), (0.0, [])])
def test_every_kind_of_way_round_is_read_at_its_best_hour(kind, best, unpriceable):
    n = _open(_no_data(_net()))
    hours = [0.0, best, 0.0, 0.0]
    if kind == "forward":
        n.add("Link", "round", bus0="grid", bus1="site", p_nom=5.0, carrier="AC")
        n.links_t.p_max_pu["round"] = hours
    else:
        n.add("Link", "round", bus0="site", bus1="grid", p_nom=5.0, carrier="AC")
        n.links.at["round", "p_max_pu"] = 0.0
        n.links_t.p_min_pu["round"] = [-h for h in hours]
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == unpriceable


@pytest.mark.parametrize("active, unpriceable", [(True, ["up"]), (False, [])])
def test_a_line_or_transformer_round_the_import_counts_as_open(active, unpriceable):
    for comp in ("Line", "Transformer"):
        n = _open(_no_data(_net()))
        n.add(comp, "round", bus0="grid", bus1="site", s_nom=5.0, x=0.1, active=active)
        assert reserve_margin_facts(n, _cfg())["unpriceable"] == unpriceable, comp


@pytest.mark.parametrize("rating", [{"s_nom": 0.0}, {"s_nom": 5.0, "s_max_pu": 0.0}])
@pytest.mark.parametrize("comp", ["Line", "Transformer"])
def test_a_line_or_transformer_rated_zero_is_no_way_round(comp, rating):
    """The solve sends nothing through it (GK A (74), GK A2 (14))."""
    n = _open(_no_data(_net()))
    n.add(comp, "round", bus0="grid", bus1="site", x=0.1, **rating)
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == []


@pytest.mark.parametrize("bus0, bus1", [("grid", "site"), ("site", "grid")])
@pytest.mark.parametrize("comp", ["Line", "Transformer"])
def test_a_line_or_transformer_is_open_from_either_end(comp, bus0, bus1):
    n = _open(_no_data(_net()))
    n.add(comp, "round", bus0=bus0, bus1=bus1, x=0.1, s_nom=5.0)
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_a_supply_that_reaches_a_critical_bus_without_a_load_still_needs_the_data():
    n = _open(_no_data(_net()))
    n.add("Bus", "hall", carrier="AC")
    n.add("Link", "feeder", bus0="grid", bus1="hall", p_nom=5.0, carrier="AC")
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == []
    n.buses["eh_critical"] = n.buses.index == "hall"
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def _second_import(n, **attrs):
    n.add("Link", "second", p_nom=30.0, carrier="AC", **attrs)
    n.links.at["second", "eh_role"] = "grid_import"
    return n


@pytest.mark.parametrize(
    "bus0, bus1, unpriceable", [("site", "grid", ["up"]), ("grid", "site", [])]
)
def test_an_import_that_runs_backwards_feeds_its_bus0_only(bus0, bus1, unpriceable):
    n = _second_import(_open(_no_data(_net())), bus0=bus0, bus1=bus1, p_max_pu=0.0)
    n.links_t.p_min_pu["second"] = [0.0, 0.0, -0.5, 0.0]
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == unpriceable


@pytest.mark.parametrize("cell, unpriceable", [(5.0, ["up"]), (0.0, [])])
def test_a_way_round_through_hydrogen_still_needs_the_data(cell, unpriceable):
    n = _open(_no_data(_net()))
    n.add("Carrier", "H2")
    n.add("Bus", "h2", carrier="H2")
    n.add(
        "Link",
        "electrolyser",
        bus0="grid",
        bus1="h2",
        p_nom=50.0,
        carrier="H2",
        efficiency=0.7,
    )
    n.add(
        "Link",
        "fuel_cell",
        bus0="h2",
        bus1="site",
        p_nom=cell,
        carrier="H2",
        efficiency=0.5,
    )
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == unpriceable


@pytest.mark.parametrize("share, unpriceable", [(0.5, ["up"]), (0.0, []), (-0.5, [])])
def test_every_port_of_the_import_is_read(share, unpriceable):
    n = _no_data(_net())
    n.links.at["poc", "efficiency"] = 0.0
    n.links["bus2"] = "site"
    n.links["efficiency2"] = share
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == unpriceable


def test_a_port_that_draws_power_is_a_way_in():
    """Compression power: the plant's third port draws from the grid what the site's port needs."""
    n = _open(_no_data(_net()))
    n.add("Bus", "gas", carrier="gas")
    n.add(
        "Link",
        "plant",
        bus0="gas",
        bus1="site",
        bus2="grid",
        p_nom=5.0,
        efficiency=0.5,
        efficiency2=-0.1,
    )
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_a_port_with_an_efficiency_of_zero_is_no_way_in():
    n = _open(_no_data(_net()))
    n.add("Bus", "far", carrier="AC")
    n.links["bus2"] = ""
    n.links["efficiency2"] = 1.0
    n.add(
        "Link",
        "idle_port",
        bus0="far",
        bus1="site",
        bus2="grid",
        efficiency2=0.0,
        p_nom=5.0,
        carrier="AC",
    )
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == []


def test_two_links_with_a_blank_port_are_not_joined_by_it():
    n = _open(_no_data(_net()))
    for bus in ("far", "store"):
        n.add("Bus", bus, carrier="AC")
    n.add("Link", "out", bus0="grid", bus1="far", p_nom=5.0, carrier="AC")
    n.add(
        "Link",
        "both_ways",
        bus0="site",
        bus1="store",
        p_nom=5.0,
        p_min_pu=-1.0,
        carrier="AC",
    )
    n.links["bus2"] = ""
    n.links["efficiency2"] = 1.0
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == []


def test_hours_that_never_meet_open_nothing():
    n = _no_data(_net())
    n.links_t.p_max_pu["poc"] = [1.0, 1.0, 0.0, 0.0]
    n.links_t.efficiency["poc"] = [0.0, 0.0, 1.0, 1.0]
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == []


def test_a_load_beside_the_supply_still_needs_the_data():
    n = _open(_no_data(_net()))
    n.add("Load", "village", bus="grid", p_set=2.0)
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


def test_a_supply_with_no_way_to_a_load_needs_no_data():
    n = _net()
    n.add("Bus", "alone", carrier="AC")
    n.add("Generator", "far", bus="alone", carrier="gas", p_nom=5.0)
    f = reserve_margin_facts(_no_data(n, "far"), _cfg())
    assert f["unpriceable"] == [] and f["not_counted"] == {"far": []}


def test_a_supply_on_an_island_with_its_own_load_still_needs_the_data():
    n = _net()
    n.add("Bus", "alone", carrier="AC")
    n.add("Generator", "far", bus="alone", carrier="gas", p_nom=5.0)
    n.add("Load", "own", bus="alone", p_set=1.0)
    assert reserve_margin_facts(_no_data(n, "far"), _cfg())["unpriceable"] == ["far"]


def test_a_supply_and_a_battery_of_one_name_are_both_named():
    n = _open(_no_data(_net()))
    n.add("Bus", "grid2", carrier="AC")
    _second_import(n, bus0="grid2", bus1="site", p_max_pu=0.0)
    n.add("StorageUnit", "up", bus="grid2", carrier="AC", p_nom=5.0, max_hours=4.0)
    f = reserve_margin_facts(n, _cfg())
    assert f["unpriceable"] == [] and f["not_counted"] == {"up": ["poc", "second"]}


def test_a_supply_gone_before_the_import_opens_needs_no_data():
    n, _ = _two_periods(_no_data(_net()))
    n.links_t.p_max_pu["poc"] = [0.0] * 4 + [1.0] * 4
    n.generators.at["up", "build_year"] = 2025
    n.generators.at["up", "lifetime"] = 6
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == []


def test_a_second_way_in_through_other_imports_still_needs_the_data():
    n = _open(_no_data(_net()))
    n.add("Bus", "mid", carrier="AC")
    n.add("Link", "l1", bus0="grid", bus1="mid", p_nom=5.0, carrier="AC")
    n.add("Link", "l2", bus0="mid", bus1="site", p_nom=5.0, carrier="AC")
    n.links.loc[["l1", "l2"], "eh_role"] = "grid_import"
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["up"]


@pytest.mark.parametrize("rating, unpriceable", [(1.0, ["up"]), (0.0, [])])
def test_a_supply_one_step_upstream_is_judged_at_the_import(rating, unpriceable):
    n = _no_data(_net())
    n.add("Bus", "far", carrier="AC")
    n.add("Link", "feed", bus0="far", bus1="grid", p_nom=50.0, carrier="AC")
    n.generators.at["up", "bus"] = "far"
    n.links.at["poc", "p_max_pu"] = rating
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == unpriceable


@pytest.mark.parametrize(
    "rate, unpriceable", [(0.0, []), (1.0, ["far"]), (1.5, ["far"])]
)
def test_a_batterys_entered_rate_is_judged_as_before(rate, unpriceable):
    n = _open(_net())
    n.add("StorageUnit", "far", bus="grid", carrier="AC", p_nom=5.0, max_hours=4.0)
    n.storage_units.loc["far", ["outage_rate_value", "mttr_hours"]] = [rate, 10.0]
    n.storage_units["outage_rate_basis"] = "FOR"
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == unpriceable


# ── chains, storage ───────────────────────────────────────────────────────


@pytest.mark.parametrize("open_link", ["l1", "l2"])
def test_one_open_link_of_a_chain_is_enough(open_link):
    n = _open(_no_data(_series()), open_link)
    f = reserve_margin_facts(n, _cfg())
    assert f["unpriceable"] == []
    assert f["not_counted"] == {"up": [open_link]}


def test_a_battery_behind_an_open_import_needs_no_outage_data():
    n = _open(_net())
    n.add("StorageUnit", "far", bus="grid", carrier="AC", p_nom=5.0, max_hours=4.0)
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == []
    n.links.at["poc", "p_max_pu"] = 1.0
    assert reserve_margin_facts(n, _cfg())["unpriceable"] == ["far"]


# ── the shipped microgrids, and the loop ──────────────────────────────────


@pytest.mark.parametrize("template", ["eh_microgrid", "eh_microgrid_staged"])
def test_the_shipped_microgrid_has_no_unpriceable_asset(template):
    from project_templates import eh_templates as T

    f = reserve_margin_facts(T.BUILDERS[template](), _cfg())
    assert f["unpriceable"] == []
    assert f["not_counted"] == {"mainland_supply": ["subsea_tie"]}


@pytest.mark.parametrize("template", ["eh_microgrid", "eh_microgrid_staged"])
def test_no_typed_rate_would_change_the_shipped_microgrids_margin(template):
    from project_templates import eh_templates as T

    def periods(rate=None):
        n = T.BUILDERS[template]()
        if rate is not None:
            cols = ["outage_rate_value", "mttr_hours"]
            n.generators.loc["mainland_supply", cols] = [rate, 24.0]
            n.generators.at["mainland_supply", "outage_rate_basis"] = "FOR"
        f = reserve_margin_facts(n, _cfg(0.15))
        assert f["unpriceable"] == []
        keys = ("firm_fixed_mw", "max_achievable_mw", "required_mw", "peak_mw")
        return {p: [v[k] for k in keys] for p, v in f["stash"]["periods"].items()}

    assert periods() == periods(0.0) == periods(0.01) == periods(0.5) == periods(0.99)


def test_the_margin_loop_runs_on_the_shipped_microgrid(client, install_network):
    from project_templates import eh_templates as T

    _loop_setup(client, install_network, T.BUILDERS["eh_microgrid"]())
    r = client.post(
        "/api/results/margin_loop",
        json={"target_lole_h": 3.0, "draws": 50, "seed": 1, "max_solves": 2},
    )
    assert r.status_code in (200, 202), r.text
    body = _poll(client)
    # It runs and finds the plan: 0 h short in 50 runs. Those show no moment with
    # several gensets out, and only that keeps it from "met" (E4-39).
    assert body["status"] == "not_confident", body
    nearest = body["nearest"]
    assert nearest["lever_value"] > 0 and nearest["mc"]["lole_hours"] == 0.0
    assert nearest["mc"]["by_period"]["ALL"]["drawn_lole_ci"] == [0.0, 0.0]
    assert nearest["mc"]["goal"]["held_by"] == [SEVERAL]


def test_the_report_lists_the_supply_at_zero_firm_mw():
    from services.adequacy.report import reserve_margin_payload

    n = _open(_no_data(_net()))
    out = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])
    row = next(a for a in out["assets"] if a["name"] == "up")
    assert row["firm_mw"] == 0.0 and row["derate"] == 0.0
