"""The reserve margin counts a battery as the reliability simulation does after a failure (BATTERY-RELIEF).

By hand (GK A2 on the plan): 60 MW from the grid, a peak of 80 MW, a battery of 25 MW without a control and a margin of
10 %. The battery shaves the planned peak, but the reserve above it must come from the others: 88 MW.
"""

from __future__ import annotations

import json
import queue
import random

import numpy as np
import pandas as pd
import pytest

from services.adequacy.grid_connection import CONTROLLED, HELD, OFF_GRID, UNKNOWN
from services.adequacy.report import reserve_margin_payload
from services.solver import solve_rules
from services.solver.adequacy import reserve_margin_facts
from services.solver.diagnostics import _diagnose_infeasibility
from services.solver.margin_batteries import not_counted_text
from services.solver_service import _wrap_with_reserve_margin
from services.validation_service import _check_reserve_margin
from tests.test_margin_import_cap import _asset, _cfg, _net, _outage, _per

STATED = {
    "relief_control": "automatic",
    "relief_protects": '["poc"]',
    "relief_response_s": 1.0,
    "relief_failure_on_demand": 0.1,
}


def _battery(n, name="bat", mw=25.0, *, bus="site", control=None, **more):
    n.add("StorageUnit", name, bus=bus, carrier="battery", p_nom=mw, max_hours=4.0)
    _outage(n, "storage_units", name, 0.0)
    for field, value in {**(control or {}), **more}.items():
        if field not in n.storage_units:
            n.storage_units[field] = (
                np.nan
                if isinstance(value, (int, float))
                else pd.Series("", n.storage_units.index, dtype=object)
            )
        n.storage_units.at[name, field] = value


def stated(n):
    """``n`` with a control on every battery that watches every grid import and never fails: each counts in full."""
    links = [str(x) for x in n.links.index[n.links["eh_role"].eq("grid_import")]]
    control = {
        **STATED,
        "relief_protects": json.dumps(links),
        "relief_failure_on_demand": 0.0,
    }
    for field, value in control.items():
        n.storage_units[field] = value
    return n


def _hub(load=80.0, **battery):
    n = _net(site_load=load, up=(("grid", 1000.0, 0.0),), links=(("poc", 60.0, 0.0),))
    _battery(n, **battery)
    return n


def _derate(n, name="bat", P="ALL", cfg=None):
    return _asset(reserve_margin_facts(n, cfg or _cfg()), name, P)["derate"]


@pytest.mark.parametrize(
    "control, credit",
    [
        (None, 0.0),
        ({"relief_control": "none"}, 0.0),
        ({**STATED, "relief_response_s": np.nan}, 0.0),
        ({**STATED, "relief_protects": '["other"]'}, 0.0),
        ({**STATED, "relief_failure_on_demand": 0.0}, 1.0),
        (STATED, 0.9),
        ({**STATED, "relief_failure_on_demand": 1.0}, 0.0),
    ],
)
def test_the_credit_follows_the_stated_control(control, credit):
    n = _hub(control=control)
    assert _derate(n) == pytest.approx(credit)
    assert _per(reserve_margin_facts(n, _cfg()))["firm_fixed_mw"] == pytest.approx(
        60 + 25 * credit
    )


def test_the_control_comes_on_top_of_outages_and_duration():
    n = _hub(control=STATED)
    n.storage_units.at["bat", "max_hours"] = 2.0
    _outage(n, "storage_units", "bat", 0.02)
    assert _derate(n) == pytest.approx(0.98 * 0.5 * 0.9)


def _solved(n, cfg):
    n.add(
        "Generator",
        "new",
        bus="site",
        carrier="gas",
        p_nom_extendable=True,
        capital_cost=1000.0,
        p_nom_max=500.0,
    )
    _outage(n, "generators", "new", 0.0)
    log = queue.Queue()
    status = n.optimize(
        solver_name="highs",
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg, log),
    )
    return status, [log.get() for _ in range(log.qsize())]


@pytest.mark.parametrize("control, others", [(None, 88.0), (STATED, 88.0 - 22.5)])
def test_the_reserve_above_the_peak_comes_from_what_starts_after_a_failure(
    control, others
):
    n = _hub(control=control, state_of_charge_initial=100.0)
    (_ok, _cond), _log = _solved(n, _cfg(0.1))
    assert 60.0 + n.generators.at["new", "p_nom_opt"] == pytest.approx(others)
    (period,) = reserve_margin_payload(n, n._reserve_margin_targets)["by_period"]
    assert period["firm_mw"] == pytest.approx(88.0) and period["met"]


