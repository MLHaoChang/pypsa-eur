"""The joint optimisation of normal and emergency operation counts a supply only where an open path leads to a
critical load (E4-38)."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.solver import contingency_dispatch as cd

HOURS = 4


def _site(cable=0.0, *, load_at_the_farm=0.0):
    """A hall of 60 MW with a 50 MW diesel and a 40 MW grid import; 70 MW more behind a cable."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    for bus in ("site", "farm", "grid"):
        n.add("Bus", bus, carrier="AC", v_nom=110.0)
    n.add("Load", "hall", bus="site", p_set=60.0)
    n.add("Generator", "diesel", bus="site", p_nom=50.0, marginal_cost=100.0)
    n.add("Generator", "engine", bus="farm", p_nom=70.0, marginal_cost=50.0)
    n.add("Generator", "grid_supply", bus="grid", p_nom=1000.0, marginal_cost=40.0)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=40.0, p_nom_max=40.0)
    n.links["eh_role"] = "grid_import"
    n.add(
        "Line",
        "cable",
        bus0="farm",
        bus1="site",
        s_nom=100.0,
        s_max_pu=cable,
        x=0.1,
        r=0.01,
    )
    if load_at_the_farm:
        n.add("Load", "camp", bus="farm", p_set=load_at_the_farm)
    return n


def _solve(n, outaged=(("Link", "import"),), loads=("hall",)):
    s = cd.Scenario("event", "grid_loss", outaged, 1.0, 24.0)
    n.optimize(
        solver_name="highs",
        extra_functionality=cd.wrap(n, None, [s], critical_loads=list(loads), voll=1e4),
    )
    return cd.result(n, [s], critical_loads=list(loads), voll=1e4)["scenarios"]["event"]


def test_the_import_is_read_as_one():
    assert cd.imports(_site()) == ["import"]


@pytest.mark.parametrize(
    "cable, share",
    [(0.0, 50 / 60), (1.0, 1.0), ([1.0, 1.0, 0.0, 0.0], (120 + 100) / 240)],
)
def test_a_supply_behind_a_shut_cable_serves_nothing(cable, share):
    n = _site(1.0 if isinstance(cable, list) else cable)
    if isinstance(cable, list):
        n.lines_t.s_max_pu = pd.DataFrame({"cable": cable}, index=n.snapshots)
    assert _solve(n)["served_share"] == pytest.approx(share)


def test_a_scenario_may_lose_the_cable_itself():
    lost = (("Link", "import"), ("Line", "cable"))
    assert _solve(_site(1.0), lost)["served_share"] == pytest.approx(50 / 60)
    with pytest.raises(
        cd.ContingencyDispatchError, match="'nope' is not an active Line"
    ):
        _solve(_site(1.0), (("Line", "nope"),))


def test_an_import_with_nothing_behind_it_brings_nothing():
    n = _site()
    assert _solve(n, (("Generator", "engine"),))["served_share"] == pytest.approx(1.0)
    n = _site()
    n.generators.at["grid_supply", "p_nom"] = 0.0
    # without the grid normal operation needs this unit, which the event takes away
    n.add("Generator", "spare", bus="site", p_nom=1000.0, marginal_cost=9999.0)
    assert _solve(n, (("Generator", "spare"),))["served_share"] == pytest.approx(
        50 / 60
    )


def test_critical_loads_apart_are_refused_by_name():
    n = _site(load_at_the_farm=1.0)
    with pytest.raises(
        cd.ContingencyDispatchError,
        match=r"no open connection joins “\w+” with “\w+” in 4 of 4 time steps",
    ):
        _solve(n, loads=("hall", "camp"))
    _solve(_site(1.0, load_at_the_farm=1.0), loads=("hall", "camp"))
    # the cable is what this scenario loses
    with pytest.raises(cd.ContingencyDispatchError, match="no open connection joins"):
        _solve(
            _site(1.0, load_at_the_farm=1.0),
            (("Line", "cable"),),
            loads=("hall", "camp"),
        )


def test_the_record_names_what_is_cut_off_and_is_unchanged_without():
    s = cd.Scenario("event", "grid_loss", (("Link", "import"),), 1.0, 24.0)
    assert cd.cut_off(_site(), [s], ["hall"]) == {"event": {"engine": 4}}
    assert cd.cut_off(_site(1.0), [s], ["hall"]) == {}
    assert "cut_off" not in cd.inputs_record([s], ["hall"], 1e4, (), {})
    assert cd.inputs_record([s], ["hall"], 1e4, (), {"event": {"engine": 4}})[
        "cut_off"
    ] == {"event": {"engine": 4}}


def test_a_cable_still_to_be_sized_counts_at_its_largest_size():
    n = _site(1.0)
    n.lines["s_nom_extendable"], n.lines["s_nom"], n.lines["s_nom_max"] = (
        True,
        0.0,
        100.0,
    )
    s = cd.Scenario("event", "grid_loss", (("Link", "import"),), 1.0, 24.0)
    assert cd.cut_off(n, [s], ["hall"]) == {}


def test_a_plant_in_the_grid_reaches_the_site_only_through_the_import():
    """Joined to the grid, not to the site: its 70 MW are part of what the 40 MW import may bring, not beside it."""
    n = _site(1.0)
    n.lines.at["cable", "bus1"] = "grid"
    assert _solve(n, (("Generator", "diesel"),))["served_share"] == pytest.approx(
        40 / 60
    )


def test_a_battery_behind_a_shut_cable_serves_nothing():
    for cable, share in ((0.0, 50 / 60), (1.0, 1.0)):
        n = _site(cable)
        n.remove("Generator", "engine")
        n.add(
            "StorageUnit",
            "battery",
            bus="farm",
            p_nom=70.0,
            max_hours=48.0,
            state_of_charge_initial=3360.0,
        )
        assert _solve(n)["served_share"] == pytest.approx(share)
