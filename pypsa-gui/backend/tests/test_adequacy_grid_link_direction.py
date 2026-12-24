# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-14: which side of a grid link is the site, when no critical bus says so.

A link drawn from the site to the grid was read the wrong way round. In order,
these decide: the only side with load; the only direction the link can carry
power; else its first bus is taken as the grid, and a note says so."""

import numpy as np
import pypsa
import pytest

from services.adequacy.archetypes import hub_boundary_copy
from services.adequacy.eh_stages import sites_marked_since
from services.adequacy.link_supply import loop_scope, sampled_fleet
from services.adequacy.mc import mc_adequacy

SITE_MW = [6.0, 14.0, 23.0, 31.0, 38.0, 44.0]


def _net(
    turned=False,
    *,
    site=True,
    town=35.0,
    towards_site=1.0,
    towards_grid=0.0,
    eff=1.0,
    critical=(),
):
    """A site (load, small gensets) and a grid with a town, joined by one link.
    ``turned`` draws the same link from the site; its loss then falls on the
    other end, as PyPSA defines ``efficiency``."""
    n = pypsa.Network()
    n.set_snapshots(range(6))
    n.snapshot_weightings.loc[:, :] = 20.0
    for bus in ("site", "grid"):
        n.add("Bus", bus, carrier="AC")
    if critical:
        n.buses["eh_critical"] = [b in critical for b in n.buses.index]
    if site:
        n.add("Load", "works", bus="site", p_set=SITE_MW)
    if town:
        n.add("Load", "town", bus="grid", p_set=town)
    for name, bus, mw, q in (
        ("s1", "site", 20.0, 0.05),
        ("s2", "site", 15.0, 0.05),
        ("s3", "site", 10.0, 0.1),
        ("g1", "grid", 30.0, 0.04),
        ("g2", "grid", 25.0, 0.1),
    ):
        n.add("Generator", name, bus=bus, p_nom=mw)
        n.generators.loc[name, ["outage_rate_value", "mttr_hours"]] = [q, 10.0]
    ends = ("site", "grid") if turned else ("grid", "site")
    limits = (
        {"p_max_pu": towards_grid, "p_min_pu": -np.asarray(towards_site)}
        if turned
        else {"p_max_pu": towards_site, "p_min_pu": -np.asarray(towards_grid)}
    )
    n.add(
        "Link", "tie", bus0=ends[0], bus1=ends[1], p_nom=12.0, efficiency=eff, **limits
    )
    n.links["eh_role"] = "grid_import"
    n.links.loc["tie", ["outage_rate_value", "mttr_hours"]] = [0.02, 10.0]
    return n


def _hours(n):
    return mc_adequacy(sampled_fleet(n), draws=400, max_draws=400, seed=7)["lole_hours"]


# ── the direction of the link ───────────────────────────────────────────────


@pytest.mark.parametrize("towards_site", [1.0, [1.0, 0.5, 0.0, 1.0, 0.25, 1.0]])
def test_a_one_way_link_reads_the_same_drawn_either_way(towards_site):
    usual, turned = (_net(t, towards_site=towards_site) for t in (False, True))
    for n in (usual, turned):
        scope = loop_scope(n)
        assert scope.excluded_buses == ["grid"]
        assert scope.site_assumed is None
        assert scope.import_cap_mw == pytest.approx(12.0 * np.ones(6) * towards_site)
    assert _hours(turned) == _hours(usual) > 0


@pytest.mark.parametrize("critical", [(), ("site",)])
def test_the_loss_of_a_one_way_link_follows_the_way_it_is_drawn(critical):
    usual, turned = (
        loop_scope(_net(t, eff=0.9, critical=critical)) for t in (False, True)
    )
    assert usual.excluded_buses == turned.excluded_buses == ["grid"]
    assert usual.import_cap_mw == pytest.approx(12.0 * 0.9)
    assert turned.import_cap_mw == pytest.approx(12.0)


def test_a_critical_bus_decides_before_everything_else():
    for turned in (False, True):
        n = _net(turned, towards_grid=1.0, critical=("site",))
        scope = loop_scope(n)
        assert scope.excluded_buses == ["grid"] and scope.site_assumed is None
    # also against the only direction: the marked side can only send
    marked = _net(critical=("grid",))
    assert loop_scope(marked).excluded_buses == ["site"]


# ── the side with load ──────────────────────────────────────────────────────


@pytest.mark.parametrize("turned", [False, True])
def test_the_only_side_with_load_is_the_site(turned):
    n = _net(turned, town=0.0, towards_grid=1.0)
    scope = loop_scope(n)
    assert scope.excluded_buses == ["grid"]
    assert _hours(n) == _hours(_net(town=0.0, towards_grid=1.0)) > 0
    # against the way the link is drawn, so the result says what it rests on
    if turned:
        assert "because only the “site” side has load" in scope.site_assumed[0]["text"]
    else:
        assert scope.site_assumed is None


@pytest.mark.parametrize("towards_grid", [0.0, 1.0], ids=["one way", "both ways"])
@pytest.mark.parametrize("turned", [False, True])
def test_a_plant_without_load_that_sells_to_a_town_gets_the_note(turned, towards_grid):
    """The town is the only load, so it is taken as the site; the usual link says otherwise."""
    n = _net(turned, site=False, towards_grid=towards_grid)
    scope = loop_scope(n)
    assert scope.excluded_buses == ["site"]
    if turned and towards_grid:  # drawn as the load says
        assert scope.site_assumed is None
        return
    (row,) = scope.site_assumed
    assert (row["site_bus"], row["grid_bus"], row["link"]) == ("grid", "site", "tie")
    assert row["reason"] == "because only the “grid” side has load"
    (note,) = (s for s in sampled_fleet(n).fleet_notes if "This figure takes" in s)
    assert "“grid” as the site" in note and "mark a critical bus" in note
    # a mark on the plant's side settles it, and the note goes
    n.buses["eh_critical"] = [b == "site" for b in n.buses.index]
    assert (
        loop_scope(n).excluded_buses == ["grid"] and loop_scope(n).site_assumed is None
    )
    assert sites_marked_since([row], n) == ["tie"]


def test_two_links_the_load_reads_against_the_drawing_get_one_note():
    n = _net(True, town=0.0, towards_grid=1.0)
    n.add("Link", "tie2", bus0="site", bus1="grid", p_nom=5.0, p_min_pu=-1.0)
    n.links["eh_role"] = "grid_import"
    n.links.loc["tie2", ["outage_rate_value", "mttr_hours"]] = [0.02, 10.0]
    scope = loop_scope(n)
    assert scope.excluded_buses == ["grid"] and scope.import_cap_mw == pytest.approx(
        17.0
    )
    assert [row["link"] for row in scope.site_assumed] == ["tie"]


@pytest.mark.parametrize("turned", [False, True])
def test_a_load_that_is_switched_off_does_not_count(turned):
    n = _net(turned, towards_grid=1.0)
    n.loads.loc["town", "active"] = False
    assert loop_scope(n).excluded_buses == ["grid"]


@pytest.mark.parametrize("turned", [False, True])
def test_a_link_that_can_only_send_away_from_the_load_brings_nothing(turned):
    """The side without load can't be the site, or the study would say 0 h short. The link's only way says
    otherwise, so the note stands with the figure."""
    n = _net(turned, town=0.0, towards_site=0.0, towards_grid=1.0)
    scope = loop_scope(n)
    assert scope.excluded_buses == ["grid"]
    assert scope.import_cap_mw == pytest.approx(np.zeros(6))
    for keep in (False, True):
        said, link = sampled_fleet(n, keep_zero_capacity=keep).fleet_notes
        assert (
            said.startswith("This figure takes “site” as the site")
            and "only the “site” side has load" in said
        )
        assert (
            link
            == "import Link tie: it can only send power away from the site; not counted"
        )


@pytest.mark.parametrize("both_ways", [False, True])
def test_a_link_that_carries_nothing_is_not_said_to_send_power_away(both_ways):
    """Closed both ways by its limits, or open both ways with no capacity."""
    share = 1.0 if both_ways else 0.0
    n = _net(False, town=0.0, towards_site=share, towards_grid=share)
    if both_ways:
        n.links["p_nom"] = 0.0
    notes = sampled_fleet(n, keep_zero_capacity=True).fleet_notes
    assert not any("send power away" in note for note in notes)


@pytest.mark.parametrize("left", ["plant", "town"])
def test_a_link_with_critical_buses_on_both_sides_is_settled_by_taking_one_off(left):
    """The buses that were critical count, wherever they are on their side; the bus on offer is another one."""
    n = _net()
    n.add("Bus", ["plant", "town"], eh_critical=False)
    row = {
        "link": "tie", "site_mark": "site", "grid_mark": "grid",
        "site_critical": ["plant"], "grid_critical": ["town"],
    }  # fmt: skip
    n.buses.loc[["plant", "town"], "eh_critical"] = True
    assert sites_marked_since([row], n) == []
    n.buses.loc[["plant", "town"], "eh_critical"] = [
        b == left for b in ("plant", "town")
    ]
    assert sites_marked_since([row], n) == ["tie"]


# ── nothing decides ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("limits", [{"towards_grid": 1.0}, {"towards_site": 0.0}])
def test_when_nothing_decides_the_first_bus_is_the_grid_and_a_note_says_so(limits):
    for turned, site, grid in ((False, "site", "grid"), (True, "grid", "site")):
        n = _net(turned, **limits)
        scope = loop_scope(n)
        assert scope.excluded_buses == [grid]
        assert scope.site_assumed[0]["site_bus"] == site
        assert scope.site_assumed[0]["grid_bus"] == grid
        (note,) = [
            s for s in sampled_fleet(n).fleet_notes if s.startswith("This figure takes")
        ]
        assert note.startswith(
            f"This figure takes “{site}” as the site and “{grid}” as the grid side"
        )
        assert "mark a critical bus" in note
        assert scope.as_payload()["site_assumed"] == scope.site_assumed
        result = mc_adequacy(sampled_fleet(n), draws=20, max_draws=20)
        assert result["site_assumed"] == scope.site_assumed
        assert note in result["fleet_notes"]


@pytest.mark.parametrize("turned", [False, True])
def test_a_critical_bus_on_both_sides_decides_nothing(turned):
    both = ("site", "grid")
    # the next rules decide where they can
    one_way = loop_scope(_net(turned, critical=both))
    assert (one_way.excluded_buses, one_way.site_assumed) == (["grid"], None)
    only_site_load = loop_scope(_net(turned, town=0.0, towards_grid=1.0, critical=both))
    assert only_site_load.excluded_buses == ["grid"]
    if turned:
        assert (
            "because both sides have a critical bus and only the “site” side has load"
            in (only_site_load.site_assumed[0]["text"])
        )
    else:
        assert only_site_load.site_assumed is None
    # else the drawing does, and the note says which marks stand in the way
    n = _net(turned, towards_grid=1.0, critical=both)
    scope = loop_scope(n)
    (row,) = scope.site_assumed
    g, h = ("site", "grid") if turned else ("grid", "site")
    assert scope.excluded_buses == [g]
    assert (row["site_critical"], row["grid_critical"]) == ([h], [g])
    assert "because both sides have a critical bus and the link" in row["text"]
    (note,) = (s for s in sampled_fleet(n).fleet_notes if "This figure" in s)
    assert "take the critical mark off the side that is not the site" in note
    assert "mark a critical bus" not in note
    # the marks were there when the study ran: only taking one side's off settles it
    assert sites_marked_since([row], n) == []
    assert sites_marked_since([row], _net(critical=("site",))) == ["tie"]
    assert sites_marked_since([row], _net()) == []


def test_the_note_goes_once_the_site_is_marked():
    n = _net(True, towards_grid=1.0)
    n.buses["eh_critical"] = [b == "site" for b in n.buses.index]
    rows = loop_scope(_net(True, towards_grid=1.0)).site_assumed
    assert sites_marked_since(rows, n) == [rows[0]["link"]]
    assert sites_marked_since(rows, _net()) == sites_marked_since([], n) == []
    # another pair of sides stays open: the mark does not settle it
    other = {**rows[0], "link": "tie2", "site_mark": "elsewhere", "grid_mark": "gone"}
    assert sites_marked_since([other, *rows], n) == [rows[0]["link"]]
    # both offered buses marked: still open
    assert sites_marked_since(rows, _net(critical=("site", "grid"))) == []
    assert loop_scope(n).site_assumed is None
    assert "site_assumed" not in loop_scope(n).as_payload()
    assert not any("This figure" in s for s in sampled_fleet(n).fleet_notes)
    assert "site_assumed" not in mc_adequacy(sampled_fleet(n), draws=20, max_draws=20)
    assert _hours(n) == _hours(_net(towards_grid=1.0))


@pytest.mark.parametrize("tagged_column", [False, True])
@pytest.mark.parametrize("turned", [False, True])
def test_a_link_known_by_its_poc_bus_compares_with_the_side_without_it(
    turned, tagged_column
):
    """The hub study then takes the side without the PoC, whatever the loads."""
    from models.energy_hub import ArchetypePack

    n = _net(turned, towards_grid=1.0)
    n.links["eh_role"] = "import"
    if not tagged_column:
        n.links = n.links.drop(columns="eh_role")
    n.buses["eh_poc"] = [b == "grid" for b in n.buses.index]
    _copy, info = hub_boundary_copy(
        n, ArchetypePack.model_construct(import_overlay=_overlay())
    )
    assert info["hub_buses"] == ["site"]
    (row,) = loop_scope(n).site_assumed
    assert row["hub_study_differs"] is (row["site_bus"] != "site")


def test_the_mark_goes_to_the_links_own_bus_when_it_has_load():
    """Also when another bus of that side has more, and when the side has none."""
    n = _net(towards_grid=1.0)
    n.add("Bus", "hall", carrier="AC")
    n.add("Line", "feeder", bus0="site", bus1="hall", s_nom=99.0, x=0.1, r=0.01)
    n.add("Load", "works2", bus="hall", p_set=90.0)
    (row,) = loop_scope(n).site_assumed
    assert (row["site_mark"], row["grid_mark"]) == ("site", "grid")
    bare = _net(site=False, town=0.0, towards_grid=1.0)
    (row,) = loop_scope(bare).site_assumed
    assert (row["site_mark"], row["grid_mark"]) == ("site", "grid")


def test_the_scope_note_names_the_side_and_an_idle_load_does_not_count():
    scope = loop_scope(_net(towards_grid=1.0))
    assert scope.site_assumed[0]["text"] in scope.note
    # a load that never draws is no load
    idle = _net(town=0.0, towards_grid=1.0)
    idle.add("Load", "spare", bus="grid", p_set=0.0)
    assert loop_scope(idle).site_assumed is None


@pytest.mark.parametrize("turned", [False, True])
def test_the_note_says_when_the_hub_study_takes_the_other_side(turned):
    """The hub study takes the side with the largest load, here the town."""
    from models.energy_hub import ArchetypePack

    n = _net(turned, towards_grid=1.0)
    _copy, info = hub_boundary_copy(
        n, ArchetypePack.model_construct(import_overlay=_overlay())
    )
    assert info["hub_buses"] == ["grid"]
    (row,) = loop_scope(n).site_assumed
    assert row["hub_study_differs"] is (row["site_bus"] != "grid")
    note = next(
        s for s in sampled_fleet(n).fleet_notes if s.startswith("This figure takes")
    )
    assert ("The hub study takes “grid” as the site" in note) is row[
        "hub_study_differs"
    ]


def _overlay():
    from models.energy_hub import ImportOverlaySpec

    return ImportOverlaySpec(import_carriers=[])


# ── several links ───────────────────────────────────────────────────────────


def test_two_one_way_links_drawn_different_ways_serve_one_site():
    n = _net()
    n.add(
        "Link", "tie2", bus0="site", bus1="grid", p_nom=5.0, p_min_pu=-1.0, p_max_pu=0.0
    )
    n.links["eh_role"] = "grid_import"
    n.links.loc["tie2", ["outage_rate_value", "mttr_hours"]] = [0.02, 10.0]
    scope = loop_scope(n)
    assert scope.mode == "hub_side" and scope.excluded_buses == ["grid"]
    assert scope.import_cap_mw == pytest.approx(17.0)


@pytest.mark.parametrize("both_ways_first", [False, True])
def test_a_link_that_decides_settles_the_same_two_sides_for_the_others(both_ways_first):
    n = _net(True, towards_grid=1.0 if both_ways_first else 0.0)
    back = 0.0 if both_ways_first else 1.0
    n.add(
        "Link",
        "tie2",
        bus0="site",
        bus1="grid",
        p_nom=5.0,
        p_min_pu=-1.0,
        p_max_pu=back,
    )
    n.links["eh_role"] = "grid_import"
    n.links.loc["tie2", ["outage_rate_value", "mttr_hours"]] = [0.02, 10.0]
    scope = loop_scope(n)
    assert scope.excluded_buses == ["grid"] and scope.site_assumed is None
    assert scope.import_cap_mw == pytest.approx(17.0)


@pytest.mark.parametrize("drawn_alike", [False, True])
def test_two_links_nothing_decides_get_one_note_and_one_reading(drawn_alike):
    n = _net(towards_grid=1.0)
    ends = ("grid", "site") if drawn_alike else ("site", "grid")
    n.add("Link", "tie2", bus0=ends[0], bus1=ends[1], p_nom=5.0, p_min_pu=-1.0)
    n.links["eh_role"] = "grid_import"
    n.links.loc["tie2", ["outage_rate_value", "mttr_hours"]] = [0.02, 10.0]
    scope = loop_scope(n)
    assert scope.excluded_buses == ["grid"]
    assert [row["link"] for row in scope.site_assumed] == ["tie"]
    assert scope.import_cap_mw == pytest.approx(17.0)


def test_the_bus_to_mark_carries_the_load_of_its_side():
    """The mark also tells the hub study which load to protect."""
    n = _net(towards_grid=1.0)
    n.add("Bus", ["hall", "yard"], carrier="AC")
    n.add("Link", ["feeder", "small"], bus0="site", bus1=["hall", "yard"], p_nom=60.0)
    n.links["eh_role"] = [{"tie": "grid_import"}.get(lk, "") for lk in n.links.index]
    n.loads.loc["works", "bus"] = "hall"
    n.add("Load", "lamps", bus="yard", p_set=1.0)
    n.add("Load", "off", bus="site", p_set=99.0, active=False)
    (row,) = loop_scope(n).site_assumed
    assert (row["site_bus"], row["site_mark"]) == ("site", "hall")
    assert (row["grid_bus"], row["grid_mark"]) == ("grid", "grid")


# ── the shipped templates ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "tid",
    [
        "eh_ammonia_staged",
        "eh_concentrator_staged",
        "eh_datacenter",
        "eh_datacenter_staged",
        "eh_h2_hub",
        "eh_h2_hub_staged",
        "eh_ipp_hybrid",
        "eh_microgrid",
        "eh_microgrid_staged",
    ],
)
def test_no_template_rests_on_an_assumed_side(tid):
    from tests.test_energy_hub_templates_e2e import T, build_for_solve

    scope = loop_scope(build_for_solve(T, tid))
    assert scope.site_assumed is None
    if tid != "eh_ipp_hybrid":  # another line joins its two sides
        assert scope.excluded_buses in (["grid"], ["mainland"])


# ── after the click ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize(
    ("edited", "marked", "settled"),
    [
        (True, "site", True),
        (True, "grid", True),
        (True, None, False),
        (False, "site", False),
        (None, "site", False),
    ],
)
def test_the_study_names_the_links_a_mark_has_settled(
    monkeypatch, nested, edited, marked, settled
):
    """Also when the user confirms the side already used."""
    from routers import results

    rows = loop_scope(_net(towards_grid=1.0)).site_assumed
    live = _net(towards_grid=1.0, critical=(marked,) if marked else ())
    monkeypatch.setattr(results.PyPSAService, "get_network", lambda: live)
    study = (
        {"result": {"metrics": {"site_assumed": rows}}}
        if nested
        else {"site_assumed": rows}
    )
    links = [rows[0]["link"]] if settled else []
    assert results._sites_marked({"edited_since_study": edited, **study}) == links


def test_a_study_without_an_assumed_side_names_no_link(monkeypatch):
    from routers import results

    monkeypatch.setattr(
        results.PyPSAService, "get_network", lambda: _net(critical=("site",))
    )
    for study in ({}, {"result": None}, {"result": {"metrics": {}}}):
        assert results._sites_marked({"edited_since_study": True, **study}) == []


@pytest.mark.parametrize("study", ["mc", "coupling_loop", "margin_loop"])
def test_each_status_answer_names_the_links_a_mark_has_settled(monkeypatch, study):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routers import results

    rows = loop_scope(_net(towards_grid=1.0)).site_assumed
    record = {"status": "done", "site_assumed": rows}
    if study == "mc":
        record = {"status": "done", "result": {"metrics": {"site_assumed": rows}}}
    monkeypatch.setattr(
        results.PyPSAService, "get_network", lambda: _net(critical=("site",))
    )
    monkeypatch.setitem(results._state, study, record)
    monkeypatch.setattr(results._study_state, "edited_since", lambda st: True)
    app = FastAPI()
    app.include_router(results.results_router)
    path = next(
        r.path
        for r in results.results_router.routes
        if r.path.endswith(f"/{study}") and "GET" in r.methods
    )
    assert TestClient(app).get(path).json()["sites_marked"] == ["tie"]