def test_a_held_battery_can_still_shave_the_planned_peak():
    """Without a margin 60 + 25 MW carry the 80 MW and nothing is built: the rule touches the margin only."""
    n = _hub(state_of_charge_initial=100.0)
    _solved(n, _cfg(None))
    assert n.generators.at["new", "p_nom_opt"] == pytest.approx(0.0, abs=1e-6)


def test_a_connection_that_is_not_known_counts_no_battery():
    n = _hub()
    n.links.at["poc", "eh_role"] = ""
    n.links.at["poc", "carrier"] = "import"
    n.buses.at["site", "eh_critical"] = False
    n.add("Generator", "supply", bus="grid", carrier="grid_import", p_nom=1.0)
    _outage(n, "generators", "supply", 0.0)
    f = reserve_margin_facts(n, _cfg())
    use = f["stash"]["batteries"]["uses"][0]
    assert use["use"] == UNKNOWN and _asset(f, "bat")["derate"] == 0.0


def test_off_the_grid_the_battery_counts_in_full():
    n = _hub()
    n.remove("Link", "poc")
    f = reserve_margin_facts(n, _cfg())
    assert _asset(f, "bat")["derate"] == 1.0
    assert f["stash"]["batteries"]["uses"][0]["use"] == OFF_GRID


def test_a_battery_on_the_grid_side_is_not_held():
    n = _hub()
    _battery(n, "far", 10.0, bus="grid")
    assert _derate(n, "far") == 1.0


def test_without_a_battery_nothing_is_added():
    n = _hub()
    n.remove("StorageUnit", "bat")
    f = reserve_margin_facts(n, _cfg())
    assert "batteries" not in f["stash"]
    payload = reserve_margin_payload(n, f["stash"])
    assert "batteries" not in payload and "battery_note" not in payload


def _two_connections(**control):
    n = _net(
        site_load=80.0,
        up=(("grid", 1000.0, 0.0),),
        links=(("poc", 60.0, 0.0), ("second", 60.0, 0.0)),
    )
    _battery(n, control={**STATED, **control})
    return n


def test_a_control_for_one_of_two_connections_does_not_count():
    assert _derate(_two_connections()) == 0.0
    assert _derate(
        _two_connections(relief_protects='["poc", "second"]')
    ) == pytest.approx(0.9)
    n = _two_connections()
    n.links["physical_connection"] = "one cable"
    assert _derate(n) == pytest.approx(0.9)


def _years(n, years=(2030, 2040)):
    hours = pd.date_range("2030-01-01", periods=4, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([years, hours]))
    n.set_investment_periods(list(years))
    return n


def test_each_period_has_its_own_connections():
    """The second connection arrives in 2040, and the control does not watch it."""
    n = _years(_two_connections())
    n.links.at["second", "build_year"] = 2040
    assert _derate(n, P=2030) == pytest.approx(0.9)
    assert _derate(n, P=2040) == 0.0
    (use,) = reserve_margin_facts(n, _cfg())["stash"]["batteries"]["uses"]
    assert (
        use["use"] == HELD and "2040" in use["reason"] and "2030" not in use["reason"]
    )


def test_before_the_connection_the_site_is_off_the_grid():
    n = _years(_hub())
    n.links.at["poc", "build_year"] = 2040
    assert (_derate(n, P=2030), _derate(n, P=2040)) == (1.0, 0.0)


def _no_credit_for_the_grid(n):
    """The grid can feed the connection, with a plant the plan still has to size."""
    n.generators.loc["grid", ["p_nom", "p_nom_extendable"]] = [0.0, True]


@pytest.mark.parametrize("biggest, credit", [(100.0, 0.0), (0.0, 1.0)])
def test_a_connection_to_be_sized_is_in_use_when_it_can_be_built(biggest, credit):
    n = _hub()
    n.links.loc["poc", ["p_nom", "p_nom_extendable", "p_nom_max"]] = [
        0.0,
        True,
        biggest,
    ]
    _no_credit_for_the_grid(n)
    assert _derate(n) == credit


