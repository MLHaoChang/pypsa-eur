# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-52: a load that nothing joins to the site or to the grid dropped out of the
certification of an energy hub, which could then read "pass". The study now
refuses at its start and names every such load.
"""

from __future__ import annotations

import pandas as pd
import pytest

from services.adequacy import archetypes as A
from services.adequacy import engine_revision as R
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import simulate
from tests.test_energy_hub_mc_certify import _cert, _cert_network, _pack, _run

ONE = (
    "Load “camp” on bus “camp” has no connection to the site or to the grid. Connect it, switch it off or "
    "delete it, then run the study again."
)


HALL = (
    "Load “hall” on bus “hall” is on a part of the site that no connection joins to the rest. Connect the parts, "
    "or study them as two projects."
)
LAST = " The study can only check the reliability of one connected site."


MARK = " If a load named here is a customer of the grid, tick “Grid point of connection (PoC)” on the grid's bus."


def _with_camp(mw=5.0, **kw):
    n = _cert_network(units=6, **kw)
    n.add("Bus", "camp", carrier="AC")
    n.add("Load", "camp", bus="camp", p_set=mw)
    return n


def _link(n, name, bus0, bus1, **kw):
    n.add("Link", name, bus0=bus0, bus1=bus1, carrier="AC", **({"p_nom": 20.0} | kw))
    n.links["eh_role"] = n.links["eh_role"].fillna("")
    return n


def test_the_certification_is_refused_and_names_the_load():
    assert A.unconnected_refusal(_with_camp()) == ONE
    got = _cert(_run(_with_camp(), _pack()))
    assert got.status == "not_established" and got.note == ONE


def test_all_of_them_are_named_at_once():
    n = _with_camp()
    n.add("Bus", "well", carrier="AC")
    n.add("Load", "pump", bus="well", p_set=0.0)
    n.loads_t.p_set["pump"] = pd.Series([0.0] * 167 + [1.0], index=n.snapshots)
    n.add("Load", "hut", bus="camp", p_set=1.0)
    assert A.unconnected_refusal(n) == (
        "Loads “camp” on bus “camp”, “pump” on bus “well” and “hut” on bus “camp” have no connection to the site or "
        "to the grid. Connect them, switch them off or delete them, then run the study again."
    )


@pytest.mark.parametrize("more", [0, 2])
def test_five_are_named_and_the_others_counted(more):
    n = _with_camp()
    for i in range(4 + more):
        n.add("Load", f"hut {i}", bus="camp", p_set=1.0)
    said = A.unconnected_refusal(n)
    if more:
        assert (
            "“hut 3” on bus “camp” and 2 more have no connection" in said
            and "hut 4" not in said
        )
    else:
        assert (
            "“hut 2” on bus “camp” and “hut 3” on bus “camp” have no connection" in said
        )


def test_a_camp_with_a_diesel_of_its_own_is_refused_too():
    n = _with_camp()
    n.add("Generator", "diesel", bus="camp", carrier="gas", p_nom=50.0)
    assert A.unconnected_refusal(n) == ONE


@pytest.mark.parametrize(
    "way",
    [
        dict(bus0="hub", bus1="camp"),
        dict(bus0="hub", bus1="camp", p_max_pu=0.0),  # shut in every hour
        dict(bus0="hub", bus1="camp", p_nom=0.0),  # drawn and not built
        dict(bus0="hub", bus1="camp", active=False),
        dict(bus0="grid", bus1="camp"),  # the grid's own customer
    ],
    ids=["open", "shut", "not built", "off", "grid"],
)
def test_a_load_with_a_drawn_connection_is_not_refused(way):
    n = _link(_with_camp(), "way", **way)
    assert A.unconnected_loads(n) == ([], [])
    _copy, info = A.hub_boundary_copy(n, _pack())
    assert ("camp" in info["hub_buses"]) is (way["bus0"] == "hub")


def _with_hall(grid="grid", mw=5.0, reverse=False, **kw):
    """A hall with an import of its own, from the hub's grid or from another."""
    n = _cert_network(units=6)
    n.add("Bus", "hall", carrier="AC")
    if grid not in n.buses.index:
        n.add("Bus", grid, carrier="AC")
    n.add("Load", "hall", bus="hall", p_set=mw)
    _link(n, "import 2", *(("hall", grid) if reverse else (grid, "hall")), **kw)
    n.links.at["import 2", "eh_role"] = "grid_import"
    return n


