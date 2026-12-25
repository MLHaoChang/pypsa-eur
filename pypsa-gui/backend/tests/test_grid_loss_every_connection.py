# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
"Grid loss" takes out every connection at once (engine check E4-15): splitting a connection in two changes neither
the unserved energy nor the verdict, the links of one physical connection count as one, and the loss of a single
connection is a case of its own.
"""

import queue
import threading

import pytest

from models.energy_hub import DtcConfig
from services.adequacy import dtc as D
from services.solver_service import SolverConfig
from tests.test_energy_hub_dtc import _weak_network

LINKS = ["import_poc", "import_2"]


def _split(texts=None, export=False):
    """``_weak_network`` with its 100 MW import split into two of 50 MW; with ``export``, a link back to the grid."""
    n = _weak_network()
    n.links.at["import_poc", "p_nom"] = 50.0
    n.add("Link", "import_2", bus0="grid", bus1="crit", p_nom=50.0, carrier="AC")
    n.links.at["import_2", "eh_role"] = "grid_import"
    if export:
        n.add("Link", "export", bus0="crit", bus1="grid", p_nom=50.0, carrier="AC")
        n.links.at["export", "eh_role"] = "grid_export"
    if texts:
        n.links["physical_connection"] = n.links.index.map(lambda x: texts.get(x, ""))
    return n


def _cases(n, links=LINKS):
    return [(c.kind, c.name, c.links) for c in D.islanding_cases(n, links)]


def test_two_connections_are_lost_together_and_then_one_at_a_time():
    assert _cases(_split()) == [
        ("grid_loss", D.GRID_LOSS, ("import_poc", "import_2")),
        ("connection", "import_poc alone", ("import_poc",)),
        ("connection", "import_2 alone", ("import_2",)),
    ]


def test_one_connection_is_one_case_under_the_name_of_its_link():
    assert _cases(_weak_network(), ["import_poc"]) == [
        ("grid_loss", "import_poc", ("import_poc",))
    ]


def test_the_links_of_one_physical_connection_are_one_case():
    n = _split({"import_poc": "cable A", "import_2": " cable A "})
    assert _cases(n) == [("grid_loss", D.GRID_LOSS, ("import_poc", "import_2"))]
    n = _split(
        {"import_poc": "cable A", "import_2": "cable B", "export": "cable B"},
        export=True,
    )
    assert _cases(n) == [
        ("grid_loss", D.GRID_LOSS, ("import_poc", "import_2", "export")),
        ("connection", "import_poc alone", ("import_poc",)),
        ("connection", "import_2 alone", ("import_2", "export")),
    ]


def test_a_study_of_fewer_than_all_import_links_is_no_grid_loss():
    assert _cases(_split(), ["import_2"]) == [
        ("connection", "import_2 alone", ("import_2",))
    ]


def test_a_link_that_is_not_on_the_network_is_refused_by_name():
    with pytest.raises(D.DtcStressError, match="Link gone not found"):
        D.islanding_cases(_split(), ["import_poc", "gone"])


def _stress(n, links, **kw):
    from services.pypsa_service import PyPSAService

    PyPSAService.set_network(n)
    dtc = DtcConfig(
        **{"critical_bus_ids": ["crit"], "islanding_contingencies": links, **kw}
    )
    return D.run_dtc_stress(
        n,
        SolverConfig(voll=500.0),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        dtc=dtc,
    )


@pytest.mark.live_solve
@pytest.mark.parametrize("window", [{}, {"outage_start": 1, "outage_snapshots": 2}])
def test_splitting_the_connection_changes_no_unserved_energy(window):
    one = _stress(_weak_network(), ["import_poc"], **window)["contingencies"]
    two = _stress(_split(), LINKS, **window)["contingencies"]
    assert [r["kind"] for r in two] == ["grid_loss", "connection", "connection"]
    keys = ["critical_unserved_mwh", "noncritical_unserved_mwh"]
    keys += ["critical_unserved_window_mwh"] if window else []
    assert one[0]["critical_unserved_mwh"] + one[0]["noncritical_unserved_mwh"] > 1
    assert [two[0][k] for k in keys] == pytest.approx([one[0][k] for k in keys])
    assert two[0]["links"] == LINKS
    # 30 MW on site and the 50 MW link that is left, against 100 MW of load
    hours = window.get("outage_snapshots", 4)
    for r in two[1:]:
        assert r["critical_unserved_mwh"] + r[
            "noncritical_unserved_mwh"
        ] == pytest.approx(20.0 * hours)


@pytest.mark.live_solve
def test_the_row_of_a_single_connection_is_what_it_was():
    row = _stress(_weak_network(), ["import_poc"])["contingencies"][0]
    assert row["contingency"] == "import_poc"
    assert row["applied"]["link"] == "import_poc"


def test_undoing_a_grid_loss_restores_every_link():
    n = _split()
    n.links_t.p_max_pu["import_2"] = [1.0, 0.5, 1.0, 0.0]
    links, series = n.links.copy(), n.links_t.p_max_pu.copy()
    for window in (None, (1, 2)):
        undo, applied = D.apply_islanding_contingency(n, LINKS, window)
        cut = n.get_switchable_as_dense("Link", "p_max_pu")[LINKS]
        hours = cut if window is None else cut.iloc[1:3]
        assert (hours == 0.0).all().all() and applied["links"] == LINKS
        assert "link" not in applied and list(applied["restored_time_series"]) == LINKS
        undo()
        assert n.links[links.columns].equals(links)
        assert n.links_t.p_max_pu[series.columns].equals(series)


@pytest.mark.live_solve
@pytest.mark.parametrize("cables", [{}, {"physical_connection": "Tie 1"}])
@pytest.mark.parametrize("scale,verdict", [(1.0, "pass"), (0.95, "fail")])
def test_the_backup_proof_cuts_every_connection(cables, scale, verdict):
    """A 10 MW site on 4 hours of battery, its connection drawn as two of half the size: each alone would carry the
    load, so a proof that cuts one at a time passes with any battery."""
    import numpy as np
    from services.adequacy import dc_backup

    from tests.test_dc_backup import _bk, _flat_site, _run

    n, island = _flat_site()
    n.links.loc["imp", "p_nom"] = 15.0
    n.add("Link", "imp_2", bus0="grid", bus1="site", p_nom=15.0, efficiency=1.0)
    n.links["eh_role"] = "grid_import"
    for column, text in cables.items():
        n.links[column] = text
    backup = _bk(autonomy_h=4.0, ride_through_s=0.0, bess={"depth_of_discharge": 0.8})
    sizing = dc_backup.size_bess(
        np.full(24, 10.0), firm_genset_mw=0.0, backup=backup, redundancy="N", years=10
    )
    window = dc_backup.outage_window(np.full(24, 10.0), np.ones(24), 4.0)
    proof = dc_backup._proof(
        n, island, sizing, backup, window, energy_scale=scale, **_run()
    )
    assert [r["kind"] for r in proof["table"]["contingencies"]] == ["grid_loss"]
    assert proof["verdict"] == verdict
    if verdict == "fail":
        assert proof["window_unserved_mwh"] == pytest.approx(0.05 * 40.0, rel=1e-3)


def _second_way(n, way):
    """A second way from ``grid`` into the site that nobody marked as an import."""
    if way == "marked":
        n.add("Link", "way_2", bus0="grid", bus1="site_2", p_nom=30.0, efficiency=1.0)
        n.links["eh_role"] = "grid_import"
    elif way == "link":
        n.add("Link", "way_2", bus0="grid", bus1="site_2", p_nom=30.0, efficiency=1.0)
        n.links.at["way_2", "eh_role"] = ""
    elif way == "transformer":
        n.add("Transformer", "way_2", bus0="site_2", bus1="grid", s_nom=30.0, x=0.1)
    else:
        n.add("Line", "way_2", bus0="site_2", bus1="grid", s_nom=30.0, x=0.1)


@pytest.mark.parametrize(
    "way,verdict",
    [
        ("marked", "fail"),
        ("link", "not_shown"),
        ("line", "not_shown"),
        ("transformer", "not_shown"),
    ],
)
def test_a_second_way_in_that_nobody_marked_is_no_grid_loss(way, verdict):
    """Half the battery a 4 h outage needs: the proof must never pass on a way in that was left in service."""
    import numpy as np
    from services.adequacy import dc_backup

    from tests.test_dc_backup import _bk, _flat_site, _run

    n, island = _flat_site()
    n.add("Bus", "site_2", carrier="AC")
    n.add("Line", "tie", bus0="site", bus1="site_2", s_nom=100.0, x=0.1)
    _second_way(n, way)
    backup = _bk(autonomy_h=4.0, ride_through_s=0.0, bess={"depth_of_discharge": 0.8})
    sizing = dc_backup.size_bess(
        np.full(24, 10.0), firm_genset_mw=0.0, backup=backup, redundancy="N", years=10
    )
    window = dc_backup.outage_window(np.full(24, 10.0), np.ones(24), 4.0)
    proof = dc_backup._proof(
        n, island, sizing, backup, window, energy_scale=0.5, **_run()
    )
    assert proof["verdict"] == verdict, proof["reason"]
    if verdict == "fail":
        assert proof["window_unserved_mwh"] == pytest.approx(20.0, rel=1e-3)
    else:
        assert (
            "“way_2”, then Line “tie”" in proof["reason"]
            and proof["window_unserved_mwh"] is None
        )
        assert _cases(n, ["imp"]) == [("connection", "imp alone", ("imp",))]


@pytest.mark.parametrize(
    "spoil",
    [
        lambda n: n.links.__setitem__("p_max_pu", [1.0, 0.0]),
        lambda n: n.links.__setitem__("p_nom", [100.0, 0.0]),
        lambda n: n.links.__setitem__("active", [True, False]),
        lambda n: n.links.__setitem__("efficiency", [1.0, 0.0]),
        lambda n: n.links.__setitem__("bus1", ["crit", "town"]),
        lambda n: n.links.loc.__setitem__(
            ("way_2", ["bus0", "bus1"]), ["crit", "grid"]
        ),
    ],
    ids=["shut", "no size", "inactive", "delivers nothing", "elsewhere", "export only"],
)
def test_a_link_that_cannot_feed_the_site_leaves_a_grid_loss(spoil):
    n = _weak_network()
    n.remove("Link", "crit_flex")
    n.add("Bus", "town", carrier="AC")
    n.add(
        "Link", "way_2", bus0="grid", bus1="crit", p_nom=50.0, carrier="AC", eh_role=""
    )
    n.links.at["way_2", "bus1"] = "flex"
    n.add("Line", "inside", bus0="flex", bus1="crit", s_nom=10.0, x=0.1)
    assert [k for k, *_ in _cases(n, ["import_poc"])] == ["connection"]
    spoil(n)
    assert [k for k, *_ in _cases(n, ["import_poc"])] == ["grid_loss"]


def test_a_reversible_link_and_a_critical_bus_of_its_own_are_ways_in():
    n = _weak_network()
    n.add(
        "Link",
        "back",
        bus0="flex",
        bus1="grid",
        p_nom=50.0,
        p_min_pu=-1.0,
        carrier="AC",
        eh_role="",
    )
    n.add(
        "Link", "loop", bus0="flex", bus1="crit", p_nom=50.0, carrier="AC", eh_role=""
    )
    assert D.grid_still_feeds(n, ["import_poc"]) == "Link “back”, then Link “loop”"
    n.remove("Link", ["back", "loop"])
    assert D.grid_still_feeds(n, ["import_poc"]) is None
    n.add("Bus", "ward", carrier="AC")
    n.add(
        "Link",
        "ward_feed",
        bus0="grid",
        bus1="ward",
        p_nom=5.0,
        carrier="AC",
        eh_role="",
    )
    assert D.grid_still_feeds(n, ["import_poc"]) is None
    assert D.grid_still_feeds(n, ["import_poc"], ["ward"]) == "Link “ward_feed”"
    n.buses["eh_critical"] = n.buses.index.isin(["crit", "ward"])
    assert D.grid_still_feeds(n, ["import_poc"]) == "Link “ward_feed”"


def test_a_link_that_goes_out_with_the_grid_is_no_priority_caveat():
    """The export link is lossy, but it is lost in every row, so no load is served over it."""
    n = _split(export=True)
    n.links.at["export", "efficiency"] = 0.5
    dtc = DtcConfig(
        critical_load_ids=["critical"],
        islanding_contingencies=LINKS,
        attribution="per_load",
    )
    out = D.run_dtc_stress(
        n,
        SolverConfig(voll=500.0),
        lock=threading.RLock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        dtc=dtc,
    )
    assert out["priority_caveat_links"] == [] and out["priority_exact"] is True


def test_a_parallel_link_nobody_marked_goes_out_with_the_import():
    n = _weak_network()
    n.add(
        "Link", "twin", bus0="grid", bus1="crit", p_nom=50.0, carrier="AC", eh_role=""
    )
    assert D.grid_still_feeds(n, ["import_poc"]) is None
    assert _cases(n, ["import_poc"]) == [
        ("grid_loss", D.GRID_LOSS, ("import_poc", "twin"))
    ]


def _hub_with_a_second_way(periods=None):
    n = _weak_network()
    if periods:
        n.set_investment_periods(periods)
    n.add(
        "Link", "way_2", bus0="grid", bus1="flex", p_nom=50.0, carrier="AC", eh_role=""
    )
    n.add("Line", "inside", bus0="flex", bus1="crit", s_nom=10.0, x=0.1)
    return n


def test_a_way_counts_only_in_the_hours_and_the_years_of_the_outage():
    n = _hub_with_a_second_way()
    n.links_t.p_max_pu["way_2"] = [1.0, 0.0, 0.0, 1.0]
    said = "Link “way_2”, then Line “inside”"

    def feeds(window=None):
        return D.grid_still_feeds(n, ["import_poc"], (), window)

    assert (feeds(), feeds((0, 2)), feeds((1, 2)), feeds((2, 2))) == (
        said,
        said,
        None,
        said,
    )

    def kinds(window):
        return [c.kind for c in D.islanding_cases(n, ["import_poc"], (), window)]

    assert (kinds((1, 2)), kinds((2, 2))) == (["grid_loss"], ["connection"])
    n.links_t.p_max_pu = n.links_t.p_max_pu.drop(columns="way_2")
    n.lines["s_max_pu"] = 0.0
    assert feeds() is None

    n = _hub_with_a_second_way([2030, 2040])
    assert (feeds(), feeds((0, 4)), feeds((4, 4))) == (said, said, said)
    n.links.loc["way_2", ["build_year", "lifetime"]] = [2035, 20]
    assert (feeds(), feeds((0, 4)), feeds((4, 4))) == (said, None, said)
    n.links.loc["way_2", ["build_year", "lifetime"]] = [2025, 10]
    assert (feeds((0, 4)), feeds((4, 4))) == (said, None)


def test_a_way_the_solved_plan_did_not_build_is_none(monkeypatch):
    n = _hub_with_a_second_way()
    n.links.loc["way_2", ["p_nom", "p_nom_extendable", "p_nom_max"]] = [0.0, True, 40.0]
    assert D.grid_still_feeds(n, ["import_poc"]) == "Link “way_2”, then Line “inside”"
    monkeypatch.setattr(type(n), "is_solved", True)
    n.lines["s_nom_opt"] = 10.0
    n.links["p_nom_opt"] = 0.0
    assert D.grid_still_feeds(n, ["import_poc"]) is None
    # off-grid sizing may still build it
    assert (
        D.grid_still_feeds(n, ["import_poc"], sizing=True)
        == "Link “way_2”, then Line “inside”"
    )
    assert [c.kind for c in D.islanding_cases(n, ["import_poc"], sizing=True)] == [
        "connection"
    ]
    n.links.at["way_2", "p_nom_opt"] = 5.0
    assert D.grid_still_feeds(n, ["import_poc"]) == "Link “way_2”, then Line “inside”"


def test_a_way_leaves_a_link_by_any_port_that_delivers():
    n = _weak_network()
    n.add("Bus", "heat")
    n.add(
        "Link",
        "chp",
        bus0="grid",
        bus1="heat",
        bus2="crit",
        p_nom=5.0,
        efficiency2=0.4,
        eh_role="",
    )
    assert D.grid_still_feeds(n, ["import_poc"]) == "Link “chp”"
    n.links.at["chp", "efficiency2"] = -0.4
    assert D.grid_still_feeds(n, ["import_poc"]) is None


def test_the_grid_side_is_the_import_link_s_first_bus_or_its_marked_end():
    """The role names ``bus0`` whatever end is marked; without a role, the marked end is the grid's."""
    n = _hub_with_a_second_way()
    n.buses["eh_poc"] = n.buses.index == "crit"
    assert D.grid_still_feeds(n, ["import_poc"]) == "Link “way_2”, then Line “inside”"
    n.remove("Link", ["import_poc", "crit_flex"])
    n.add(
        "Link", "tie", bus0="crit", bus1="grid", p_nom=50.0, p_min_pu=-1.0, carrier="AC"
    )
    n.buses["eh_poc"] = n.buses.index == "grid"
    n.links = n.links.drop(columns="eh_role")
    assert D.grid_still_feeds(n, ["tie", "way_2"]) is None
    n.add("Line", "over", bus0="grid", bus1="crit", s_nom=10.0, x=0.1)
    assert D.grid_still_feeds(n, ["tie", "way_2"]) == "Line “over”"