def test_an_old_result_does_not_decide_whether_the_connection_is_in_use():
    n = _hub()
    n.links.loc["poc", ["p_nom", "p_nom_extendable"]] = [0.0, True]
    n.links.at["poc", "p_nom_opt"] = 0.0
    _no_credit_for_the_grid(n)
    assert _derate(n) == 0.0


@pytest.mark.parametrize("control", [None, STATED])
def test_stages_of_a_connection_and_a_battery_count_as_their_original(control):
    """With limits per period the solve works on "poc@2040" and "bat@2040"; the check before it on the originals."""
    from services.vintage_service import apply_vintage_bounds

    n = _years(_hub(control=control))
    n.links.at["poc", "p_nom_extendable"] = True
    n.links.at["poc", "p_nom"] = 0.0
    n.storage_units.at["bat", "p_nom_extendable"] = True
    _no_credit_for_the_grid(n)
    n.meta["vintage_bounds"] = {
        "Link": {"poc": {"2040": {"p_nom_max": 50.0}}},
        "StorageUnit": {
            "bat": {"2030": {"p_nom_max": 9.0}, "2040": {"p_nom_max": 9.0}}
        },
    }
    later = 0.9 if control else 0.0
    assert (_derate(n, P=2030), _derate(n, P=2040)) == (1.0, pytest.approx(later))
    apply_vintage_bounds(n, [], lambda _t: None)
    assert "poc@2040" in n.links.index
    assert _derate(n, "bat@2030", 2030) == 1.0
    assert _derate(n, "bat@2030", 2040) == pytest.approx(later)
    assert _derate(n, "bat@2040", 2040) == pytest.approx(later)
    uses = reserve_margin_facts(n, _cfg())["stash"]["batteries"]["uses"]
    assert [u["battery"] for u in uses] == ["bat"]


def test_a_connection_that_nothing_can_feed_leaves_the_site_off_the_grid():
    n = _hub()
    n.remove("Generator", "grid")
    facts = reserve_margin_facts(n, _cfg())
    assert _derate(n) == 1.0
    assert _per(facts)["firm_fixed_mw"] == 25.0  # the battery; none from the connection
    (note,) = facts["stash"]["batteries"]["notes"]
    assert note == (
        "“poc” brings nothing: no supply on the grid side has an open connection to “grid”. The site is treated as "
        "off the grid, so “bat” counts in full. If the grid does supply this site, add its supply or open the "
        "connection on its way."
    )


def test_a_grid_supply_that_starts_later_feeds_the_connection_from_then_on():
    n = _years(_hub())
    n.generators.at["grid", "build_year"] = 2040
    facts = reserve_margin_facts(n, _cfg())
    # The battery alone in 2030, the connection alone in 2040.
    assert [_derate(n, P=P) for P in (2030, 2040)] == [1.0, 0.0]
    assert [_per(facts, P)["firm_fixed_mw"] for P in (2030, 2040)] == [25.0, 60.0]


def test_the_network_is_only_read():
    n = _hub()
    before = n.links.copy(), dict(n.meta)
    reserve_margin_facts(n, _cfg())
    pd.testing.assert_frame_equal(n.links, before[0])
    assert dict(n.meta) == before[1]


def test_the_solve_and_the_result_agree_behind_a_narrow_branch():
    """10 MW of the battery fit through its cable: controlled, 10 x 0.9 = 9 MW count; held, none."""
    for control, firm in ((None, 60.0), (STATED, 69.0)):
        n = _hub(control=control)
        n.add("Bus", "yard", carrier="AC")
        n.storage_units.at["bat", "bus"] = "yard"
        n.add(
            "Link",
            "feeder",
            bus0="yard",
            bus1="site",
            p_nom=10.0,
            p_min_pu=-1.0,
            carrier="AC",
            eh_role="",
        )
        f = reserve_margin_facts(n, _cfg())
        assert _per(f)["firm_fixed_mw"] == pytest.approx(firm)
        rows = {
            r["name"]: r["firm_mw"]
            for r in reserve_margin_payload(n, f["stash"])["assets"]
        }
        assert sum(rows.values()) == pytest.approx(firm)


