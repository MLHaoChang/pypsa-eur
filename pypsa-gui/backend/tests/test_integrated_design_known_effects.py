# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The effects of known size, on a small site worked out by hand."""

import pypsa
import pytest

from services.adequacy import board_faults as B
from services.adequacy.board_faults import LayoutError
from services.integrated_design import contracts as C
from services.integrated_design import known_effects as E

LOADS = {"plant": 8760.0, "lab": 876.0}
#: Hours a year of one breaker on a board: 87 h once in 650 years, and 5.2 h once in 1000.
EACH = 87 / 650 + 5.2 / 1000


def site(engines=1):
    """A board with the grid, engines and one load, and behind a transformer a second board with the other load."""
    n = pypsa.Network()
    for bus in ("far", "main", "back"):
        n.add("Bus", bus, carrier="AC")
    n.add("Link", "tie", bus0="far", bus1="main", p_nom=2.0)
    n.add("Link", "step", bus0="main", bus1="back", p_nom=2.0)
    for k in range(engines):
        n.add("Generator", f"engine{k}", bus="main", p_nom=1.1)
    n.add("Load", "plant", bus="main", p_set=1.0)
    n.add("Load", "lab", bus="back", p_set=0.1)
    return n


PEAKS = {"plant": 1.0, "lab": 0.1}


def effects(n, loads=LOADS, peaks=PEAKS):
    found = E.of(n, outside={"far"}, loads_mwh=loads, peaks_mw=peaks)
    return {i: {x.id: x.adds for x in lines} for i, lines in found.items()}, found


def test_the_lines_of_a_small_site():
    """Main board: tie, step, engine, plant. Back board: step, lab. Alone feed a load: plant's, lab's and both of step's."""
    adds, found = effects(site())
    hours, energy = adds["lole"], adds["eens"]
    assert hours[C.SWITCHGEAR] == pytest.approx(6 * EACH + 4 * 0.8)
    assert hours[E.TRIP] == pytest.approx(4 / 15)
    assert hours[E.COOLING] == 0.2
    assert energy[E.COOLING] == pytest.approx(0.2 * 1.1)
    assert "stops all chillers at once is not counted" in found["lole"][-1].text
    assert hours[E.NOT_CLEARED] == pytest.approx(5 * 0.02 * 0.06 * 4)
    # The main board takes both loads out, 1.1 MW on average; the back board and the three breakers before the lab 0.1.
    assert energy[C.SWITCHGEAR] == pytest.approx(
        4 * EACH * 1.1 + 2 * EACH * 0.1 + 0.8 * 1.0 + 3 * 0.8 * 0.1
    )
    assert energy[E.TRIP] == pytest.approx(4 / 15 * 1.1)
    assert energy[E.NOT_CLEARED] == pytest.approx(hours[E.NOT_CLEARED] * 1.1)
    assert (
        "6 breakers on 2 boards, and 4 that alone feed a load" in found["lole"][0].text
    )
    assert all(x.source.kind == C.ASSUMED for lines in found.values() for x in lines)


def test_one_more_unit_is_one_more_breaker():
    one, two = (effects(site(k))[0]["lole"] for k in (1, 2))
    assert two[C.SWITCHGEAR] - one[C.SWITCHGEAR] == pytest.approx(EACH)
    assert two[E.TRIP] == one[E.TRIP]
    assert two[E.NOT_CLEARED] - one[E.NOT_CLEARED] == pytest.approx(0.02 * 0.06 * 4)


@pytest.mark.parametrize(
    "own, kept",
    [
        (dict(p_nom=0.001, p_max_pu=[0.0, 1.0]), False),  # a roof of 1 kW
        (dict(p_nom=5.0, p_max_pu=[0.0, 1.0]), False),  # a large one, dark at night
        (dict(p_nom=0.05), False),
        (dict(p_nom=0.1), True),
    ],
)
def test_a_source_counts_for_a_load_only_where_it_carries_it_in_every_hour(own, kept):
    """Its own breaker on the back board comes on top. Only an engine as large as the lab spares the breakers of the
    lab's feeder; the lab's own breaker and the plant's always count."""
    n = site()
    n.set_snapshots([0, 1])
    n.add("Generator", "at the lab", bus="back", **own)
    hours = effects(n)[0]["lole"][C.SWITCHGEAR]
    assert hours == pytest.approx(7 * EACH + (2 if kept else 4) * 0.8)