@pytest.mark.parametrize("grid", ["grid", "grid 2"])
@pytest.mark.parametrize(
    "way",
    [
        dict(),
        dict(p_max_pu=0.0),
        dict(p_nom=0.0),
        dict(reverse=True, p_min_pu=-1.0, p_max_pu=0.0),
        dict(reverse=True, p_min_pu=-1.0),
    ],
    ids=["open", "shut", "not built", "drawn backwards", "both ways, drawn backwards"],
)
def test_a_part_with_an_import_of_its_own_is_refused_and_named(grid, way):
    """It was taken for the grid side, and its load dropped out (GK A2's review of E4-52)."""
    n = _with_hall(grid, **way)
    one_way = way in (dict(), dict(reverse=True, p_min_pu=-1.0, p_max_pu=0.0))
    words = (HALL if one_way else HALL + MARK) + LAST
    assert A.unconnected_refusal(n) == words
    with pytest.raises(A.HubBoundaryError, match="part of the site"):
        A.hub_boundary_copy(n, _pack())
    if way != dict(p_nom=0.0):  # the study's own validation stops at a Link of 0 MW
        got = _cert(_run(n, _pack()))
        assert got.status == "not_established" and got.note == words


def _with_village(**way):
    """An idle hall with a grid of its own, and a village on that grid."""
    n = _with_hall("grid 2", mw=0.0, **way)
    n.add("Load", "village", bus="grid 2", p_set=5.0)
    return n


def test_the_customers_of_another_grid_are_not_part_of_the_site():
    n = _with_village()
    assert A.unconnected_refusal(n) is None  # the Link only brings power to the hall
    # The off-grid pack shuts the Link; the study still knows which way it went.
    report = _run(n, _pack())
    assert _cert(report).status == "ok"
    assert any("village" in x and "on the grid side" in x for x in report.notes)


def _with_upstream(**way):
    """A town on a grid that only feeds the hub's grid."""
    n = _cert_network(units=6)
    n.add("Bus", "upstream", carrier="AC")
    n.add("Load", "town", bus="upstream", p_set=9.0)
    _link(n, "up", "upstream", "grid", **way)
    n.links.at["up", "eh_role"] = "grid_import"
    return n


def test_a_town_behind_the_hubs_grid_is_the_grids_customer():
    n = _with_upstream()
    assert A.unconnected_refusal(n) is None
    report = _run(n, _pack())
    assert _cert(report).status == "ok"
    assert [x for x in report.notes if "town" in x] == [
        "Load “town” on bus “upstream” is on the grid side of the connection and isn't counted."
    ]


@pytest.mark.parametrize("marked", [["upstream"], ["upstream", "grid"]])
@pytest.mark.parametrize(
    "way", [dict(p_min_pu=-1.0), dict(p_max_pu=0.0)], ids=["both ways", "shut"]
)
def test_the_mark_settles_a_town_that_may_be_a_part_of_the_site(way, marked):
    n = _with_upstream(**way)
    n.buses.loc["grid", "eh_poc"] = True  # says nothing about the other end
    assert A.unconnected_refusal(n).endswith(MARK + LAST)
    n.buses["eh_poc"] = n.buses.index.isin(marked)
    assert A.unconnected_refusal(n) is None
    assert _cert(_run(n, _pack())).status == "ok"


def test_the_pack_leaves_no_trace_when_it_is_undone():
    n = _with_village()
    before = dict(n.meta)
    undo = A.apply_archetype_pack(n, _pack())
    assert A.unconnected_refusal(n) is None
    undo()
    assert dict(n.meta) == before


def test_the_mark_of_the_grid_settles_a_connection_that_works_both_ways():
    n = _with_village(p_min_pu=-1.0)
    assert A.unconnected_refusal(n).endswith(MARK + LAST)
    n.buses.loc["grid 2", "eh_poc"] = True
    assert A.unconnected_refusal(n) is None
    n.loads.loc["hall", "p_set"] = 5.0
    assert A.unconnected_refusal(n) == HALL + LAST


@pytest.mark.parametrize("p_max_pu", [1.0, 0.0], ids=["open", "shut"])
def test_a_hall_joined_to_the_hub_is_counted_with_it(p_max_pu):
    n = _link(_with_hall(), "tie", "hub", "hall", p_max_pu=p_max_pu)
    assert A.unconnected_refusal(n) is None
    _copy, info = A.hub_boundary_copy(n, _pack())
    assert {"hub", "hall"} <= set(info["hub_buses"])


