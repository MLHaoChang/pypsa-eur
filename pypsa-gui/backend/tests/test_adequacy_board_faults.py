# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Faults of the shared switchboards, in one piece and in two sections (integrated design, issue 37)."""

import math

import project_templates.eh_templates as templates
import pytest
from services.adequacy import board_faults as B

COOLING, OFFICES, IT = "loads/cooling", "loads/offices", "loads/it_load"
HOMES, HOSPITAL = "loads/residential", "loads/hospital_load"


def _twin(n, table, name, new, **changed):
    row = {**getattr(n, table).loc[name].to_dict(), **changed}
    n.add({"links": "Link", "generators": "Generator"}[table], new, **row)


def data_centre():
    """The worked example: a second transformer and two generators more."""
    n = templates.BUILDERS["eh_datacenter"]()
    _twin(n, "links", "site_transformer", "site_transformer_2")
    for k in (5, 6):
        _twin(n, "generators", "genset_1", f"genset_{k}")
    return B.layout_of(n, outside={"grid"}, loads=n.loads.index)


def microgrid():
    """The worked example: a fourth diesel and a second feeder to the hospital."""
    n = templates.BUILDERS["eh_microgrid"]()
    _twin(n, "generators", "diesel_1", "diesel_4")
    _twin(n, "links", "hospital_feeder", "hospital_feeder_2")
    return B.layout_of(n, outside={"mainland"}, loads=n.loads.index)


#: What moves to the second section: three generators, solar and a transformer; the first keeps the grid connection.
DC_SECOND = {
    *(f"generators/genset_{k}" for k in (2, 4, 6)),
    "generators/rooftop_pv",
    "links/site_transformer_2",
}
MG_SECOND = {
    "generators/diesel_2",
    "generators/diesel_4",
    "generators/wind_turbines",
    "links/hospital_feeder_2",
    "links/subsea_tie",
}


def by_kind(parts, kind):
    return [p for p in parts if p.kind == kind]


def counted(parts):
    """The connections of the boards, each with its share."""
    return sum(p.connections * p.share for p in parts if p.kind != B.LOAD_BREAKER)


def test_the_boards_of_the_worked_examples_have_the_connections_counted_by_hand():
    for layout, on, alone in (
        (data_centre(), {"dc_mv": 12, "it_bus": 4}, 3),
        (microgrid(), {"island": 11, "hospital": 3}, 2),
    ):
        assert {b: len(layout.on(b)) for b in layout.boards} == on
        parts = B.board_faults(layout)
        assert counted(parts) == sum(on.values())
        assert len(by_kind(parts, B.LOAD_BREAKER)) == alone
        assert [p.where for p in by_kind(parts, B.TRIP)] == [next(iter(on))]


def test_one_feeder_alone_counts_both_its_breakers():
    n = templates.BUILDERS["eh_microgrid"]()
    parts = B.board_faults(B.layout_of(n, outside={"mainland"}, loads=n.loads.index))
    assert {p.where for p in by_kind(parts, B.LOAD_BREAKER)} == {
        "loads/residential at island",
        "loads/hospital_load at hospital",
        "links/hospital_feeder at island",
        "links/hospital_feeder at hospital",
    }


#: By hand (GK A2, issue 37): the other effects of the upper end, which this module does not work out.
DC_REST, MG_REST = 0.30 + 0.20 + 0.015, 0.91 + 0.006
#: Simulated for the microgrid without a battery, by what is left: wind after a fault of the first section, solar after
#: one of the second (``.scratch/integrated-design/repro/board_section.py``).
SHORT = (0.2675, 0.2601)
EVERY_HOUR = (1.0, 1.0)
#: The data centre cannot lose the section with the grid connection; the other one it can.
DC_SHORT = (1.0, 0.0)