def test_an_import_link_known_by_its_carrier_alone_has_its_first_bus_on_the_grid_side():
    n = _weak_network()
    n.remove("Link", "crit_flex")
    n.links["eh_role"], n.buses["eh_poc"] = "", False
    assert _cases(n, ["import_poc"]) == [("grid_loss", "import_poc", ("import_poc",))]
    n.add("Line", "over", bus0="grid", bus1="crit", s_nom=10.0, x=0.1)
    assert D.grid_still_feeds(n, ["import_poc"]) == "Line “over”"


def test_a_line_with_the_name_of_an_import_link_is_still_a_way():
    n = _weak_network()
    n.add("Line", "import_poc", bus0="grid", bus1="crit", s_nom=10.0, x=0.1)
    assert D.grid_still_feeds(n, ["import_poc"]) == "Line “import_poc”"


def test_a_site_without_an_import_link_has_no_grid_to_lose():
    n = _weak_network()
    n.links["eh_role"], n.buses["eh_poc"], n.links["carrier"] = "", False, "transformer"
    assert _cases(n, ["crit_flex"]) == [
        ("connection", "crit_flex alone", ("crit_flex",))
    ]


def test_the_stress_names_the_way_the_grid_still_feeds():
    n = _weak_network()
    dtc = DtcConfig(critical_bus_ids=["crit"], islanding_contingencies=["import_poc"])
    run = lambda: D.run_dtc_stress(  # noqa: E731
        n,
        SolverConfig(voll=500.0),
        lock=threading.RLock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        dtc=dtc,
    )
    before = run()
    assert (
        "grid_still_feeds" not in before and D.UNSEEN_SUPPLY in before["honesty_notes"]
    )
    n.add("Line", "town_line", bus0="grid", bus1="crit", s_nom=100.0, x=0.1)
    out = run()
    assert out["grid_still_feeds"] == "Line “town_line”"
    assert [(r["contingency"], r["kind"]) for r in out["contingencies"]] == [
        ("import_poc alone", "connection")
    ]


