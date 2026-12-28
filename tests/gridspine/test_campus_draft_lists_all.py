# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The campus draft honours ``active``, lists every element it does not read,
counts every branch at the connection point, and says when its hourly balance
does not close (GridSpine coherence review 2026-12-22, issue 12, slice 1).

The networks are "solved" by hand: every flow below is written so each bus
balances, so a gap in the draft's balance is a gap in the draft.
"""

import numpy as np
import pandas as pd
import pypsa
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.producers.campus import campus_hourly, draft_campus, pcc_tie_open
from gridspine.schema.contracts import ContractError
from tests.gridspine import test_campus_du_layout as DU
from tests.gridspine.test_campus_hourly import _unit, solved_hub

HOURS = 3


@pytest.fixture(autouse=True)
def _link_defaults_restored():
    """
    PyPSA adds a third port's attributes to the Link defaults that every
    network in the process shares; take them out again after each test.
    """
    defaults = pypsa.Network().components["Link"]["defaults"]
    before = defaults.index
    yield
    defaults.drop(index=defaults.index.difference(before), inplace=True)


def site(periods=()):
    """
    A 110 kV connection point and a 20 kV bus joined by a lossless Link, a
    40 MW load, a genset at 0, 10 and 20 MW, and the grid for the rest.
    """
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    if periods:
        n.set_investment_periods(list(periods))
    n.add("Bus", "poc", v_nom=110.0)
    n.add("Bus", "mv", v_nom=20.0)
    n.buses["eh_poc"] = [True, False]
    n.add("Generator", "grid", bus="poc", carrier="grid", p_nom=200.0)
    n.add("Link", "tr", bus0="poc", bus1="mv", p_nom=80.0)
    n.add("Load", "it", bus="mv", p_set=40.0)
    n.add("Generator", "genset", bus="mv", carrier="gas", p_nom=20.0)
    gen = np.tile([0.0, 10.0, 20.0], len(n.snapshots) // HOURS)
    imp = 40.0 - gen
    _set(n, "generators_t", "p", genset=gen, grid=imp)
    _set(n, "loads_t", "p", it=np.full(len(gen), 40.0))
    _set(n, "links_t", "p0", tr=imp)
    _set(n, "links_t", "p1", tr=-imp)
    return n


def _set(n, table, attr, **series):
    frame = getattr(getattr(n, table), attr)
    for name, values in series.items():
        frame[name] = pd.Series(np.broadcast_to(values, len(n.snapshots)), n.snapshots)
    setattr(getattr(n, table), attr, frame)


def _unsolved(n):
    for table in ("generators_t", "loads_t", "links_t"):
        for attr in ("p", "p0", "p1"):
            if attr in getattr(n, table):
                setattr(getattr(n, table), attr, pd.DataFrame(index=n.snapshots))
    return n


def names(draft):
    return {u["pypsa_name"] for u in draft.spec["campus"]["units"].values()}


def lines_about(draft, name):
    return [s for s in draft.skipped if name in s]


def balance(draft):
    return [s for s in draft.skipped if s.startswith("hourly balance")]


def imports(n, draft):
    return campus_hourly(n, draft.spec)[1]["import_mw"].to_numpy()


def test_a_site_that_balances_has_no_balance_line():
    draft = draft_campus(site())
    assert draft.skipped == ["f_hz 50 assumed (no frequency on the network)"]


# ── switched-off elements ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "component, name, extra",
    [
        ("Generator", "spare", {"bus": "mv", "carrier": "gas", "p_nom": 30.0}),
        ("StorageUnit", "bess", {"bus": "mv", "p_nom": 30.0, "max_hours": 2.0}),
        ("Load", "hall", {"bus": "mv", "p_set": 30.0}),
        ("Link", "tr2", {"bus0": "poc", "bus1": "mv", "p_nom": 30.0}),
        (
            "Line",
            "tie",
            {"bus0": "mv", "bus1": "mv2", "s_nom": 30.0, "x": 0.1, "r": 0.1},
        ),
    ],
)
def test_a_switched_off_element_is_listed_and_not_drafted(component, name, extra):
    n = site()
    if component == "Line":
        n.add("Bus", "mv2", v_nom=20.0)
        n.add("Link", "feed", bus0="mv", bus1="mv2", p_nom=5.0)
    n.add(component, name, active=False, **extra)
    draft = draft_campus(n)
    (line,) = lines_about(draft, name)
    assert "switched off" in line
    c = draft.spec["campus"]
    drafted = [*c["units"].values(), *c["transformers"].values()]
    drafted += c.get("cables", {}).values()
    assert name not in {e["pypsa_name"] for e in drafted}
    assert balance(draft) == []


def test_a_switched_off_carrier_the_draft_cannot_type_is_listed_not_refused():
    n = site()
    n.add("Generator", "odd", bus="mv", carrier="fusion", p_nom=5.0, active=False)
    assert "switched off" in lines_about(draft_campus(n), "odd")[0]


def test_a_bus_only_switched_off_branches_connect_goes_with_its_elements():
    n = site()
    n.add("Bus", "annex", v_nom=20.0)
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "feed", bus0="mv", bus1="annex", p_nom=9.0, active=False)
    n.add("Load", "annex_load", bus="annex", p_set=5.0)
    n.add("Generator", "annex_pv", bus="annex", carrier="solar", p_nom=5.0)
    n.add("StorageUnit", "annex_bess", bus="annex", p_nom=5.0)
    n.add("Link", "annex_fc", bus0="h2", bus1="annex", carrier="H2", p_nom=5.0)
    n.add("Link", "annex_ely", bus0="annex", bus1="h2", p_nom=5.0)
    draft = draft_campus(n)
    buses = {b["pypsa_name"] for b in draft.spec["campus"]["buses"].values()}
    assert buses == {"mv"}
    assert names(draft) == {"it", "genset"}
    assert any(s.startswith("bus annex:") for s in draft.skipped)
    for name in ("annex_load", "annex_pv", "annex_bess", "annex_fc", "annex_ely"):
        (line,) = lines_about(draft, name)
        assert "annex" in line.split(":", 1)[1] and "non-electrical" not in line
    build_campus(draft.spec)


def test_a_section_behind_a_switched_off_feeder_goes_as_a_whole():
    """Its buses are joined to each other in service, by a Link and a Line."""
    n = site()
    for bus in ("sec_a", "sec_b", "sec_c"):
        n.add("Bus", bus, v_nom=20.0)
    n.add("Link", "feeder", bus0="mv", bus1="sec_a", p_nom=9.0, active=False)
    n.add("Link", "inner", bus0="sec_a", bus1="sec_b", p_nom=9.0)
    n.add("Line", "wire", bus0="sec_b", bus1="sec_c", s_nom=9.0, x=0.1, r=0.1)
    n.add("Generator", "sec_gen", bus="sec_a", carrier="gas", p_nom=5.0)
    n.add("Load", "sec_load", bus="sec_c", p_set=5.0)
    draft = draft_campus(n)
    assert names(draft) == {"it", "genset"}
    for bus in ("sec_a", "sec_b", "sec_c"):
        assert [s for s in draft.skipped if s.startswith(f"bus {bus}: left out")]
    for name in ("inner", "wire", "sec_gen", "sec_load"):
        (line,) = lines_about(draft, name)
        assert "left out" in line
    assert balance(draft) == []
    build_campus(draft.spec)


def test_a_layout_whose_section_is_switched_off_is_refused_by_name():
    n = DU.du_hub()
    crit = _critical(n)
    mv = n.links.at[_feeder(n), "bus0"]
    for tbl in (n.links, n.lines):
        at_mv = ((tbl["bus0"] == mv) | (tbl["bus1"] == mv)) & (tbl["bus1"] != crit)
        ac = tbl["bus0"].map(n.buses["carrier"]) == tbl["bus1"].map(n.buses["carrier"])
        tbl.loc[at_mv & ac, "active"] = False
    n.add("Bus", "other", v_nom=20.0)
    poc = n.buses.index[n.buses["eh_poc"].fillna(False).astype(bool)][0]
    n.add("Link", "to_other", bus0=poc, bus1="other", p_nom=5.0)
    with pytest.raises(ContractError, match=f"switched-off.*critical bus.*{crit}"):
        draft_campus(n, layout=DU.layout())


def test_a_bus_nothing_connects_is_still_refused():
    n = site()
    n.add("Bus", "alone", v_nom=20.0)
    n.add("Load", "lost", bus="alone", p_set=5.0)
    with pytest.raises(ContractError):
        build_campus(draft_campus(n).spec)


def test_a_connection_point_only_switched_off_branches_join_is_refused_by_name():
    n = site()
    n.links.loc["tr", "active"] = False
    with pytest.raises(ContractError, match="poc.*switched"):
        draft_campus(n)


@pytest.mark.parametrize("periods", [(), (2030, 2040)])
def test_a_unit_switched_off_after_the_draft_is_not_in_service(periods):
    n = site(periods)
    draft = draft_campus(n)
    n.generators.loc["genset", "active"] = False
    genset = _unit(campus_hourly(n, draft.spec)[0], draft.spec, "genset")
    assert len(genset) == HOURS * max(1, len(periods))
    assert set(genset["status"]) == {0} and set(genset["p_mw"]) == {0.0}


@pytest.mark.parametrize("periods", [(), (2030, 2040)])
def test_a_load_switched_off_after_the_draft_draws_nothing(periods):
    """Its power is read from ``p_set`` where the solve left no column."""
    n = site(periods)
    draft = draft_campus(n)
    n.loads.loc["it", "active"] = False
    n.loads_t.p = n.loads_t.p.drop(columns="it")
    it = _unit(campus_hourly(n, draft.spec)[0], draft.spec, "it")
    assert set(it["status"]) == {0} and set(it["p_mw"]) == {0.0}


def test_a_deployment_unit_layout_leaves_out_a_switched_off_storage_and_feeder():
    n = DU.du_hub()
    n.storage_units.loc["ups_battery", "active"] = False
    draft = draft_campus(n, layout=DU.layout())
    assert "ups_battery" not in names(draft)
    assert "switched off" in lines_about(draft, "ups_battery")[0]
    n = DU.du_hub()
    spare = dict(bus0=n.links.at[_feeder(n), "bus0"], bus1=_critical(n), p_nom=50.0)
    n.add("Link", "spare_feeder", active=False, **spare)
    draft = draft_campus(n, layout=DU.layout())
    assert "switched off" in lines_about(draft, "spare_feeder")[0]


def _critical(n):
    (bus,) = n.buses.index[n.buses["eh_critical"].fillna(False).astype(bool)]
    return bus


def _feeder(n):
    (link,) = n.links.index[n.links["bus1"] == _critical(n)]
    return link


# ── what the draft does not read ───────────────────────────────────────────


def test_components_the_draft_does_not_read_are_listed_by_name():
    n = site()
    n.add("Bus", "h2", carrier="H2")
    n.add("Transformer", "T1", bus0="poc", bus1="mv", s_nom=40.0, x=0.1)
    n.add("ShuntImpedance", "reactor", bus="mv", b=-0.01)
    n.add("Store", "cell", bus="mv", e_nom=10.0)
    n.add("Store", "cavern", bus="h2", e_nom=100.0)
    draft = draft_campus(n)
    for name in ("T1", "reactor", "cell", "cavern"):
        assert len(lines_about(draft, name)) == 1, name
    (cavern,) = lines_about(draft, "cavern")
    assert "H2" in cavern and "no electrical unit" in cavern


def test_a_link_port_on_an_ac_bus_is_listed_with_its_peak():
    """A CHP from gas to heat whose power leaves at bus2: 6 MW at its peak."""
    n = site()
    n.add("Bus", "gas", carrier="gas")
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "chp", bus0="gas", bus1="heat", bus2="mv", p_nom=20.0)
    n.links.loc["chp", "efficiency2"] = 0.3
    _set(n, "links_t", "p0", chp=[0.0, 10.0, 20.0])
    _set(n, "links_t", "p1", chp=[0.0, -5.0, -10.0])
    _set(n, "links_t", "p2", chp=[0.0, -3.0, -6.0])
    _set(n, "generators_t", "p", grid=[40.0, 27.0, 14.0])
    _set(n, "links_t", "p0", tr=[40.0, 27.0, 14.0])
    _set(n, "links_t", "p1", tr=[-40.0, -27.0, -14.0])
    draft = draft_campus(n)
    (line,) = lines_about(draft, "chp")
    assert "bus2" in line and "mv" in line and "6.0 MW" in line
    assert "non-electrical" not in line
    # the 6 MW is missing from the units, in the hour it peaks
    (gap,) = balance(draft)
    assert "2030" in gap and "hour 2" in gap and "-6.0" in gap


def test_a_port_on_a_heat_bus_is_not_listed():
    n = site()
    n.add("Bus", "h2", carrier="H2")
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "ely", bus0="mv", bus1="h2", bus2="heat", p_nom=5.0)
    assert lines_about(draft_campus(n), "ely") == []


def test_an_unsolved_links_port_is_listed_at_its_rating_times_efficiency():
    n = site()
    n.add("Bus", "gas", carrier="gas")
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "chp", bus0="gas", bus1="heat", bus2="mv", p_nom=20.0)
    n.links.loc["chp", "efficiency2"] = 0.3
    (line,) = lines_about(draft_campus(_unsolved(n)), "chp")
    assert "at most 6.0 MW" in line


# ── the import at the connection point ─────────────────────────────────────


def test_the_import_counts_every_branch_and_unit_at_the_connection_point():
    """
    The oracle is the grid generator's own dispatch. Besides the Link: a
    Line, a Transformer and a Link's third port, and a load, a PV unit, a
    battery and a Store on the connection-point bus itself.
    """
    n = site()
    n.add("Bus", "far", v_nom=110.0)
    n.add("Bus", "gas", carrier="gas")
    n.add("Line", "ohl", bus0="far", bus1="poc", s_nom=50.0, x=0.1, r=0.1)
    n.add("Transformer", "T1", bus0="poc", bus1="mv", s_nom=40.0, x=0.1)
    n.add("Link", "chp", bus0="gas", bus1="mv", bus2="poc", p_nom=10.0, carrier="gas")
    n.add("Load", "at_poc", bus="poc", p_set=7.0)
    n.add("Generator", "poc_pv", bus="poc", carrier="solar", p_nom=5.0)
    n.add("StorageUnit", "poc_bess", bus="poc", p_nom=5.0)
    n.add("Store", "poc_store", bus="poc", e_nom=5.0)
    _set(n, "lines_t", "p0", ohl=[-20.0, -10.0, 5.0])
    _set(n, "lines_t", "p1", ohl=[20.0, 10.0, -5.0])
    _set(n, "transformers_t", "p0", T1=[11.0, 12.0, 13.0])
    _set(n, "transformers_t", "p1", T1=[-11.0, -12.0, -13.0])
    _set(n, "links_t", "p2", chp=[-1.0, -2.0, -3.0])
    _set(n, "loads_t", "p", at_poc=7.0)
    _set(n, "generators_t", "p", poc_pv=[0.0, 4.0, 2.0])
    _set(n, "storage_units_t", "p", poc_bess=[-3.0, 0.0, 3.0])
    _set(n, "stores_t", "p", poc_store=[1.0, -1.0, 0.0])
    links = np.array([40.0, 30.0, 20.0])
    grid = links + [20, 10, -5] + [11, 12, 13] + [-1, -2, -3] + 7
    grid = grid - [0, 4, 2] - [-3, 0, 3] - [1, -1, 0]
    _set(n, "generators_t", "p", grid=grid)
    assert imports(n, draft_campus(n)) == pytest.approx(grid)


def test_a_switched_off_branch_at_the_connection_point_carries_no_import():
    n = site()
    n.add("Link", "tr2", bus0="poc", bus1="mv", p_nom=30.0, active=False)
    _set(n, "links_t", "p0", tr2=9.0)  # left over from an earlier solve
    assert imports(n, draft_campus(n)) == pytest.approx([40.0, 30.0, 20.0])


def test_a_switched_off_unit_at_the_connection_point_does_not_change_the_import():
    n = site()
    n.add("Generator", "poc_pv", bus="poc", carrier="solar", p_nom=5.0, active=False)
    n.add("Load", "at_poc", bus="poc", p_set=7.0, active=False)
    _set(n, "generators_t", "p", poc_pv=3.0)  # left over from an earlier solve
    assert imports(n, draft_campus(n)) == pytest.approx([40.0, 30.0, 20.0])


def test_with_only_switched_off_branches_the_import_is_the_grid_generators():
    """
    The campus file was drafted before the switching. The grid generator
    then feeds only what is on its own bus; switched off, it gives nothing.
    """
    n = site()
    draft = draft_campus(n)
    n.links.loc["tr", "active"] = False
    _set(n, "generators_t", "p", grid=[1.0, 2.0, 3.0])
    assert imports(n, draft) == pytest.approx([1.0, 2.0, 3.0])
    n.generators.loc["grid", "active"] = False  # its old dispatch stays
    assert imports(n, draft) == pytest.approx([0.0, 0.0, 0.0])


def test_the_import_reads_a_generators_and_a_loads_sign():
    """An export sink modelled as a generator that draws: sign -1."""
    n = site()
    n.add("Generator", "sink", bus="poc", carrier="solar", p_nom=9.0, sign=-1.0)
    _set(n, "generators_t", "p", sink=[1.0, 2.0, 3.0])
    draft = draft_campus(site())
    assert imports(n, draft) == pytest.approx([41.0, 32.0, 23.0])


def test_a_line_fed_site_reads_the_grid_generators_dispatch():
    n = site()
    n.remove("Link", "tr")
    n.add("Line", "ohl", bus0="poc", bus1="mv", s_nom=80.0, x=0.1, r=0.1)
    _set(n, "lines_t", "p0", ohl=[40.0, 30.0, 20.0])
    _set(n, "lines_t", "p1", ohl=[-40.0, -30.0, -20.0])
    draft = draft_campus(
        solved_hub()
    )  # any campus file whose connection point is named
    draft.spec["campus"]["pcc"]["pypsa_name"] = "poc"
    draft.spec["campus"]["units"] = {
        "IT": {"kind": "load", "bus": "MV", "pypsa_name": "it"}
    }
    assert imports(n, draft) == pytest.approx([40.0, 30.0, 20.0])


def test_a_connection_point_nothing_joins_is_refused():
    n = site()
    draft = draft_campus(n)
    n.remove("Link", "tr")
    n.remove("Generator", "grid")
    with pytest.raises(ContractError, match="nothing in the project connects.*poc"):
        campus_hourly(n, draft.spec)


# ── the tie state ──────────────────────────────────────────────────────────


def test_a_switched_off_branch_does_not_hold_an_open_tie_closed():
    n = site()
    n.links.loc["tr", "p_max_pu"] = 0.0
    n.add("Line", "ohl", bus0="poc", bus1="mv", s_nom=80.0, x=0.1, active=False)
    n.add("Link", "tr2", bus0="poc", bus1="mv", p_nom=30.0, active=False)
    assert pcc_tie_open(n, "poc").all()
    pcc = draft_campus(n).spec["campus"]["pcc"]
    assert pcc["tie_normally_open"] is True
    assert pcc["p_connection_mw"]["value"] == 80.0  # not the switched-off 30


@pytest.mark.parametrize("flag", [np.nan, pd.NA, None, "no"])
def test_a_flag_that_cannot_be_read_leaves_the_tie_closed(flag):
    n = site()
    n.links.loc["tr", "p_max_pu"] = 0.0
    n.add("Line", "ohl", bus0="poc", bus1="mv", s_nom=80.0, x=0.1)
    n.lines["active"] = n.lines["active"].astype(object)
    n.lines.at["ohl", "active"] = flag
    assert not pcc_tie_open(n, "poc").any()


def test_a_links_third_port_at_the_connection_point_holds_the_tie_closed():
    n = site()
    n.links.loc["tr", "p_max_pu"] = 0.0
    n.add("Bus", "gas", carrier="gas")
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "chp", bus0="gas", bus1="heat", bus2="poc", p_nom=9.0)
    assert not pcc_tie_open(n, "poc").any()


def test_a_line_in_service_beside_an_open_tie_leaves_no_connection_rating():
    n = site()
    n.links.loc["tr", "p_max_pu"] = 0.0
    n.add("Line", "ohl", bus0="poc", bus1="mv", s_nom=80.0, x=0.1, r=0.1)
    assert "tie_normally_open" not in draft_campus(n).spec["campus"]["pcc"]


def test_only_links_at_the_connection_point_decide_the_tie():
    n = site()
    n.links.loc["tr", "p_max_pu"] = 0.0
    n.add("Bus", "mv2", v_nom=20.0)
    n.add("Link", "feed", bus0="mv", bus1="mv2", p_nom=5.0)
    assert pcc_tie_open(n, "poc").all()


def test_a_branch_outside_its_build_window_still_holds_the_tie_closed():
    n = site((2030, 2040))
    n.links.loc["tr", "p_max_pu"] = 0.0
    n.add("Line", "ohl", bus0="poc", bus1="mv", s_nom=80.0, x=0.1, build_year=2040)
    assert not pcc_tie_open(n, "poc").any()


# ── the balance line ───────────────────────────────────────────────────────


def test_a_store_on_an_ac_bus_leaves_a_gap_the_draft_states():
    """The Store gives 12 MW in 2040's hour 1; the grid gives 12 MW less there."""
    n = site((2030, 2040))
    n.add("Store", "cell", bus="mv", e_nom=50.0)
    store = np.zeros(2 * HOURS)
    store[HOURS + 1] = 12.0
    grid = np.array([40.0, 30.0, 20.0] * 2) - store
    _set(n, "stores_t", "p", cell=store)
    _set(n, "generators_t", "p", grid=grid)
    _set(n, "links_t", "p0", tr=grid)
    _set(n, "links_t", "p1", tr=-grid)
    (gap,) = balance(draft_campus(n))
    assert "2040" in gap and "hour 1" in gap and "-12.0 MW" in gap