def test_the_result_says_why_and_where():
    n = _hub()
    payload = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])
    block = payload["batteries"]
    assert block["uses"][0]["code"] == "no_control_stated"
    assert block["uses"][0]["component"] == "StorageUnit"
    assert (
        "the reserve above the peak has to come from what starts after a failure"
        in " ".join(block["notes"])
    )
    row = next(a for a in payload["assets"] if a["name"] == "bat")
    assert row["battery_reason"] == block["uses"][0]["reason"] and row["firm_mw"] == 0.0
    assert "battery_note" not in payload


def test_the_check_before_the_solve_names_the_battery():
    n = _hub()
    text = next(
        i.message
        for i in _check_reserve_margin(n, _cfg(0.1))
        if i.code == "reserve_margin_unreachable"
    )
    assert "“bat”" in text and "automatic control" in text
    assert not [
        i
        for i in _check_reserve_margin(_hub(load=60.0, control=STATED), _cfg(0.1))
        if i.severity == "error"
    ]


def test_a_solve_without_a_solution_names_the_battery():
    n = _hub()
    (status, _condition), log = _solved(n, _cfg(20.0))
    assert status != "ok"
    said = queue.Queue()
    _diagnose_infeasibility(
        n, _cfg(20.0), said, margin_targets=n._reserve_margin_targets
    )
    for lines in (log, [said.get() for _ in range(said.qsize())]):
        assert any("“bat”" in str(line) and "as 0 MW" in str(line) for line in lines)


def test_an_old_plan_is_marked_only_where_the_figure_changes():
    def touched(n, margin=0.1):
        return "margin_battery_control" in solve_rules.touching(n, _cfg(margin))

    assert touched(_hub()) and touched(_hub(control=STATED))
    assert not touched(_hub(), None)
    assert not touched(_hub(control={**STATED, "relief_failure_on_demand": 0.0}))
    island = _hub()
    island.remove("Link", "poc")
    assert not touched(island)
    none = _hub()
    none.remove("StorageUnit", "bat")
    assert not touched(none)


def test_a_connection_whose_outage_data_cannot_be_read_does_not_stop_the_margin():
    n = _hub()
    n.links["common_mode_rate"] = 5.0
    n.links["common_mode_mttr_hours"] = 1.0
    f = reserve_margin_facts(n, _cfg())
    assert _asset(f, "bat")["derate"] == 0.0


@pytest.mark.parametrize("seed", range(40))
def test_the_margin_and_the_simulation_treat_a_battery_alike(seed):
    from services.adequacy.link_supply import sampled_fleet

    rng = random.Random(seed)
    links = [("poc", 60.0, 0.01), ("second", rng.choice([0.0, 40.0]), 0.01)][
        : rng.randint(1, 2)
    ]
    n = _net(site_load=80.0, up=(("grid", 1000.0, 0.01),), links=tuple(links))
    if rng.random() < 0.3:
        n.links["eh_role"] = ""
        n.links["carrier"] = "grid_import"
        n.buses["eh_critical"] = False
    if rng.random() < 0.4:
        n.links["physical_connection"] = "same"
    for i in range(rng.randint(1, 3)):
        control = {
            "relief_control": rng.choice(["", "none", "automatic"]),
            "relief_protects": rng.choice(["", '["poc"]', '["poc", "second"]']),
            "relief_response_s": rng.choice([np.nan, 1.0]),
            "relief_failure_on_demand": rng.choice([np.nan, 0.05]),
        }
        _battery(n, f"b{i}", control=control, bus=rng.choice(["site", "site", "grid"]))
    inputs = sampled_fleet(n)
    simulated = {u.battery: u for u in inputs.battery_uses}
    f = reserve_margin_facts(n, _cfg())
    margin = {
        u["battery"]: u for u in f["stash"].get("batteries", {"uses": []})["uses"]
    }
    assert {k: (u.use, u.code) for k, u in simulated.items()} == {
        k: (u["use"], u["code"]) for k, u in margin.items()
    }
    assert {k: u.reason for k, u in simulated.items() if u.use == HELD} == {
        k: u["reason"] for k, u in margin.items() if u["use"] == HELD
    }
    for name, use in simulated.items():
        want = {HELD: 0.0, UNKNOWN: 0.0, OFF_GRID: 1.0}.get(use.use)
        if use.use == CONTROLLED:
            want = 1.0 - use.failure_on_demand
        assert _asset(f, name)["derate"] == pytest.approx(want)