@pytest.mark.parametrize("on", [True, False])
def test_what_is_switched_off_has_a_breaker_and_carries_nothing(on):
    n = site()
    n.add("Link", "step2", bus0="main", bus1="back", p_nom=2.0, active=on)
    n.add("Generator", "old", bus="back", p_nom=5.0, active=on)
    hours = effects(n)[0]["lole"]
    assert hours[C.SWITCHGEAR] == pytest.approx(9 * EACH + (2 if on else 4) * 0.8)


def test_a_load_that_nothing_carries_whole_needs_only_what_reaches_it():
    """The tie brings half of what the plant takes. A battery on the board is not among what reaches it."""
    n = site(engines=0)
    n.links.loc["tie", "p_nom"] = 0.5
    n.add("StorageUnit", "pack", bus="main", p_nom=1.0)
    hours = effects(n)[0]["lole"][C.SWITCHGEAR]
    assert hours == pytest.approx(6 * EACH + 5 * 0.8)


def test_no_path_leads_through_what_is_switched_off():
    n = site()
    n.add("Link", "step2", bus0="main", bus1="back", p_nom=2.0, active=False)
    layout = B.layout_of(n, outside={"far"}, loads=LOADS)
    step = next(c for c in layout.connections if c.element == "links/step")
    assert layout.served(opened=step) == {"loads/plant"}


def test_two_feeders_that_each_carry_half_are_both_needed():
    n = site()
    n.links.loc["step", "p_nom"] = 0.05
    n.add("Link", "step2", bus0="main", bus1="back", p_nom=0.05)
    hours = effects(n)[0]["lole"][C.SWITCHGEAR]
    assert hours == pytest.approx(8 * EACH + (2 + 4) * 0.8)


def test_the_rest_of_the_load_is_not_short_only_when_it_is_known_to_be_carried():
    """The plant takes 3 MW, which the tie and the engine carry together. With an engine of 0.5 MW nothing does."""
    peaks, energy = {"plant": 3.0, "lab": 0.1}, []
    for mw in (1.0, 0.5):
        n = site()
        n.generators.loc["engine0", "p_nom"] = mw
        energy.append(effects(n, peaks=peaks)[0]["eens"][C.SWITCHGEAR])
    # A fault of the back board (2 breakers), and the three breakers before the lab: the lab's 0.1 MW, or all 1.1.
    # The plant needs the tie and the engine either way, and without one of them the lab is still carried.
    own = 4 * EACH * 1.1 + 0.8 * 1.0
    assert energy[1] == pytest.approx(own + (2 * EACH + 3 * 0.8) * 1.1 + 2 * 0.8 * 1.0)
    assert energy[0] == pytest.approx(own + (2 * EACH + 3 * 0.8) * 0.1 + 2 * 0.8 * 1.0)


def test_a_load_that_no_source_feeds_is_no_layout():
    n = site(0)
    n.links.loc["tie", "p_nom"] = 0.0
    with pytest.raises(LayoutError, match="no path to a source"):
        effects(n)


def test_the_data_centre_with_two_more_generators_as_worked_out_before():
    """Issue 01, condition 12: 5.48 h/yr with 0.30 simulated and 0.20 for cooling, without a statement about it."""
    import project_templates.eh_templates as T
    from tests.test_adequacy_board_faults import _twin

    n = T.BUILDERS["eh_datacenter"]()
    _twin(n, "links", "site_transformer", "second")
    for k in (5, 6):
        _twin(n, "generators", "genset_1", f"genset_{k}")
    ones = dict.fromkeys(n.loads.index, 1.0)
    peaks = n.loads_t.p_set.max().reindex(n.loads.index).fillna(n.loads.p_set).to_dict()
    found = E.of(n, outside={"grid"}, loads_mwh=ones, peaks_mw=peaks)
    hours = sum(x.adds for x in found["lole"])
    assert hours == pytest.approx(5.48 - 0.30, abs=0.03)