def test_a_links_losses_are_not_a_gap():
    n = site()
    grid = np.array([40.0, 30.0, 20.0]) / 0.9
    _set(n, "generators_t", "p", grid=grid)
    _set(n, "links_t", "p0", tr=grid)
    assert balance(draft_campus(n)) == []


def test_a_deployment_unit_layout_counts_the_losses_of_the_feeder_it_replaces():
    """The layout removes the critical bus, but its feeder Link still loses power."""
    n = DU.du_hub()
    feeder = _feeder(n)
    n.links.loc[feeder, "efficiency"] = 0.95
    loads = n.loads_t.p_set
    fed = loads["it_load"] / 0.95
    grid = (fed + loads["cooling"] + loads["offices"]) / 0.995
    assert (fed - loads["it_load"]).min() > 1.0  # far above the tolerance
    n.loads_t.p = loads.copy()
    n.generators_t.p = pd.DataFrame(0.0, n.snapshots, n.generators.index)
    n.generators_t.p["grid_supply"] = grid
    n.storage_units_t.p = pd.DataFrame(0.0, n.snapshots, n.storage_units.index)
    n.links_t.p0 = pd.DataFrame({"grid_import": grid, feeder: fed})
    n.links_t.p1 = pd.DataFrame(
        {"grid_import": -0.995 * grid, feeder: -loads["it_load"]}
    )
    draft = draft_campus(n, layout=DU.layout())
    assert imports(n, draft) == pytest.approx(grid.to_numpy())
    assert balance(draft) == []


