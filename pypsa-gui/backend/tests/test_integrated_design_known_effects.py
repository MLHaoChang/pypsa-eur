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
        n.add("Generator", f"engine{k}", bus="main", p_nom=1.0)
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