def _credit(n, P):
    """What the battery counts for in the period, as itself or as its stages; None out of service."""
    rows = [
        a["derate"]
        for a in reserve_margin_facts(n, _cfg())["stash"]["assets"]
        if a["name"].split("@")[0] == "bat" and a["period"] == str(P)
    ]
    assert len(set(rows)) == 1, rows
    return rows[0]


@pytest.mark.parametrize(
    "link, limits, credits",
    [
        # A connection of limited life that starts with its stage.
        ({"lifetime": 40.0}, {"2030": 60.0, "2040": 60.0}, (0.0, 0.0)),
        ({"build_year": 2030, "lifetime": 10.0}, {"2030": 60.0}, (0.0, 1.0)),
        # The old one retires, a new one follows.
        (
            {"p_nom": 5.0, "build_year": 2025, "lifetime": 10.0},
            {"2040": 60.0},
            (0.0, 0.0),
        ),
        ({"p_nom": 5.0, "build_year": 2025, "lifetime": 10.0}, {}, (0.0, 1.0)),
        # Between the two the site is off the grid.
        (
            {"p_nom": 5.0, "build_year": 2020, "lifetime": 10.0},
            {"2040": 60.0},
            (1.0, 0.0),
        ),
        # The old one comes later than the stage.
        ({"p_nom": 5.0, "build_year": 2040}, {"2030": 60.0}, (0.0, 0.0)),
        # Nothing may be built, or in no year of the plan.
        ({}, {"2030": 0.0, "2040": 60.0}, (1.0, 0.0)),
        ({}, {"2020": 60.0}, (1.0, 1.0)),
        ({"active": False}, {"2030": 60.0}, (1.0, 1.0)),
    ],
)
def test_the_check_and_the_solve_agree_on_limits_per_period(link, limits, credits):
    from services.vintage_service import apply_vintage_bounds

    n = _years(_hub())
    n.links.at["poc", "p_nom"] = 0.0
    for field, value in link.items():
        n.links.at["poc", field] = value
    n.meta["vintage_bounds"] = {
        "Link": {"poc": {P: {"p_nom_max": mw} for P, mw in limits.items()}}
    }
    before = (_credit(n, 2030), _credit(n, 2040))
    apply_vintage_bounds(n, [], lambda _t: None)
    assert before == (_credit(n, 2030), _credit(n, 2040)) == credits


def test_unreadable_limits_are_left_out():
    n = _years(_hub())
    n.meta["vintage_bounds"] = {
        "Link": {"poc": None, "x": {"2030": [1]}},
        "StorageUnit": {"bat": {"soon": {}}},
    }
    assert _credit(n, 2030) == 0.0


def test_only_a_battery_in_service_is_named():
    """The connection arrives in 2040, when the battery is gone; and a battery without a size is none."""
    n = _years(_hub())
    n.links.at["poc", "build_year"] = 2040
    n.storage_units.loc["bat", ["build_year", "lifetime"]] = [2030, 10.0]
    (use,) = reserve_margin_facts(n, _cfg())["stash"]["batteries"]["uses"]
    assert use["use"] == OFF_GRID
    stash = reserve_margin_facts(_hub(mw=0.0), _cfg())["stash"]
    assert "batteries" not in stash and not any(
        "battery_reason" in a for a in stash["assets"]
    )


def test_a_battery_at_zero_for_another_reason_is_not_blamed_on_its_control():
    n = _hub(control=STATED)
    n.storage_units.at["bat", "max_hours"] = 0.0
    assert not_counted_text(reserve_margin_facts(n, _cfg())["stash"]) == ""
    assert "“bat”" in not_counted_text(reserve_margin_facts(_hub(), _cfg())["stash"])


def test_the_diagnosis_names_the_battery_only_when_the_margin_is_out_of_reach():
    for load, named in ((50.0, False), (80.0, True)):
        n, said = _hub(load=load), queue.Queue()
        _diagnose_infeasibility(
            n,
            _cfg(0.1),
            said,
            margin_targets=reserve_margin_facts(n, _cfg(0.1))["stash"],
        )
        lines = [said.get() for _ in range(said.qsize())]
        assert any("as 0 MW" in line for line in lines) is named


