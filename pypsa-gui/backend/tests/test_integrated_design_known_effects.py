# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The effects of known size, on a small site worked out by hand."""

import pypsa
import pytest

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


def effects(n, loads=LOADS):
    found = E.of(n, outside={"far"}, loads_mwh=loads)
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
    found = E.of(n, outside={"grid"}, loads_mwh=dict.fromkeys(n.loads.index, 1.0))
    hours = sum(x.adds for x in found["lole"])
    assert hours == pytest.approx(5.48 - 0.30, abs=0.03)