def test_a_grid_loss_takes_the_export_link_that_states_no_connection():
    """An export link beside the import could feed the site backwards during the outage: tagged, or between the same
    two buses. The other links of the site stay."""
    n = _weak_network()
    a, b = (str(n.links.at["import_poc", x]) for x in ("bus0", "bus1"))
    n.add("Bus", "market")
    n.add("Link", "beside", bus0=b, bus1=a, p_nom=10.0)
    n.add("Link", "tagged", bus0=b, bus1="market", p_nom=10.0)
    n.add("Link", "inside", bus0=b, bus1="market", p_nom=10.0)
    n.links["eh_role"] = (
        n.links["eh_role"].astype(object) if "eh_role" in n.links else ""
    )
    n.links.at["import_poc", "eh_role"] = "grid_import"
    n.links.at["tagged", "eh_role"] = "grid_export"
    (case,) = D.islanding_cases(n, ["import_poc"])
    assert case.kind == "grid_loss" and case.name == D.GRID_LOSS
    assert set(case.links) == {"import_poc", "beside", "tagged"}


def test_a_failed_cut_puts_back_what_was_cut_already():
    n = _split()
    links = n.links.copy()
    with pytest.raises(D.DtcStressError):
        D.apply_islanding_contingency(n, ["import_poc", "gone"], (1, 2))
    assert n.links[links.columns].equals(links)
    assert n.links_t.p_max_pu.empty