@pytest.mark.parametrize("control, size, new", [(None, 0.0, 28.0), (STATED, 25.0, 5.5)])
def test_a_battery_to_be_sized(control, size, new):
    """It costs less than the generator, up to its 25 MW: with a control the solve builds it, held it does not help."""
    n = _hub(control=control)
    n.storage_units.loc[
        "bat", ["p_nom", "p_nom_extendable", "p_nom_max", "capital_cost"]
    ] = [0.0, True, 25.0, 1.0]
    n.loads.p_set = 60.0
    cfg = _cfg(88.0 / 60.0 - 1.0)
    _solved(n, cfg)
    assert n.storage_units.at["bat", "p_nom_opt"] == pytest.approx(size, abs=1e-6)
    assert n.generators.at["new", "p_nom_opt"] == pytest.approx(new)
    (period,) = reserve_margin_payload(n, n._reserve_margin_targets)["by_period"]
    assert period["firm_mw"] == pytest.approx(88.0)


def test_the_net_load_window_counts_the_battery_the_same_way():
    """A feeder that is shut in one hour: the battery's figure for the other window is its own, not the full one."""
    for control, credit in ((None, 0.0), (STATED, 0.9)):
        n = _hub(control=control)
        n.add("Bus", "yard", carrier="AC")
        n.storage_units.at["bat", "bus"] = "yard"
        n.add(
            "Link",
            "feeder",
            bus0="yard",
            bus1="site",
            p_nom=50.0,
            carrier="AC",
            eh_role="",
        )
        n.links_t.p_max_pu = pd.DataFrame(
            {"feeder": [1.0, 1.0, 1.0, 0.0]}, index=n.snapshots
        )
        n.add("Generator", "sun", bus="site", carrier="solar", p_nom=10.0)
        n.generators_t.p_max_pu = pd.DataFrame(
            {"sun": [0.0, 1.0, 1.0, 1.0]}, index=n.snapshots
        )
        payload = reserve_margin_payload(n, reserve_margin_facts(n, _cfg())["stash"])
        row = next(a for a in payload["assets"] if a["name"] == "bat")
        assert row["derate_net"] == pytest.approx(credit)


def test_a_margin_of_zero_asks_for_no_reserve():
    assert reserve_margin_facts(_hub(), _cfg(0.0)) is None


def test_the_reason_is_folded_only_where_every_battery_counts():
    for control, folded in ((None, 0), (STATED, 1)):
        assert (
            reserve_margin_facts(_hub(control=control), _cfg())["stash"]["batteries"][
                "rule_notes"
            ]
            == folded
        )


def test_two_links_of_one_cable_go_by_one_name_as_in_the_simulation():
    from services.adequacy.link_supply import sampled_fleet

    links = (("poc", 60.0, 0.01), ("second", 60.0, 0.01), ("third", 60.0, 0.01))
    n = _net(site_load=80.0, up=(("grid", 1000.0, 0.0),), links=links)
    n.links["physical_connection"] = ["cable", "cable", ""]
    _battery(n, control={**STATED, "relief_protects": '["third"]'})
    (use,) = reserve_margin_facts(n, _cfg())["stash"]["batteries"]["uses"]
    assert use["reason"] == sampled_fleet(n).battery_uses[0].reason
    assert "“poc”" in use["reason"] and "“second”" not in use["reason"]


def test_a_battery_that_carries_the_load_for_minutes_is_not_listed():
    n = _hub()
    _battery(n, "ups", 5.0, eh_bess_role="load_side")
    assert [
        u["battery"]
        for u in reserve_margin_facts(n, _cfg())["stash"]["batteries"]["uses"]
    ] == ["bat"]


# ── a battery drawn as a store ────────────────────────────────────────────


def _as_store(n, name="bat"):
    """``name`` as a store with a charger and a discharger, as the app migrates one."""
    from services.solver.split_storage import migrate_storage_unit

    unset = [c for c in n.storage_units if c.startswith("relief_")]
    n.storage_units = n.storage_units.drop(columns=unset)
    migrate_storage_unit(n, name)
    return n