@pytest.mark.parametrize(
    "layout, board, second, feeds, share, rest, high",
    [
        (data_centre, "dc_mv", DC_SECOND, (), DC_SHORT, DC_REST, (2.75, 3.18)),
        (
            data_centre,
            "dc_mv",
            DC_SECOND | {OFFICES},
            (),
            DC_SHORT,
            DC_REST,
            # Issue 37 has 3.27 and 3.88, with the protection of one section only; both cut a load off.
            (3.37, 3.98),
        ),
        (
            data_centre,
            "dc_mv",
            DC_SECOND,
            (COOLING, OFFICES),
            DC_SHORT,
            DC_REST,
            (2.15, 2.58),
        ),
        (microgrid, "island", MG_SECOND, (), SHORT, MG_REST, (2.81, 3.22)),
        (microgrid, "island", MG_SECOND, (HOMES,), SHORT, MG_REST, (2.01, 2.26)),
        (microgrid, "island", MG_SECOND, (HOMES,), EVERY_HOUR, MG_REST, (3.06, 3.64)),
    ],
)
def test_the_upper_ends_worked_out_by_hand(
    layout, board, second, feeds, share, rest, high
):
    split = B.in_two(layout(), board, second, feeds)
    first, new = split.boards[board]
    shares = dict(zip((first, new), share))
    for rates, expected in zip((B.PUBLISHED, B.BAD_END), high):
        found = rest + B.hours_of(B.board_faults(split, rates, shares))
        assert found == pytest.approx(expected, abs=0.012)


def test_one_piece_gives_the_sums_of_the_worked_examples():
    for layout, rest, high in (
        (data_centre(), DC_REST, (3.16, 3.74)),
        (microgrid(), MG_REST, (3.06, 3.56)),
    ):
        for rates, expected in zip((B.PUBLISHED, B.BAD_END), high):
            found = rest + B.hours_of(B.board_faults(layout, rates))
            assert found == pytest.approx(expected, abs=0.012)


def board(second_feed=False, **kw):
    """One board with two units and one load, in two sections; the load is on the first."""
    whole = B.Layout(
        {"a": ("a",)},
        tuple(B.Connection(x, "a") for x in ("g1", "g2", "load")),
        frozenset({"g1", "g2"}),
        frozenset({"load"}),
    )
    return B.in_two(whole, "a", {"g2"}, {"load"} if second_feed else ())


def parts_of(layout, shares=None):
    return {(p.kind, p.where): p for p in B.board_faults(layout, short_share=shares)}


def test_a_load_on_one_section_is_lost_with_it_whatever_the_share_says():
    found = parts_of(board(), {"a": 0.0, "a (2)": 0.0})
    assert found[B.SECTION, "a"].share == 1.0
    assert found[B.SECTION, "a (2)"].hours == found[B.TRIP, "a (2)"].hours == 0.0
    assert found[B.SECTION, "a (2)"].faults == found[B.TRIP, "a (2)"].faults == 0.0
    assert (B.LOAD_BREAKER, "load at a") in found


def test_a_load_on_both_sections_is_lost_only_with_the_coupler():
    found = parts_of(board(True), {"a": 0.0, "a (2)": 0.0})
    lost = {k for k, p in found.items() if p.hours > 0}
    assert lost == {(B.COUPLER, "a")}
    # Its second breaker is one more on that section.
    assert found[B.SECTION, "a (2)"].connections == 2


def test_without_a_simulated_share_every_hour_of_a_section_fault_counts():
    found = parts_of(board(True))
    assert {p.share for p in found.values()} == {1.0}
    half = parts_of(board(True), {"a": 0.5})
    for kind in (B.SECTION, B.TRIP):
        assert half[kind, "a"].hours == pytest.approx(found[kind, "a"].hours / 2)
        # A fault with any short hour is an interruption.
        assert half[kind, "a"].faults == found[kind, "a"].faults


def test_a_fault_downstream_counts_only_for_the_loads_behind_it():
    n = templates.BUILDERS["eh_microgrid"]()
    homes = B.layout_of(n, outside={"mainland"}, loads=["residential"])
    assert "hospital" not in {p.where for p in B.board_faults(homes)}