def test_a_campus_without_a_load_is_still_checked():
    n = site()
    n.remove("Load", "it")
    (gap,) = balance(draft_campus(n))
    assert "in 3 of 3 hours" in gap and "+40.0 MW" in gap


def test_a_switched_off_links_old_flow_is_not_a_loss():
    n = site()
    n.add("Link", "tr2", bus0="poc", bus1="mv", p_nom=30.0, active=False)
    _set(n, "links_t", "p0", tr2=9.0)
    _set(n, "links_t", "p1", tr2=-8.0)
    assert balance(draft_campus(n)) == []


@pytest.mark.parametrize("off_mw, stated", [(0.09, False), (0.11, True)])
def test_the_gap_is_stated_above_a_tenth_of_a_megawatt(off_mw, stated):
    n = site()
    _set(n, "generators_t", "p", genset=np.array([0.0, 10.0, 20.0]) + off_mw)
    lines = balance(draft_campus(n))
    assert bool(lines) is stated
    assert all("tolerance 0.1 MW" in s and "not drafted" in s for s in lines)


def test_an_hour_without_load_keeps_the_tenth_of_a_megawatt():
    n = site()
    _set(n, "loads_t", "p", it=0.0)
    grid = np.array([0.0, -10.0, -20.0])
    _set(n, "links_t", "p0", tr=grid)
    _set(n, "links_t", "p1", tr=-grid)
    _set(n, "generators_t", "p", grid=grid)
    assert balance(draft_campus(n)) == []
    _set(n, "generators_t", "p", genset=[0.11, 10.0, 20.0])
    (gap,) = balance(draft_campus(n))
    assert "hour 0" in gap and "tolerance 0.1 MW" in gap