def test_both_kinds_are_named_together():
    n = _with_hall()
    n.add("Bus", "camp", carrier="AC")
    n.add("Load", "camp", bus="camp", p_set=5.0)
    assert A.unconnected_refusal(n) == f"{ONE} {HALL}{LAST}"


def test_under_the_other_rule_such_a_part_is_counted_as_before():
    n = _with_hall()
    n.links["eh_role"] = ""
    n.buses["eh_poc"] = [b == "grid" for b in n.buses.index]
    assert A.unconnected_refusal(n) is None
    _copy, info = A.hub_boundary_copy(n, _pack())
    assert {"hub", "hall"} <= set(info["hub_buses"])


def test_a_load_on_the_grid_side_is_left_out_and_named():
    n = _cert_network(units=6)
    n.add("Load", "village", bus="grid", p_set=5.0)
    n.add("Load", "idle village", bus="grid", p_set=0.0)
    assert A.unconnected_refusal(n) is None
    report, bare = _run(n, _pack()), _run(_cert_network(units=6), _pack())
    assert _cert(report).status == "ok"
    assert (
        _cert(report).payload["lole_h_per_year"]
        == _cert(bare).payload["lole_h_per_year"]
    )
    assert [x for x in report.notes if "village" in x] == [
        "Load “village” on bus “grid” is on the grid side of the connection and isn't counted."
    ]


@pytest.mark.parametrize("off", ["zero", "inactive", "removed"])
def test_a_load_that_draws_nothing_changes_nothing(off):
    n = _with_camp(0.0 if off == "zero" else 5.0)
    if off == "inactive":
        n.loads.loc["camp", "active"] = False
        n.loads["active"] = n.loads["active"].astype(bool)
    if off == "removed":
        n.remove("Load", "camp")
    assert A.unconnected_refusal(n) is None
    got, bare = (_cert(_run(x, _pack())) for x in (n, _cert_network(units=6)))
    assert got.status == bare.status == "ok"
    assert got.payload["lole_h_per_year"] == bare.payload["lole_h_per_year"]


def test_a_hydrogen_load_stays_out_and_is_named():
    n = _cert_network(units=6)
    n.add("Carrier", "H2")
    n.add("Bus", "tank", carrier="H2")
    n.add("Load", "trucks", bus="tank", p_set=3.0)
    n.add("Generator", "delivered", bus="tank", carrier="H2", p_nom=10.0)
    report = _run(n, _pack())
    bare = _run(_cert_network(units=6), _pack())
    assert (
        _cert(report).payload["lole_h_per_year"]
        == _cert(bare).payload["lole_h_per_year"]
    )
    said = [x for x in report.notes if "trucks" in x]
    assert said == [
        "Load “trucks” on bus “tank” has no connection to the site or to the grid. The outage study leaves it out."
    ]


def test_the_reliability_tab_keeps_the_load_and_never_calls_it_met():
    """Condition 5: the same network in both. The tab counts the load, and says that nothing joins it."""
    fleet = sampled_fleet(_with_camp())
    assert float(fleet.demand[0]) == 105.0
    ((kind, said),) = fleet.reach
    assert kind == "apart"
    assert "No open connection joins “hub_load” with “camp”" in said
    bare = simulate(sampled_fleet(_cert_network(units=6)), draws=200, seed=1)[1].mean()
    assert simulate(fleet, draws=200, seed=1)[1].mean() >= bare


def test_an_older_study_of_such_a_site_reads_out_of_date():
    record = {
        "study": "eh_study",
        "report": {"mc_lole_h": 1.0},
        R.ENGINE_KEY: 13,
    }
    assert R.outdated(record, _with_camp()) is True
    assert R.outdated(record, _with_hall()) is True
    assert R.outdated(record, _cert_network()) is False
    assert R.outdated(record, None) is True
    assert R.outdated(record | {R.ENGINE_KEY: 14}, _with_camp()) is False


def test_without_a_certification_there_is_nothing_to_refuse():
    report = _run(_with_camp(), _pack(), stages=["apply_pack", "ens_solve", "assemble"])
    assert "no connection" not in str(report)