def _hours_named(names, power):
    """A row of three boards with a unit on each end and a load on each; what one end sends goes through the middle."""
    a, b, c = names
    rows = [("g1", a), ("town", a), ("line", a), ("line", b), ("ward", b), ("cable", b), ("cable", c), ("g2", c), ("shop", c)]  # fmt: skip
    layout = B.Layout(
        {x: (x,) for x in names},
        tuple(B.Connection(x, s) for x, s in rows),
        frozenset({"g1", "g2"}),
        frozenset({"town", "ward", "shop"}),
        both_ways=frozenset({"line", "cable"}),
        power={"g1": power, "g2": power, "line": 50.0, "cable": 50.0},
        needs={"town": 10.0, "ward": 10.0, "shop": 10.0},
    )
    states = [layout.harmless(opened=x) for x in layout.connections]
    states += [layout.harmless({x}) for x in names]
    return states, B.hours_of(B.board_faults(layout))


@pytest.mark.parametrize("power", [8.0, 15.0, 20.0, 40.0])
@pytest.mark.parametrize("name", ["in", "out", "load", "source", "sink"])
@pytest.mark.parametrize("at", [0, 1, 2])
def test_the_name_of_a_board_changes_no_hour(name, at, power):
    names = ["b0", "b1", "b2"]
    plain = _hours_named(names, power)
    names[at] = name
    assert _hours_named(names, power) == plain


def test_a_link_carries_one_way_and_a_line_both():
    def of(both):
        return B.Layout(
            {"a": ("a",), "b": ("b",)},
            (
                B.Connection("tie", "a"),
                B.Connection("tie", "b"),
                B.Connection("g", "b"),
                B.Connection("load", "a"),
            ),
            frozenset({"g"}),
            frozenset({"load"}),
            frozenset({"tie"} if both else ()),
        )

    assert of(True).served() == {"load"}
    with pytest.raises(B.LayoutError, match="no path"):
        of(False)


def test_a_second_feeder_goes_to_the_section_the_load_is_not_on():
    whole = B.Layout(
        {"a": ("a",)},
        tuple(B.Connection(x, "a") for x in ("g1", "g2", "load")),
        frozenset({"g1", "g2"}),
        frozenset({"load"}),
    )
    split = B.in_two(whole, "a", {"g2", "load"}, {"load"})
    assert {c.section for c in split.connections if c.element == "load"} == {
        "a",
        "a (2)",
    }


def test_a_link_of_the_network_carries_back_only_if_it_may():
    n = templates.BUILDERS["eh_microgrid"]()
    read = lambda: B.layout_of(n, outside={"mainland"}, loads=n.loads.index)  # noqa: E731
    assert "links/hospital_feeder" not in read().both_ways
    n.links.loc["hospital_feeder", "p_min_pu"] = -1.0
    assert "links/hospital_feeder" in read().both_ways


def test_two_sections_are_offered_only_where_two_feed_the_board():
    dc, mg = data_centre(), microgrid()
    assert [B.can_split(dc, b) for b in dc.boards] == [True, True]
    assert [B.can_split(mg, b) for b in mg.boards] == [True, True]
    n = templates.BUILDERS["eh_microgrid"]()
    one = B.layout_of(n, outside={"mainland"}, loads=n.loads.index)
    assert not B.can_split(one, "hospital")
    alone = B.Layout(
        {"a": ("a",)},
        (B.Connection("g", "a"), B.Connection("load", "a")),
        frozenset({"g"}),
        frozenset({"load"}),
    )
    assert not B.can_split(alone, "a")
    assert not B.can_split(board(), "a")