@pytest.mark.parametrize("off_mw, stated", [(0.9, False), (1.1, True)])
def test_a_large_site_tolerates_a_thousandth_of_its_load(off_mw, stated):
    n = site()
    grid = np.array([1000.0, 990.0, 980.0])
    _set(n, "loads_t", "p", it=1000.0)
    _set(n, "links_t", "p0", tr=grid)
    _set(n, "links_t", "p1", tr=-grid)
    _set(n, "generators_t", "p", genset=np.array([0.0, 10.0, 20.0]) + off_mw, grid=grid)
    lines = balance(draft_campus(n))
    assert bool(lines) is stated
    assert all("tolerance 1 MW" in s for s in lines)


def test_an_unsolved_network_or_an_unreadable_flow_reads_not_checked():
    n = site()
    _set(n, "links_t", "p1", tr=[-40.0, np.nan, -20.0])
    (line,) = balance(draft_campus(n))
    assert "not checked" in line
    (line,) = balance(draft_campus(_unsolved(site())))
    assert "not checked" in line and "not solved" in line


@pytest.mark.parametrize(
    "table, attr, name",
    [
        ("links_t", "p1", "tr"),
        ("generators_t", "p", "genset"),
        ("loads_t", "p", "it"),
        ("lines_t", "p1", "wire"),
    ],
)
def test_text_in_a_flow_reads_not_checked(table, attr, name):
    n = site()
    n.add("Bus", "end", v_nom=20.0)
    n.add("Line", "wire", bus0="mv", bus1="end", s_nom=9.0, x=0.1, r=0.1)
    _set(n, table, attr, **{name: "x" * 5000})
    (line,) = balance(draft_campus(n))
    assert "not checked" in line and "xxx" in line and len(line) < 300


def test_a_solved_load_that_is_text_is_rated_at_its_set_point_and_named():
    n = site()
    peak = float(n.loads.at["it", "p_set"])
    _set(n, "loads_t", "p", it="many")
    draft = draft_campus(n)
    assert (
        f"load it: in the draft at its set point, {peak:.1f} MW, because its solved power cannot be read"
        in lines_about(draft, "load it")
    )
    (unit,) = [
        u for u in draft.spec["campus"]["units"].values() if u.get("pypsa_name") == "it"
    ]
    assert unit["p_mw"]["value"] == pytest.approx(peak)
    n.loads.loc["it", "p_set"] = 0.0
    assert any(
        "never draws" in line for line in lines_about(draft_campus(n), "load it")
    )


def test_a_ports_flow_that_is_text_is_listed_as_unreadable():
    n = site()
    n.add("Bus", "gas", carrier="gas")
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "chp", bus0="gas", bus1="heat", bus2="mv", p_nom=20.0)
    _set(n, "links_t", "p2", chp="many")
    (line,) = lines_about(draft_campus(n), "chp")
    assert "its flow cannot be read" in line