def test_a_battery_drawn_as_a_store_is_named_and_counts_for_nothing():
    drawn, none = _as_store(_hub()), _hub()
    none.remove("StorageUnit", "bat")
    facts = reserve_margin_facts(drawn, _cfg())
    assert facts["stash"]["store_batteries"] == ["bat"]
    assert (
        _per(facts)["firm_fixed_mw"]
        == _per(reserve_margin_facts(none, _cfg()))["firm_fixed_mw"]
    )
    payload = reserve_margin_payload(drawn, facts["stash"])
    assert payload["store_batteries"] == ["bat"] and "batteries" not in payload


@pytest.mark.parametrize(
    "carrier, named", [("battery", True), ("Li-ion", True), ("H2", False)]
)
def test_only_a_battery_drawn_by_hand_is_named(carrier, named):
    from services.solver.split_storage import STORE_COLUMNS

    n = _as_store(_hub())
    n.stores = n.stores.drop(columns=[c for c in n.stores if c in STORE_COLUMNS])
    n.stores.at["bat", "carrier"] = carrier
    stash = reserve_margin_facts(n, _cfg())["stash"]
    assert stash.get("store_batteries", []) == (["bat"] if named else [])


def test_a_battery_that_feeds_another_bus_than_it_charges_from_is_named():
    n = _as_store(_hub())
    n.add("Bus", "ups", carrier="AC")
    (out,) = n.links.index[n.links.bus0 == n.stores.at["bat", "bus"]]
    n.links.at[out, "bus1"] = "ups"
    assert reserve_margin_facts(n, _cfg())["stash"]["store_batteries"] == ["bat"]


@pytest.mark.parametrize("change", [{"active": False}, {"e_nom": 0.0}])
def test_a_store_that_is_not_there_is_not_named(change):
    n = _as_store(_hub())
    for column, value in {"e_nom_extendable": False, **change}.items():
        n.stores.at["bat", column] = value
    assert "store_batteries" not in reserve_margin_facts(n, _cfg())["stash"]


def test_the_stages_of_a_store_are_one_battery():
    from services.vintage_service import apply_vintage_bounds

    def named():
        return reserve_margin_facts(n, _cfg())["stash"]["store_batteries"]

    n = _as_store(_hub())
    n.set_investment_periods([2030, 2040])
    n.stores.at["bat", "e_nom_extendable"] = True
    limits = {"p_nom_min": 0.0, "p_nom_max": 50.0}
    n.meta["vintage_bounds"] = {"Store": {"bat": {"2030": limits, "2040": limits}}}
    assert named() == ["bat"]
    apply_vintage_bounds(n, [], lambda _text: None)
    assert "bat@2040" in n.stores.index and named() == ["bat"]


@pytest.mark.parametrize("of", ["charger", "discharger"])
def test_a_store_that_can_never_deliver_is_not_named(of):
    from services.solver.storage_inventory import list_storages

    n = _as_store(_hub())
    (entry,) = list_storages(n)
    n.links.at[getattr(entry, of), "active"] = False
    assert "store_batteries" not in reserve_margin_facts(n, _cfg())["stash"]


def test_other_stores_and_load_side_ones_are_not_named():
    n = _as_store(_hub())
    n.stores.at["bat", "eh_bess_role"] = "load_side"
    assert "store_batteries" not in reserve_margin_facts(n, _cfg())["stash"]
    n.stores.at["bat", "eh_bess_role"] = "not a role"  # the solve refuses it
    assert reserve_margin_facts(n, _cfg())["stash"]["store_batteries"] == ["bat"]
    n = _hub()
    n.add("Carrier", "heat")
    n.add("Bus", "tank", carrier="heat")
    n.add("Store", "tank", bus="tank", carrier="heat", e_nom=10.0)
    assert "store_batteries" not in reserve_margin_facts(n, _cfg())["stash"]


def test_a_margin_out_of_reach_says_what_to_do_only_where_a_control_would_help():
    todo = "State an automatic control, or add other supply."

    def said(n, **kw):
        return not_counted_text(reserve_margin_facts(n, _cfg())["stash"], **kw)

    assert said(_hub(), unreached=True).endswith(todo)
    assert "“bat”" in said(_hub()) and todo not in said(_hub())
    other = said(_hub(control=STATED | {"relief_protects": '["old"]'}), unreached=True)
    assert "“bat”" in other and todo not in other
    issues = _check_reserve_margin(_hub(load=300.0), _cfg())
    (issue,) = [i for i in issues if i.code == "reserve_margin_unreachable"]
    assert issue.message.endswith(todo)