@pytest.mark.parametrize("name", sorted(templates.BUILDERS))
def test_every_template_has_its_boards_read(name):
    from services.adequacy.link_supply import loop_scope

    n = templates.BUILDERS[name]()
    if n.loads.empty or name == "eh_ipp_hybrid":
        pytest.skip("no load to keep supplied")
    outside = loop_scope(n).excluded_buses
    electric = [
        x for x in n.loads.index if n.buses.carrier[n.loads.bus[x]] in ("AC", "DC")
    ]
    layout = B.layout_of(n, outside=outside, loads=electric)
    assert set(layout.boards) == {
        b for b in n.buses.index if n.buses.carrier[b] == "AC" and b not in outside
    }
    assert B.hours_of(B.board_faults(layout)) > 0


def test_a_wrong_layout_or_split_is_refused():
    whole = data_centre()
    for args, words in (
        (("nowhere", {"x"}), "no board in one piece"),
        (("dc_mv", {"x"}), "is not on"),
        (("dc_mv", ()), "something on it"),
        (("dc_mv", whole.on("dc_mv")), "something on it"),
        (("dc_mv", DC_SECOND, {"generators/genset_1"}), "is no load"),
    ):
        with pytest.raises(B.LayoutError, match=words):
            B.in_two(whole, *args)
    for shares, words in (({"x": 0.1}, "no section"), ({"dc_mv": 1.1}, "between 0")):
        with pytest.raises(B.LayoutError, match=words):
            B.board_faults(whole, short_share=shares)
    with pytest.raises(B.LayoutError, match="above 0"):
        B.Rates(math.nan)


def test_what_a_section_fault_takes_from_the_other_section():
    """A second board hangs on section 1 and has an engine of its own; a third hangs on section 2."""
    layout = B.Layout(
        {"m": ("m1", "m2"), "far": ("far",), "off": ("off",)},
        tuple(
            B.Connection(x, s)
            for x, s in [
                ("grid", "m1"),
                ("battery", "m1"),
                ("town", "m1"),
                ("engine", "m2"),
                ("both", "m1"),
                ("both", "m2"),
                ("cable", "m1"),
                ("cable", "far"),
                ("own engine", "far"),
                ("ward", "far"),
                ("cable 2", "m2"),
                ("cable 2", "off"),
                ("office", "off"),
                ("sun", "off"),
            ]
        ),
        frozenset({"grid", "engine", "own engine", "sun"}),
        frozenset({"town", "both", "ward", "office"}),
        frozenset({"cable"}),
    )
    first = B.section_loss(layout, "m1")
    # The sun stays: its board is still on section 2, though that cable only carries towards the board.
    gone = {"grid", "battery", "town", "cable", "own engine", "ward"}
    assert first.lost == gone
    assert first.apart == {"ward"}
    assert first.second_feed == {"both"}
    second = B.section_loss(layout, "m2")
    assert second.lost == {"engine", "cable 2", "office", "sun"}
    assert second.apart == {"office"}
    assert second.second_feed == {"both"}
    with pytest.raises(B.LayoutError, match="not one of two sections"):
        B.section_loss(layout, "far")


def test_a_board_that_feeds_into_the_other_section_stays_with_what_is_on_it():
    """A solar field on a board of its own, whose cable only carries towards section 2; and a cable from section 1 to
    that same board, which goes with section 1."""
    layout = B.Layout(
        {"m": ("m1", "m2"), "field": ("field",)},
        tuple(
            B.Connection(x, s)
            for x, s in [
                ("grid", "m1"),
                ("engine", "m2"),
                ("out", "field"),
                ("out", "m2"),
                ("spare", "m1"),
                ("spare", "field"),
                ("sun", "field"),
                ("town", "m2"),
            ]
        ),
        frozenset({"grid", "engine", "sun"}),
        frozenset({"town"}),
    )
    assert B.section_loss(layout, "m1").lost == {"grid", "spare"}
    assert B.section_loss(layout, "m2").lost == {"engine", "out", "town"}


# A board fault and a grid outage at the same time (GK A2, 28 December).