@pytest.mark.live_solve
def test_no_loss_of_one_connection_is_worse_than_the_grid_loss():
    whole, *single = _stress(_split(), LINKS)["contingencies"]
    for row in single:
        for key in ("critical_unserved_mwh", "noncritical_unserved_mwh"):
            assert row[key] <= whole[key] + 1e-6


def test_sizing_off_grid_solves_the_grid_loss_alone():
    n = _split()
    cases = D.islanding_cases(n, LINKS)
    assert [c.name for c in D.planning_cases(cases)] == [D.GRID_LOSS]
    some = D.islanding_cases(n, LINKS[:1])
    assert [c.kind for c in some] == ["connection"] and D.planning_cases(some) == some


def _data_centre(connections):
    """The shipped data centre with 30 MW of gensets and nothing left to build, its import link split in
    ``connections`` equal ones."""
    from models.flex_archetypes import DataCentreLoadSpec
    from project_templates import eh_templates as T

    preset = {
        **T.dc_load_preset("eh_datacenter"),
        "ai_workload": {},
        "backup": {"mode": "genset"},
    }
    n = T.BUILDERS["eh_datacenter"](load_spec=DataCentreLoadSpec.model_validate(preset))
    gensets = [g for g in n.generators.index if "genset" in g]
    n.generators.loc[gensets, "p_nom"] = 30.0 / len(gensets)
    n.remove("StorageUnit", n.storage_units.index[n.storage_units["p_nom"] == 0.0])
    row = n.links.loc["grid_import"].copy()
    n.links.at["grid_import", "p_nom"] = row["p_nom"] / connections
    for i in range(1, connections):
        n.add(
            "Link",
            f"grid_import_{i}",
            **{
                **row[["bus0", "bus1", "carrier", "efficiency", "eh_role"]].to_dict(),
                "p_nom": row["p_nom"] / connections,
            },
        )
    for frame in (n.generators, n.storage_units, n.links):
        frame["p_nom_extendable"] = False
        frame["p_nom_opt"] = frame["p_nom"]
    return n, T.island_config("eh_datacenter")