def behind_a_cable(*peaks):
    """A connection of 40 MW, a board, a cable of 40 MW, and the main board with 10 MW of its own and the loads."""
    n = pypsa.Network()
    for bus in ("far", "transit", "main"):
        n.add("Bus", bus, carrier="AC")
    n.add("Link", "tie", bus0="far", bus1="transit", p_nom=40.0)
    n.add("Link", "cable", bus0="transit", bus1="main", p_nom=40.0)
    n.add("Generator", "genset", bus="main", p_nom=10.0)
    names = {f"load{k}": mw for k, mw in enumerate(peaks)}
    for x, mw in names.items():
        n.add("Load", x, bus="main", p_set=mw)
    adds = effects(n, {x: mw * 8760 for x, mw in names.items()}, names)[0]
    return {i: x[C.SWITCHGEAR] for i, x in adds.items()}


def test_what_is_left_has_to_carry_the_loads_together():
    """10 MW carry each load of 8 MW and not both, so two of them stand like one of 16 MW."""
    one, two = behind_a_cable(16.0), behind_a_cable(8.0, 8.0)
    # The second load has a breaker of its own, which is one more on the main board too.
    assert two["lole"] == pytest.approx(one["lole"] + 0.8 + EACH)
    assert one["lole"] == pytest.approx(5 * EACH + 4 * 0.8)
    small = behind_a_cable(4.0, 4.0)
    # Of the breakers only those of the two loads take anything out; a board that a source is on always counts.
    assert small["lole"] == pytest.approx(6 * EACH + 2 * 0.8)
    # All 16 MW count where the rest is short, 8 where a breaker takes one load.
    assert two["eens"] == pytest.approx((6 * EACH + 3 * 0.8) * 16 + 2 * 0.8 * 8)


def second_link(p_nom=10.0, **own):
    """10 MW of import for a load of 8 MW, and a second link from the site to the grid."""
    n = pypsa.Network(snapshots=range(2))
    for bus in ("far", "main"):
        n.add("Bus", bus, carrier="AC")
    n.add("Link", "tie", bus0="far", bus1="main", p_nom=10.0)
    if p_nom:
        n.add("Link", "second", bus0="main", bus1="far", p_nom=p_nom, **own)
    n.add("Load", "plant", bus="main", p_set=8.0)
    return effects(n, {"plant": 70080.0}, {"plant": 8.0})[0]["lole"][C.SWITCHGEAR]


@pytest.mark.parametrize(
    "way_back, spares",
    [
        (0.0, False),  # it only sells
        (-0.1, False),  # 1 MW
        ([-1.0, 0.0], False),  # not in every hour
        (-1.0, True),
        ([-0.8, -1.0], True),
    ],
)
def test_a_second_link_spares_a_breaker_only_by_what_it_brings_back(way_back, spares):
    alone = second_link(p_nom=0)
    assert alone == pytest.approx(2 * EACH + 2 * 0.8)
    # The link has a breaker on the board either way.
    expected = alone + EACH - 0.8 * spares
    assert second_link(p_min_pu=way_back) == pytest.approx(expected)


@pytest.mark.parametrize("home, spares", [(-1.0, True), (-0.05, False), (0.0, False)])
def test_a_link_between_two_boards_has_a_size_for_each_way(home, spares):
    """The second supply stands on the back board, so what it gives to the main one goes against the link."""
    n = site(engines=0)
    n.links.loc["step", ["p_nom", "p_min_pu"]] = [2.0, home]
    n.add("Generator", "spare", bus="back", p_nom=2.0)
    layout = B.layout_of(n, outside={"far"}, loads=LOADS, peaks_mw=PEAKS)
    tie = next(c for c in layout.connections if c.element == "links/tie")
    assert layout.harmless(opened=tie) is spares
    # Drawn from the back board to the main one, the same link is the same.
    n.links.loc["step", ["bus0", "bus1", "p_min_pu", "p_max_pu"]] = ["back", "main", -1.0, -home]  # fmt: skip
    layout = B.layout_of(n, outside={"far"}, loads=LOADS, peaks_mw=PEAKS)
    assert layout.harmless(opened=tie) is spares