@pytest.mark.parametrize(
    "grid_hours, hours, places", [(97.7, 0.031, 3), (2.6, 0.0008, 4)]
)
def test_a_board_fault_during_a_grid_outage_by_hand(grid_hours, hours, places):
    """2 x 10 connections x 0.139 h/yr x H / 8,760: either of the two may come first."""
    found = B.coincidence(10, grid_hours=grid_hours, grid_outages=3.0)
    assert (found.kind, found.connections, found.share) == (B.COINCIDENCE, 10, 1.0)
    assert round(found.hours, places) == hours


def test_the_coincidence_counts_as_outages_in_both_orders():
    """10 x (1 / 650 + 1 / 1,000) x 97.7 / 8,760 board faults in a grid outage, bus and breaker as in the hours, and
    3 grid outages x 10 x 0.139 / 8,760 the other way: 0.00076 a year."""
    found = B.coincidence(10, grid_hours=97.7, grid_outages=3.0)
    assert found.faults == pytest.approx(
        10 * (1 / 650 + 1 / 1000) * 97.7 / 8760 + 3 * 10 * 0.13905 / 8760, rel=1e-3
    )
    assert found.faults == pytest.approx(0.00076, abs=5e-6)


def test_the_coincidence_uses_the_rates_it_is_given():
    bad, published = (
        B.coincidence(10, grid_hours=97.7, grid_outages=3.0, rates=r)
        for r in (B.BAD_END, B.PUBLISHED)
    )
    during = 97.7 / 8760
    assert published.hours == pytest.approx(2 * 10 * B.PUBLISHED.hours * during)
    assert published.faults == pytest.approx(
        10 * B.PUBLISHED.faults * during + 3 * 10 * B.PUBLISHED.hours / 8760
    )
    assert published.hours < bad.hours and published.faults != bad.faults


@pytest.mark.parametrize("connections", [-3, True, 2.5, "10", None])
def test_connections_that_are_no_count_are_refused(connections):
    with pytest.raises(B.LayoutError, match="whole number"):
        B.coincidence(connections, grid_hours=97.7, grid_outages=3.0)


def test_a_site_without_a_connection_has_no_coincidence():
    found = B.coincidence(0, grid_hours=97.7, grid_outages=3.0)
    assert found.hours == 0.0 and found.faults == 0.0


@pytest.mark.parametrize(
    "grid_hours, grid_outages",
    [
        (None, 3.0),
        (97.7, None),
        (-1.0, 3.0),
        (float("nan"), 3.0),
        (9000.0, 3.0),
        (97.7, -1.0),
    ],
)
def test_the_coincidence_is_never_worked_out_from_a_value_that_is_not_known(
    grid_hours, grid_outages
):
    with pytest.raises(B.LayoutError):
        B.coincidence(10, grid_hours=grid_hours, grid_outages=grid_outages)


def test_the_coincidence_counts_every_connection_of_the_boards_the_split_adds_too():
    """By hand, the data centre: 12 on the main board and 4 on the IT board; in two sections with two second feeders,
    2 more breakers and the coupler."""
    one = data_centre()
    two = B.in_two(one, "dc_mv", DC_SECOND, (COOLING, OFFICES))
    assert B.connections_of(B.board_faults(one)) == 16
    assert B.connections_of(B.board_faults(two)) == 19


@pytest.mark.parametrize("grid_hours, grid_outages", [(0.0, 0.0), (8760.0, 3.0)])
def test_the_coincidence_takes_a_grid_never_out_and_always_out(
    grid_hours, grid_outages
):
    found = B.coincidence(10, grid_hours=grid_hours, grid_outages=grid_outages)
    assert found.hours == pytest.approx(20 * B.BAD_END.hours * grid_hours / 8760)


def test_an_endless_count_of_grid_outages_is_not_known():
    with pytest.raises(B.LayoutError):
        B.coincidence(10, grid_hours=1.0, grid_outages=float("inf"))