@pytest.mark.live_solve
def test_the_data_centre_s_proof_and_stress_do_not_see_a_split_connection():
    """The two tables of finding E4-15: before, the split site passed the proof with 0 MWh and lost nothing all year."""
    from services.adequacy import dc_backup as B
    from services.adequacy.site_peak import import_links, named_load

    from tests.test_dc_backup import _bk, _run

    proofs, years = [], []
    for connections in (1, 2):
        n, island = _data_centre(connections)
        critical = named_load(n, B.critical_loads(island))
        backup = _bk(mode="genset", autonomy_h=4.0)
        sizing = B.size_bess(
            critical, firm_genset_mw=30.0, backup=backup, redundancy="N", years=20
        )
        window = B.network_window(n, critical, 4.0)
        proof = B._proof(n, island, sizing, backup, window, **_run())
        proofs.append((proof["verdict"], proof["window_unserved_mwh"]))
        (row, *single) = _stress(
            n, import_links(n), critical_bus_ids=["it_bus", "dc_mv"]
        )["contingencies"]
        years.append(row["critical_unserved_mwh"])
        assert len(single) == (0 if connections == 1 else 2)
    # by hand: 183.3 MWh of critical load, less what four of the five 6 MW gensets (one is the spare that is out) and
    # the PV give in 4 h, 96 + 9.6 MWh, of which the transformers lose 0.6
    assert proofs[0] == ("fail", pytest.approx(78.3, abs=0.1))
    assert proofs[1] == ("fail", pytest.approx(proofs[0][1]))
    assert years[1] == pytest.approx(years[0]) and years[0] > 1000


