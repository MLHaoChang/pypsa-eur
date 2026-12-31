# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""One definition of the critical load for every reader (E4-54)."""

import json

import numpy as np
import pandas as pd
import project_templates.eh_templates as T
import pypsa
import pytest

from models import energy_hub as M
from models.energy_hub import DtcConfig
from services.adequacy import bop, critical_feeders, dtc, eh_study, island_survival, rbd
from services.adequacy import critical_load as cl
from services.adequacy.rbd import Component, KofN
from tests._outage_data_before import PUBLISHED, with_former_outage_data

HOURS = 24


def _site(cooling_bus="mv", marked=True):
    """Grid 30 MW and three units of 10 MW on ``mv``; 20 MW of servers behind a
    feeder with 2 % losses; 8 MW of cooling and 2 MW of offices on ``mv``."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    for b in ("grid", "mv", "it", "plant"):
        n.add("Bus", b, v_nom=11.0, carrier="AC")
    n.add("Carrier", "AC")
    n.add("Generator", "grid_supply", bus="grid", p_nom=500.0, carrier="AC")
    n.add("Link", "import", bus0="grid", bus1="mv", p_nom=30.0, carrier="AC")
    n.add("Link", "feeder", bus0="mv", bus1="it", p_nom=60.0, efficiency=0.98)
    n.add("Link", "plant_feeder", bus0="mv", bus1="plant", p_nom=20.0)
    for i in range(3):
        n.add("Generator", f"g{i}", bus="mv", p_nom=10.0, carrier="gas")
    n.add("Load", "servers", bus="it", p_set=20.0)
    n.add("Load", "cooling", bus=cooling_bus, p_set=8.0)
    n.add("Load", "offices", bus="mv", p_set=2.0)
    for frame, names in ((n.generators, n.generators.index), (n.links, n.links.index)):
        frame.loc[names, "outage_rate_value"] = 0.01
        frame.loc[names, "outage_rate_basis"] = "FOR"
        frame.loc[names, "mttr_hours"] = 24.0
    n.links["eh_role"] = ["grid_import", "", ""]
    n.buses["eh_critical"] = n.buses.index == "it"
    if marked:
        n.loads["eh_critical"] = n.loads.index == "cooling"
    return n


def _island(*critical):
    loads = ("servers", "cooling", "offices")
    return {"units": {x: {"kind": "load", "critical": x in critical} for x in loads}}


# ── The definition ────────────────────────────────────────────────────────


def test_a_marked_load_is_critical_and_its_bus_is_not():
    n = _site()
    assert cl.critical_loads(n) == {"servers", "cooling"}
    assert cl.critical_buses(n) == {"it"}
    assert cl.fed_buses(n) == {"it", "mv"}
    assert cl.loads_beside(n) == {"cooling"}


def test_without_a_mark_on_a_load_only_the_bus_counts():
    n = _site(marked=False)
    assert cl.critical_loads(n) == {"servers"} and cl.fed_buses(n) == {"it"}
    assert cl.critical_loads(n, buses=["mv"]) == {"servers", "cooling", "offices"}
    assert cl.critical_loads(n, loads=["offices"]) == {"servers", "offices"}


@pytest.mark.parametrize("value", [np.nan, None, False, "false", 0])
def test_an_empty_or_false_mark_marks_nothing(value):
    n = _site()
    n.loads["eh_critical"] = n.loads["eh_critical"].astype(object)
    n.loads.at["cooling", "eh_critical"] = value
    assert cl.critical_loads(n) == {"servers"}


def test_the_load_in_mw_reads_series_and_leaves_out_what_is_switched_off():
    n = _site()
    shape = np.arange(HOURS, dtype=float)
    n.loads_t.p_set["cooling"] = shape
    assert cl.load_mw(n, ["servers", "cooling"]) == pytest.approx(20.0 + shape)
    n.loads.at["servers", "active"] = False
    assert cl.load_mw(n, ["servers", "cooling"]) == pytest.approx(shape)


@pytest.mark.parametrize("tid", sorted(T.BUILDERS))
def test_the_templates_mark_the_same_loads_in_the_network_and_the_electrical_model(tid):
    n, island = T.BUILDERS[tid](), T.island_config(tid, None)
    assert cl.note(n, island) is None
    if island is not None:
        assert island_survival.critical_state(n, island)["state"] == "tagged"
    if tid.startswith("eh_datacenter"):
        assert cl.critical_loads(n) == {"it_load", "cooling"}


def test_the_data_centre_with_its_cooling_as_a_plant_keeps_the_mark():
    raw = {"cooling": {}}
    n = T.BUILDERS["eh_datacenter"](load_spec=T.dc_load_spec("eh_datacenter", raw))
    assert "dc_cooling_plant" in n.meta
    assert cl.critical_loads(n) == {"it_load", "cooling"}


# ── What differs from the electrical model is said ────────────────────────


def test_the_sentence_names_the_loads_only_one_side_marks():
    n = _site(marked=False)
    assert cl.note(n, _island("servers")) is None
    text = cl.note(n, _island("servers", "cooling"))
    assert "electrical model counts “cooling” as critical, but the reliability" in text
    assert "The reliability figures count" not in text
    text = cl.note(n, _island("offices"))
    assert "counts “offices” as critical" in text
    assert "The reliability figures count “servers” as critical" in text
    assert "Tick “Critical load” on the load's card" in text


def test_names_in_a_sentence_are_quoted_and_cut_after_five():
    assert cl.quoted(["a"]) == "“a”"
    assert cl.quoted(["a", "b"]) == "“a” and “b”"
    assert cl.quoted("abcde") == "“a”, “b”, “c”, “d” and “e”"
    assert cl.quoted("abcdefg") == "“a”, “b”, “c”, “d”, “e” and 2 more"


@pytest.mark.parametrize(
    ("buses", "far", "words"),
    [
        ([], False, "No bus is marked as critical. Select the bus on the map and tick"),
        (
            ["it", "mv"],
            False,
            "Several buses are marked as critical: “it” and “mv”.",
        ),
        (
            ["it"],
            True,
            "The critical load “pumps” is neither on the critical bus nor on",
        ),
    ],
)
def test_a_network_without_a_diagram_says_why_in_plain_words(buses, far, words):
    n = _site()
    n.buses["eh_critical"] = [b in buses for b in n.buses.index]
    if far:
        n.add("Bus", "yard")
        n.add("Load", "pumps", bus="yard", p_set=1.0)
        n.loads["eh_critical"] = n.loads.index == "pumps"
    with pytest.raises(rbd.NoDiagram) as exc:
        rbd.template_rbd(n)
    assert exc.value.plain.startswith(words)
    assert "eh_critical" not in exc.value.plain and "RBD" not in exc.value.plain


def test_no_sentence_when_one_side_marks_nothing():
    n = _site()
    assert cl.note(n, None) is None and cl.note(n, _island()) is None
    n.buses["eh_critical"] = False
    n.loads["eh_critical"] = False
    assert cl.note(n, _island("servers")) is None


def test_the_sentence_reads_the_projects_own_settings(tmp_path):
    from types import SimpleNamespace

    from services.adequacy.island_config import SIDECAR_NAME

    n = T.BUILDERS["eh_datacenter"]()
    (tmp_path / SIDECAR_NAME).write_text(
        json.dumps(T.island_config("eh_datacenter", None))
    )
    ctx = SimpleNamespace(network=n, storage_dir=tmp_path)
    assert cl.note_field(ctx) == {}
    n.loads["eh_critical"] = False
    assert "counts “cooling” as critical" in cl.note_field(ctx)["critical_load_note"]
    (tmp_path / SIDECAR_NAME).write_text("{not json")
    assert cl.note_field(ctx) == {}


@pytest.fixture
def old_data_centre(client, install_network, tmp_path):
    """A data centre made before its cooling had a mark, with its electrical model."""
    from services.adequacy.island_config import SIDECAR_NAME
    from services.pypsa_service import PyPSAService

    n = T.BUILDERS["eh_datacenter"]()
    n.loads = n.loads.drop(columns="eh_critical")
    install_network(n)
    ctx = PyPSAService.get_active_context()
    ctx.storage_dir = tmp_path
    island = T.island_config("eh_datacenter", None)
    (tmp_path / SIDECAR_NAME).write_text(json.dumps(island))
    ctx.solver_state["eh_study"] = {"status": "done", "study": "eh_study"}
    return client


def test_the_study_and_the_failure_table_serve_the_sentence_until_the_mark_is_set(
    old_data_centre,
):
    client = old_data_centre
    for url in ("/api/results/eh_study", "/api/results/fmeca"):
        body = client.get(url)
        assert body.status_code == 200, body.text
        assert "counts “cooling” as critical" in body.json()["critical_load_note"]
    before = client.get("/api/results/fmeca").json()["critical_peak_mw"]
    load = client.get("/api/network/loads").json()
    cooling = next(x for x in load if x["name"] == "cooling")
    put = client.put(
        "/api/network/loads/cooling", json={**cooling, "eh_critical": True}
    )
    assert put.status_code == 200, put.text
    after = client.get("/api/results/fmeca").json()
    assert "critical_load_note" not in after
    assert after["critical_peak_mw"] > before + 10
    assert "critical_load_note" not in client.get("/api/results/eh_study").json()


# ── The readers ───────────────────────────────────────────────────────────


def test_the_grid_outage_test_counts_per_load_when_a_marked_load_has_neighbours():
    pack = M.default_weak_flexible_pack()
    config = eh_study.derive_dtc_config(_site(), pack)
    assert config.attribution == "per_load"
    assert dtc._critical_loads(_site(), config) == {"servers", "cooling"}
    plain = eh_study.derive_dtc_config(_site(marked=False), pack)
    assert plain.attribution == "bus_aggregate_not_per_load"
    assert plain.critical_load_ids == []
    # A study with settings of its own must not miss the marked load either.
    own = DtcConfig(critical_bus_ids=["it"], islanding_contingencies=["import"])
    assert dtc.counted_as(_site(), own) == "per_load"
    assert dtc.counted_as(_site(marked=False), own) == own.attribution


def test_a_site_with_only_marked_loads_can_be_stressed():
    n = _site()
    n.buses["eh_critical"] = False
    config = eh_study.derive_dtc_config(n, M.default_weak_flexible_pack())
    assert config.critical_load_ids == ["cooling"] and config.critical_bus_ids == []


@pytest.mark.parametrize("critical_loads, warned", [(["cooling"], False), ([], True)])
def test_a_marked_load_ends_the_question_for_one(critical_loads, warned):
    from services import flow_service

    ready = {"critical_buses": [], "dtc": {"critical_loads": critical_loads}}
    items = flow_service._readiness_items(ready, voll_noted=True)
    assert ("eh_no_critical_load" in {i["code"] for i in items}) is warned


def test_the_planning_overlay_keeps_the_marked_load():
    n = _site()
    config = eh_study.derive_dtc_config(n, M.default_weak_flexible_pack())
    dtc.apply_retained_critical_demand(n, config)
    assert n.loads["p_set"].to_dict() == {
        "servers": 20.0,
        "cooling": 8.0,
        "offices": 0.0,
    }


def test_the_only_path_to_a_marked_load_is_counted():
    """Chillers on a bus of their own behind one feeder (GK A2)."""
    found = {}
    for marked in (False, True):
        rows, *_ = critical_feeders.critical_feeders(
            _site("plant", marked),
            hub_buses=["mv", "it", "plant"],
            import_links=["import"],
        )
        found[marked] = {r["name"]: r["buses"] for r in rows}
    assert found[False] == {"feeder": ["it"]}
    assert found[True] == {"feeder": ["it"], "plant_feeder": ["plant"]}


def test_the_break_even_divides_by_all_critical_load():
    from services.results.finance_case import _island_critical_load

    assert _island_critical_load(_site()) == ["island_critical_load_mw:28"]
    assert _island_critical_load(_site(marked=False)) == ["island_critical_load_mw:20"]


# ── The block diagram ─────────────────────────────────────────────────────


def test_the_supply_must_deliver_the_marked_load_and_the_feeder_need_not():
    got = rbd.template_rbd(_site(), balance_of_plant=False)
    supply, feeders = got.root.children
    assert feeders.threshold_mw == 20.0
    assert supply.threshold_mw == pytest.approx(20.0 / 0.98 + 8.0)
    assert got.assumptions["critical_peak_mw"] == 28.0


def test_the_diagram_adds_the_loads_hour_by_hour():
    n = _site()
    n.loads_t.p_set["servers"] = np.where(np.arange(HOURS) < 12, 20.0, 10.0)
    n.loads_t.p_set["cooling"] = np.where(np.arange(HOURS) < 12, 2.0, 8.0)
    got = rbd.template_rbd(n, balance_of_plant=False).assumptions
    assert got["source_demand_mw"] == pytest.approx(20.0 / 0.98 + 2.0)
    assert got["critical_peak_mw"] == 22.0


def test_a_marked_load_the_diagram_has_no_place_for_is_refused():
    with pytest.raises(ValueError, match="cooling is on neither"):
        rbd.template_rbd(_site("plant"))
    rbd.template_rbd(_site("plant", marked=False))


def _unit(name, q, mw):
    return Component(name, q=q, mttr_hours=24.0, capacity_mw=mw)


def _up(grid, fuel, units, demand):
    """Every state by hand: the up units count only with fuel."""
    import itertools

    total = 0.0
    for states in itertools.product((True, False), repeat=2 + len(units)):
        leaves = (grid, fuel, *units)
        p = np.prod([1 - c.q if s else c.q for c, s in zip(leaves, states)])
        mw = grid.capacity_mw * states[0]
        mw += states[1] * sum(u.capacity_mw for u, s in zip(units, states[2:]) if s)
        total += p * (mw >= demand - 1e-9)
    return total


@pytest.mark.parametrize("grid_mw, demand", [(39.8, 51.5), (30.0, 45.0), (5.0, 42.0)])
def test_units_on_one_fuel_line_too_small_alone_count_beside_the_grid(grid_mw, demand):
    """Four units of 10 MW: the grid leaves over what two of them carry, and one unit
    out is not a site outage. Exact here: neither supply can do without the other."""
    units = [_unit(f"u{i}", 0.03, 10.0) for i in range(4)]
    fuel, grid = _unit("fuel", 0.001, 0.0), _unit("grid", 0.002, grid_mw)
    pool = bop.fuel_pool(fuel, units, demand, "Fuel", [grid])
    got = rbd.availability(KofN("supply", (grid, pool), threshold_mw=demand))
    assert got == pytest.approx(_up(grid, fuel, units, demand), abs=1e-12)


def test_the_data_centre_diagram_by_hand():
    """51.5 MW at the switchboard with the cooling: the grid's 39.8 MW and two of the
    four 10 MW units, neither enough without the other; the transformer carries the
    servers alone."""
    # At the failure data these hours were worked out with.
    n = with_former_outage_data(T.BUILDERS["eh_datacenter"](), links=PUBLISHED)
    got = rbd.template_rbd(n, balance_of_plant=False)
    assert got.assumptions["source_demand_mw"] == pytest.approx(51.5, abs=0.05)
    q = {c.name: c.q for c in rbd.components(got.root)}
    unit, down = 1 - q["genset_1"], q["genset_1"]
    two = 1 - down**4 - 4 * unit * down**3
    grid = (1 - q["grid_import"]) * (1 - q["grid_supply"])
    hand = grid * two * (1 - q["site_transformer"])
    assert rbd.availability(got.root) == pytest.approx(hand, abs=1e-12)
    assert (1 - hand) * 8760 == pytest.approx(36.56, abs=0.01)
    # The balance of plant adds hours, not a second count of the units. Its gas supply line now has a source:
    # (0.0064 x 176.1 + 4) / 60 = 0.085 h a year, where the assumed value gave 0.0014 x 72 = 0.101 and 39.14 in all.
    full = rbd.template_rbd(n)
    assert (1 - rbd.availability(full.root)) * 8760 == pytest.approx(39.12, abs=0.01)


def test_the_data_centre_diagram_at_the_bad_case_by_hand():
    """As above with the template's own data. A genset is out 2.26 x 478 = 1,080.3 h a year, the connection 0.0283 x
    3,311 + 95 / 24 = 97.7 h and the transformer 0.0283 x 3,311 = 93.7 h, each of 8,760 h."""
    down = 2.26 * 478 / 8760
    two = 1 - down**4 - 4 * (1 - down) * down**3
    grid = 1 - (0.0283 * 3311 + 95 / 24) / 8760
    hand = grid * two * (1 - 0.0283 * 3311 / 8760)
    assert (1 - hand) * 8760 == pytest.approx(248.7, abs=0.1)
    n = T.BUILDERS["eh_datacenter"]()
    got = rbd.template_rbd(n, balance_of_plant=False)
    assert (1 - rbd.availability(got.root)) * 8760 == pytest.approx(248.7, abs=0.1)


@pytest.mark.parametrize(
    "new, hours", [(0, 39.14), (12, 38.7), (20, 38.7), (36.7, 38.7)]
)
def test_a_further_unit_never_makes_the_data_centre_worse(new, hours):
    """GK A2's four rows, balance of plant included. Counting every state gives 39.1,
    23.6, 23.6 and 21.7 h: the figure is safe, and the diagram says it can be too high."""
    # At the failure data these hours were worked out with.
    n = with_former_outage_data(T.BUILDERS["eh_datacenter"](), links=PUBLISHED)
    n.generators.loc["genset_new", ["p_nom", "p_nom_extendable"]] = [float(new), False]
    model = rbd.template_rbd(n)
    down = (1 - rbd.availability(model.root)) * 8760
    assert down == pytest.approx(hours, abs=0.05)
    assert bop.SHARES_THE_LOAD in rbd.rbd_table(model)[0]["note"]


def test_the_diagram_says_nothing_where_its_figure_is_exact():
    n = T.BUILDERS["eh_datacenter"]()
    n.loads["eh_critical"] = False  # the grid carries the servers alone
    assert bop.SHARES_THE_LOAD not in rbd.rbd_table(rbd.template_rbd(n))[0]["note"]


@pytest.mark.parametrize("sizes", [(10.0,) * 4 + (36.67,), (25.0, 25.0, 10.0)])
def test_a_pool_that_carries_the_demand_alone_never_needs_all_its_units(sizes):
    """The data centre with the unit its study builds: the grid and three small units
    are enough, so the large one alone is no site outage. Better than asking for the
    whole demand, and never better than the count of every state."""
    units = [_unit(f"u{i}", 0.03, mw) for i, mw in enumerate(sizes)]
    fuel, grid = _unit("fuel", 0.001, 0.0), _unit("grid", 0.002, 39.8)
    demand = 51.5

    def up(pool):
        return rbd.availability(KofN("supply", (grid, pool), threshold_mw=demand))

    strict = up(bop._pool(fuel, units, demand, "Fuel"))
    got = up(bop.fuel_pool(fuel, units, demand, "Fuel", [grid]))
    assert strict + 0.02 < got <= _up(grid, fuel, units, demand)


def test_a_pool_beside_two_supplies_is_never_too_good():
    """Two connections and a pool: whichever level is chosen, no state counts that
    the hand count leaves out."""
    import itertools

    units = [_unit(f"u{i}", 0.05, 10.0) for i in range(3)]
    fuel = _unit("fuel", 0.01, 0.0)
    a, b = _unit("a", 0.02, 25.0), _unit("b", 0.04, 15.0)
    demand = 45.0
    pool = bop.fuel_pool(fuel, units, demand, "Fuel", [a, b])
    got = rbd.availability(KofN("supply", (a, b, pool), threshold_mw=demand))
    true = 0.0
    for sa, sb, sf, *su in itertools.product((True, False), repeat=6):
        leaves, states = (a, b, fuel, *units), (sa, sb, sf, *su)
        p = np.prod([1 - c.q if s else c.q for c, s in zip(leaves, states)])
        true += p * (25.0 * sa + 15.0 * sb + 10.0 * sf * sum(su) >= demand)
    all_of_it = bop._pool(fuel, units, 30.0, "Fuel")
    strict = rbd.availability(KofN("supply", (a, b, all_of_it), threshold_mw=demand))
    assert strict <= got <= true


def test_the_whole_demand_stays_one_of_the_pools_levels():
    """Ten units of 10 MW beside a 20 MW grid out 2 %, 40 MW: the units carry the site
    alone. Held at what the grid leaves over, they would be out with the grid."""
    units = [_unit(f"u{i}", 0.03, 10.0) for i in range(10)]
    fuel, grid = _unit("fuel", 0.001, 0.0), _unit("grid", 0.02, 20.0)
    pool = bop.fuel_pool(fuel, units, 40.0, "Fuel", [grid])
    got = rbd.availability(KofN("supply", (grid, pool), threshold_mw=40.0))
    assert (1 - got) * 8760 == pytest.approx(8.8, abs=0.2)


def test_units_with_two_fuels_count_beside_the_grid_too():
    """One gas and one oil unit behind one step-up: the pool behind both fuel paths
    counts at what the grid leaves over, and the diagram says that it shares."""
    n = _site()
    n.loads.loc["servers", "p_set"] = 0.98 * 27.0  # 35 MW with the cooling, the grid 30
    n.links.loc["import", "p_nom"] = 30.0
    n.add("Bus", "lv", v_nom=0.4, carrier="AC")
    n.generators.loc[["g0", "g1"], "bus"] = "lv"
    n.generators.loc["g1", "carrier"] = "diesel"
    n.add("Link", "step_up", bus0="lv", bus1="mv", p_nom=25.0)
    n.links.loc["step_up", ["outage_rate_value", "outage_rate_basis", "mttr_hours"]] = [
        0.01,
        "FOR",
        24.0,
    ]
    n.links["eh_role"] = n.links["eh_role"].fillna("")
    model = rbd.template_rbd(n)
    supply = model.root.children[0]
    pool = supply.children[-1]
    assert pool.children[0].name == "Fuel paths in series"
    assert supply.threshold_mw == pytest.approx(35.0)
    assert rbd.capacity_mw(pool) == pytest.approx(5.0)
    assert bop.SHARES_THE_LOAD in rbd.rbd_table(model)[0]["note"]


def test_a_marked_load_on_the_critical_bus_is_counted_once():
    n = _site()
    n.loads.loc["servers", "eh_critical"] = True
    assert cl.loads_beside(n) == {"cooling"}
    got = rbd.template_rbd(n, balance_of_plant=False)
    assert got.assumptions["critical_peak_mw"] == 28.0


def test_the_diagram_names_a_marked_load_that_is_switched_off():
    n = _site()
    n.loads.loc["cooling", "active"] = False
    got = rbd.template_rbd(n, balance_of_plant=False)
    assert got.assumptions["loads_off"] == ["cooling"]
    assert got.assumptions["critical_peak_mw"] == 20.0


def test_the_grid_outage_test_and_its_planning_use_the_marks_over_their_settings():
    """Settings that name only the critical bus: both still count per load."""
    import threading

    from services.solver_service import SolverConfig

    own = DtcConfig(critical_bus_ids=["it"], islanding_contingencies=["import"])
    assert own.attribution != "per_load"
    n = _site()
    for col in ("marginal_cost", "capital_cost"):
        n.generators[col] = 1.0
    run = {"lock": threading.Lock(), "stop_event": threading.Event(), "dtc": own}
    out = dtc.run_dtc_stress(n, SolverConfig(voll=5000.0), **run)
    assert out["attribution"] == "per_load"
    row = out["contingencies"][0]
    assert row["critical_loads"] == ["cooling", "servers"]
    # Three units of 10 MW against 30.4 MW: the cooling comes first at the switchboard.
    assert set(row["critical_unserved_by_load"]) == {"cooling", "servers"}

    keep = _site()
    dtc.apply_retained_critical_demand(keep, own)
    assert keep.loads.at["cooling", "p_set"] == 8.0
    assert keep.loads.at["offices", "p_set"] == 0.0

    n.generators.loc["g0", "p_nom_extendable"] = True
    plan = dtc.run_dtc_planning(
        n, SolverConfig(voll=5000.0, ens_cap_permyriad=100.0), **run
    )
    assert plan["attribution"] == "per_load"


def test_the_break_even_says_when_the_electrical_model_marks_other_loads(tmp_path):
    from services.adequacy.island_config import SIDECAR_NAME
    from services.results import baseline

    n = T.BUILDERS["eh_datacenter"]()
    (tmp_path / SIDECAR_NAME).write_text(
        json.dumps(T.island_config("eh_datacenter", None))
    )
    assert baseline._other_critical_loads(n, tmp_path) == ()
    n.loads["eh_critical"] = False
    assert baseline._other_critical_loads(n, tmp_path) == (
        "critical_loads_differ:“cooling”",
    )


def test_the_break_even_carries_the_flag_of_the_other_critical_loads(
    monkeypatch, tmp_path
):
    """The second pass on #3344: the retry without the island rows adds it."""
    from types import SimpleNamespace

    from services.pypsa_service import PyPSAService
    from services.results import baseline as B

    monkeypatch.setattr(B, "baseline_network", lambda n, plan, supplies: object())
    monkeypatch.setattr(B, "reference_supplies", lambda n, cfg: ())
    monkeypatch.setattr(B, "_key", lambda *a, **k: "key")
    monkeypatch.setattr(B, "_CACHE", {})
    monkeypatch.setattr(
        PyPSAService, "solve_target_context", staticmethod(lambda: None)
    )
    monkeypatch.setattr(B, "_other_critical_loads", lambda n, storage: ("the_flag",))
    status = iter(["infeasible", "optimal"])
    got = B.solve_baseline(
        SimpleNamespace(),
        SimpleNamespace(island_constraints=True),
        B.BaselinePlan(removed=(), kept=(("Generator", "g"),), flags=()),
        solve=lambda *a, **k: (next(status), ""),
    )
    assert "the_flag" in got.plan.flags