def test_a_link_that_only_runs_backwards_feeds_the_other_way():
    n = site(engines=0)
    n.links.loc["step", ["bus0", "bus1", "p_min_pu", "p_max_pu"]] = ["back", "main", -1.0, 0.0]  # fmt: skip
    assert effects(n)[0] == effects(site(engines=0))[0]
    layout = B.layout_of(n, outside={"far"}, loads=LOADS, peaks_mw=PEAKS)
    assert "links/step" not in layout.both_ways
    # Nothing on the back board could feed the main one.
    n.links.loc["tie", "p_max_pu"] = 0.0
    n.add("Generator", "spare", bus="back", p_nom=2.0)
    with pytest.raises(LayoutError, match="loads/plant has no path to a source"):
        effects(n)


def test_a_link_that_only_sells_is_no_source():
    n = site()
    n.add("Link", "sells", bus0="main", bus1="far", p_nom=9.0)
    layout = B.layout_of(n, outside={"far"}, loads=LOADS, peaks_mw=PEAKS)
    assert layout.sources == {"links/tie", "generators/engine0"}


def short_together(cables, supplies):
    """Two loads of 1 MW that together take more than ``cables`` bring them from ``supplies``."""
    n = pypsa.Network()
    for bus in ("far", "main", "back"):
        n.add("Bus", bus, carrier="AC")
    for k, mw in enumerate(supplies):
        n.add("Link", f"tie{k}", bus0="far", bus1="main", p_nom=mw)
    for k, mw in enumerate(cables):
        n.add("Link", f"cable{k}", bus0="main", bus1="back", p_nom=mw)
    for x in ("one", "two"):
        n.add("Load", x, bus="back", p_set=1.0)
    both = {"one": 1.0, "two": 1.0}
    return B.layout_of(n, outside={"far"}, loads=both, peaks_mw=both)


@pytest.mark.parametrize(
    "cables, supplies, lost",
    [
        ((1.2, 0.4), (3.0,), "links/cable1"),  # the same supply, and less of it
        ((1.5,), (2.0, 2.0), "links/tie1"),  # as much, from one supply instead of two
    ],
)
def test_loads_that_are_short_together_need_all_that_they_had(cables, supplies, lost):
    layout = short_together(cables, supplies)
    opened = next(c for c in layout.connections if c.element == lost)
    assert layout.kept(opened=opened) == {"loads/one", "loads/two"}
    assert not layout.harmless(opened=opened)


def two_feeders(grid_mw, beside=0.0, ring=0):
    """Two feeders of 60 MW to loads of 40 and 30 MW, and ``beside`` MW of load on the first board. ``ring``:
    lines from a board without a load to the end of the site."""
    n = pypsa.Network()
    for bus in ("far", "main", "back", "stub", "end"):
        n.add("Bus", bus, carrier="AC")
    n.add("Link", "tie", bus0="far", bus1="main", p_nom=grid_mw)
    for k in (1, 2):
        n.add("Link", f"feeder{k}", bus0="main", bus1="back", p_nom=60.0)
    loads = {"one": 40.0, "two": 30.0} | ({"beside": beside} if beside else {})
    for x, mw in loads.items():
        n.add("Load", x, bus="main" if x == "beside" else "back", p_set=mw)
    n.add("StorageUnit", "battery", bus="back", p_nom=50.0)
    n.add("Generator", "off", bus="back", p_nom=50.0, active=False)
    n.add("Link", "open", bus0="main", bus1="back", p_nom=60.0, active=False)
    n.add("Line", "to_nothing", bus0="back", bus1="stub", s_nom=50.0, x=0.1)
    for k in range(ring):
        n.add("Line", f"further{k}", bus0="stub", bus1="end", s_nom=50.0, x=0.1)
    return B.layout_of(n, outside={"far"}, loads=loads, peaks_mw=loads)


def counted_breakers(layout):
    return {p.where for p in B.board_faults(layout) if p.kind == B.LOAD_BREAKER}


@pytest.mark.parametrize("grid_mw, beside", [(90.0, 0.0), (40.0, 0.0), (90.0, 30.0)])
def test_a_site_that_is_short_anyway_does_not_spare_a_breaker(grid_mw, beside):
    """One feeder of 60 MW does not carry 70 MW. A grid that gives 40 MW in its worst hour hides that there, and can
    give 70 MW in another. The same with a third load that takes what the feeder leaves behind."""
    assert {
        "links/tie at main",
        *(f"links/feeder{k} at {bus}" for k in (1, 2) for bus in ("main", "back")),
        "loads/one at back",
        "loads/two at back",
        *(["loads/beside at main"] if beside else []),
    } == counted_breakers(two_feeders(grid_mw, beside))