def _record(*tables, **kw):
    payload = dict(tables[0])
    if len(tables) == 2:
        payload = {
            "mode": "stress+planning",
            "stress": tables[0],
            "planning": tables[1],
        }
    return {
        "study": "eh_study",
        "report": {"sections": {"dtc": {"status": "ok", "payload": payload}}},
        **kw,
    }


def _table(*links):
    return {
        "contingencies": [
            {"contingency": x, "critical_unserved_mwh": 0.0} for x in links
        ]
    }


def test_a_study_from_before_that_left_a_connection_in_service_is_out_of_date():
    """Also one without Monte Carlo figures, and one made after the correction before this one."""
    from services.adequacy import engine_revision as R

    one, two, export = _weak_network(), _split(), _split(export=True)
    export.remove("Link", "import_2")
    for made_with in ({}, {R.ENGINE_KEY: 6}):
        assert R.outdated(_record(_table(*LINKS), **made_with), two)
        assert R.outdated(
            _record(_table("import_poc"), _table(*LINKS), **made_with), two
        )
        assert R.outdated(
            _record(_table("import_poc"), **made_with), two
        )  # the other link was left out
        assert R.outdated(
            _record(_table("import_poc"), **made_with), _split(export=True)
        )
        assert R.outdated(_record(_table("import_poc"), **made_with), export)
        assert R.outdated(_record(_table("import_poc"), **made_with), None)
        assert not R.outdated(
            _record(_table("import_poc"), _table("import_poc"), **made_with), one
        )
        assert R.outdated(_record(_table("a_link_that_is_gone"), **made_with), one)
        assert not R.outdated({**_record(_table()), **made_with}, two)
    assert not R.outdated(
        _record(_table(*LINKS), **{R.ENGINE_KEY: R.ENGINE_REVISION}), two
    )
    figures = _record(
        _table("import_poc")
    )  # a study of revision 6 has the corrected Monte Carlo figures
    figures["report"]["mc_lole_h"] = 1.0
    assert not R.outdated({**figures, R.ENGINE_KEY: 6}, one)
    assert R.outdated({**figures, R.ENGINE_KEY: 1}, None)
    skipped = {
        "study": "eh_study",
        "report": {"sections": {"dtc": {"status": "skipped", "payload": None}}},
    }
    assert not R.outdated(skipped, two)


