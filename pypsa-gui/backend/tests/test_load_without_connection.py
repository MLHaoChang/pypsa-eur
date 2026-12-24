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


def test_a_part_that_an_import_of_its_own_feeds_is_not_refused():
    n = _cert_network(units=6)
    n.add("Bus", ["grid 2", "hall"], carrier="AC")
    n.add("Load", "hall", bus="hall", p_set=5.0)
    _link(n, "import 2", "grid 2", "hall")
    n.links.at["import 2", "eh_role"] = "grid_import"
    assert A.unconnected_loads(n) == ([], [])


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
        R.ENGINE_KEY: 16,
    }
    assert R.outdated(record, _with_camp()) is True
    assert R.outdated(record, _cert_network()) is False
    assert R.outdated(record, None) is True
    assert R.outdated(record | {R.ENGINE_KEY: 17}, _with_camp()) is False


def test_without_a_certification_there_is_nothing_to_refuse():
    report = _run(_with_camp(), _pack(), stages=["apply_pack", "ens_solve", "assemble"])
    assert "no connection" not in str(report)


@pytest.mark.parametrize(
    "stages", [None, ["apply_pack", "ens_solve", "mc_certify", "assemble"]]
)
def test_the_study_refuses_at_its_start_before_any_solve(
    client, install_network, stages
):
    install_network(_with_camp())
    r = client.post(
        "/api/results/eh_study", json={"archetype": "off_grid", "stages": stages}
    )
    assert r.status_code == 422 and r.json()["detail"] == ONE
    ready = client.get("/api/results/eh_readiness", params={"archetype": "off_grid"})
    assert ready.json()["mc_boundary"]["error"] == ONE