@pytest.mark.parametrize("site, words", [(_with_camp, ONE), (_with_hall, HALL + LAST)])
@pytest.mark.parametrize(
    "stages", [None, ["apply_pack", "ens_solve", "mc_certify", "assemble"]]
)
def test_the_study_refuses_at_its_start_before_any_solve(
    client, install_network, stages, site, words
):
    install_network(site())
    r = client.post(
        "/api/results/eh_study", json={"archetype": "off_grid", "stages": stages}
    )
    assert r.status_code == 422 and r.json()["detail"] == words
    ready = client.get("/api/results/eh_readiness", params={"archetype": "off_grid"})
    assert ready.json()["mc_boundary"]["error"] == words


UNREADABLE = A.UNREADABLE_COPY


def _damaged(table, name, column, value):
    n = _with_hall()
    df = getattr(n, table)
    df[column] = df[column].astype(object)
    df.at[name, column] = value
    return n


def _start_and_page(client):
    asked = client.post("/api/results/eh_study", json={"archetype": "off_grid"})
    page = client.get("/api/results/eh_readiness", params={"archetype": "off_grid"})
    return asked, page


@pytest.mark.parametrize(
    "damage, page_answers",
    [
        (("loads", "hall", "bus", "gone"), True),
        (("links", "import 2", "bus0", "gone"), True),
        *((("loads", "hall", "p_set", v), True) for v in ("ten", [1, 2], 10**400)),
        # The page can't read the size of a connection either way, with or without this check.
        *((("links", "import 2", "p_nom", v), False) for v in ("ten", [1, 2], 10**400)),
        (("links", "import 2", "p_min_pu", 10**400), False),
        *((("links", "import 2", "efficiency", v), True) for v in ("ten", 10**400)),
    ],
)
def test_a_damaged_network_is_refused_in_words(
    client, install_network, damage, page_answers
):
    n = _damaged(*damage)
    with pytest.raises(A.HubBoundaryError, match="can't read a load"):
        A.hub_boundary_copy(n, _pack())
    assert R._every_load_is_connected(n) is False
    install_network(n)
    if page_answers:
        asked, page = _start_and_page(client)
        assert page.json()["mc_boundary"]["error"] == UNREADABLE
    else:
        asked = client.post("/api/results/eh_study", json={"archetype": "off_grid"})
    assert asked.status_code == 422 and asked.json()["detail"] == UNREADABLE


@pytest.mark.parametrize("mark", [{"import 2": [True, False]}, [1], {"import 2": 1}])
def test_a_mark_of_the_pack_from_a_file_is_ignored(client, install_network, mark):
    n = _with_hall()
    n.meta[A.META_DRAWN] = mark
    install_network(n)
    asked, page = _start_and_page(client)
    assert asked.status_code == 422 and asked.json()["detail"] == HALL + LAST
    assert page.json()["mc_boundary"]["error"] == HALL + LAST


def test_the_packs_own_mark_lives_in_copies_and_not_in_files(tmp_path):
    import pypsa

    n = _with_hall()
    undo = A.apply_archetype_pack(n, _pack())
    assert isinstance(n.copy().meta[A.META_DRAWN], A._DrawnEnds)
    n.export_to_netcdf(tmp_path / "n.nc")
    back = pypsa.Network(tmp_path / "n.nc").meta[A.META_DRAWN]
    assert back == n.meta[A.META_DRAWN] and not isinstance(back, A._DrawnEnds)
    undo()
    assert A.META_DRAWN not in n.meta


@pytest.mark.parametrize(
    "name, shown", [("x" * 200_000, "x" * 79 + "…"), ("a\ud800b\nc", "a?b?c")]
)
def test_a_name_that_no_page_can_hold_is_shortened(
    client, install_network, name, shown
):
    n = _with_hall()
    n.loads.rename(index={"hall": name}, inplace=True)
    install_network(n)
    asked, page = _start_and_page(client)
    assert asked.status_code == 422 and f"“{shown}”" in asked.json()["detail"]
    assert f"“{shown}”" in page.json()["mc_boundary"]["error"]
    assert len(asked.content) < 1000


@pytest.mark.parametrize(
    "many, last", [(6, "1 more load is"), (300, "295 more loads are")]
)
def test_five_loads_of_the_grid_are_named_and_the_others_counted(many, last):
    n = _cert_network(units=6)
    grid = str(
        n.links.at[n.links.index[n.links["eh_role"] == "grid_import"][0], "bus0"]
    )
    for i in range(many):
        n.add("Load", f"town {i}", bus=grid, p_set=0.001)
    notes = A.hub_boundary_copy(n, _pack())[1]["loads_left_out"]
    assert len(notes) == 6 and notes[-1].startswith(last), notes