def test_readiness_counts_the_solves_the_study_makes():
    from models.energy_hub import default_weak_flexible_pack
    from services.adequacy.eh_readiness import eh_readiness

    stages = ["apply_pack", "ens_solve", "dtc_stress", "dtc_planning"]
    n = _split()
    n.buses["eh_critical"] = n.buses.index == "crit"
    ready = eh_readiness(
        n, default_weak_flexible_pack(), budget_solves=30, stages=stages, voll=500.0
    )
    assert ready["dtc"]["stress_cases"] == [
        D.GRID_LOSS,
        *(f"{x} alone" for x in LINKS),
    ] and ready["dtc"]["planning_cases"] == [D.GRID_LOSS]
    said = {r["stage"]: r["solves"] for r in ready["stages"]}
    assert (said["dtc_stress"], said["dtc_planning"]) == (3, 1)
    n.remove("Link", list(n.links.index))
    ready = eh_readiness(
        n, default_weak_flexible_pack(), budget_solves=30, stages=stages, voll=500.0
    )
    assert ready["dtc"]["stress_cases"] == [] and ready["dtc"]["reason"]


def test_a_connection_reads_as_the_campus_file_reads_it():
    import pandas as pd

    from gridspine.producers.campus import _connection_of

    stated = ["Cable 1", " Cable 1 ", "", "  ", None, float("nan"), 7]
    names = [f"L{i}" for i in range(len(stated))]
    links = pd.DataFrame(
        {"physical_connection": pd.Series(stated, index=names, dtype=object)}
    )
    assert [D._connection_text(links, x) for x in links.index] == [
        "Cable 1",
        "Cable 1",
        "",
        "",
        "",
        "",
        "",
    ]
    for table in (links, links.drop(columns="physical_connection")):
        assert [D._connection_text(table, x) for x in table.index] == [
            _connection_of(table, x) for x in table.index
        ]