@pytest.mark.parametrize("grid_mw", [90.0, 40.0])
def test_what_feeds_no_load_costs_nothing_in_a_site_that_is_short_too(grid_mw):
    layout = two_feeders(grid_mw)
    idle = {"storage_units/battery", "generators/off", "links/open", "lines/to_nothing"}  # fmt: skip
    there = [c for c in layout.connections if c.element in idle]
    assert len(there) == 6 and all(layout.harmless(opened=c) for c in there)
    assert layout.harmless(("stub",)) and not layout.harmless(("back",))
    # Between the grid and the loads a board is on the way, whatever else is on it.
    assert not layout.harmless(("main",))


def test_a_board_that_only_leads_away_from_the_loads_costs_nothing():
    """The far end gets its power over this board alone, so its two lines are no other way to the loads."""
    assert two_feeders(40.0, ring=2).harmless(("stub",))


def test_a_line_drawn_from_the_loads_to_the_supply_is_on_the_way_too():
    n = pypsa.Network()
    for bus in ("far", "main", "back"):
        n.add("Bus", bus, carrier="AC")
    n.add("Link", "tie", bus0="far", bus1="main", p_nom=5.0)
    for k in (1, 2):
        n.add("Line", f"line{k}", bus0="back", bus1="main", s_nom=5.0, x=0.1)
    n.add("Load", "plant", bus="back", p_set=8.0)
    layout = B.layout_of(n, outside={"far"}, loads=["plant"], peaks_mw={"plant": 8.0})
    assert {f"lines/line{k} at {b}" for k in (1, 2) for b in ("main", "back")} <= counted_breakers(layout)  # fmt: skip


def test_the_way_from_a_supply_to_a_load_can_go_over_the_coupler():
    """Both feeders on one section and both loads on the other, in a site that is short anyway."""
    loads = {"loads/one", "loads/two"}
    layout = B.in_two(two_feeders(40.0), "back", loads)
    assert {f"links/feeder{k} at back" for k in (1, 2)} <= counted_breakers(layout)


def test_a_board_on_the_way_of_a_part_of_the_supply_counts():
    """Three supplies, one of them over a board that has nothing else. All loads keep a path, and less power."""
    n = pypsa.Network()
    for bus in ("far", "main", "transit"):
        n.add("Bus", bus, carrier="AC")
    n.add("Link", "tie", bus0="far", bus1="main", p_nom=5.0)
    n.add("Link", "second", bus0="far", bus1="transit", p_nom=5.0)
    n.add("Link", "cable", bus0="transit", bus1="main", p_nom=5.0)
    n.add("Load", "plant", bus="main", p_set=8.0)
    layout = B.layout_of(n, outside={"far"}, loads=["plant"], peaks_mw={"plant": 8.0})
    assert layout.served(("transit",)) == layout.loads
    assert not layout.harmless(("transit",))
    n.loads["p_set"] = 4.0
    layout = B.layout_of(n, outside={"far"}, loads=["plant"], peaks_mw={"plant": 4.0})
    assert layout.harmless(("transit",))


def test_the_losses_of_a_link_and_a_third_port_count():
    """The third port gives half of what the link takes in; two ports that both take pass nothing on."""
    n = site(engines=0)
    n.add("Bus", "gas", carrier="gas")
    n.add("Link", "unit", bus0="gas", bus1="main", bus2="back", p_nom=2.0, efficiency=0.4, efficiency2=0.5)  # fmt: skip
    layout = B.layout_of(n, outside={"far"}, loads=LOADS, peaks_mw=PEAKS)
    assert layout.power["links/unit"] == 0 and "links/unit" not in layout.both_ways
    n.links.loc["tie", "efficiency"] = 0.9
    layout = B.layout_of(n, outside={"far"}, loads=LOADS, peaks_mw=PEAKS)
    assert layout.power["links/tie"] == pytest.approx(1.8)
