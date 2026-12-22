"""
Switches in a campus file: the one gate, the net and the positions of a net.

* every reader that is not on ``SWITCH_READERS`` refuses a campus with
  switches or interlocks by name, before it writes anything;
* every module that reads the transformers or cables of a campus is in the
  table below, with the way it is kept from ignoring a switch;
* the net of a built campus against the same net written in pandapower;
* a campus without switches is built exactly as before.
"""

import ast
import copy
from pathlib import Path

import pandapower as pp
import pandas as pd
import pytest
import yaml
from pandas.testing import assert_frame_equal

from gridspine.drivers import campus_study as cs
from gridspine.ingest import campus as ingest
from gridspine.ingest.aggregate import aggregate, freeze
from gridspine.ingest.campus import build_campus, load_campus
from gridspine.ranking import campus as ranking
from gridspine.schema import switches as S
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_invest import select_assets
from gridspine.static.campus_milp import select_assets_milp
from gridspine.static.switches import with_position
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_island_schema import genset, gfm_bess, pv_qu

ROOT = Path(__file__).resolve().parents[2]
READER = "gridspine.static.switches"


def coupler(**kw):
    return {
        "kind": "bus_coupler",
        "from_bus": "MV1",
        "to_bus": "MV3",
        "normal_position": "open",
        **kw,
    }


def two_bars(**switch):
    """TR1 feeds MV1 and, by a cable, MV2; TR2 feeds MV3; a coupler joins MV1 and MV3."""
    spec = campus_spec()
    c = spec["campus"]
    c["buses"]["MV3"] = {"vn_kv": 20.0}
    c["transformers"]["TR2"]["lv_bus"] = "MV3"
    c["units"]["DC_2"] = {"kind": "load", "bus": "MV3", "p_mw": t(10.0), "pf": t(0.98)}
    c["switches"] = {"BC-20": coupler(**switch)}
    return spec


def transfer_campus(position="MV2", name="TS-123456789"):
    """A 12-character transfer switch feeds MV4 from MV2 or from MV3."""
    spec = two_bars()
    c = spec["campus"]
    c["buses"]["MV4"] = {"vn_kv": 20.0}
    c["units"]["DC_4"] = {"kind": "load", "bus": "MV4", "p_mw": t(2.0), "pf": t(1.0)}
    c["switches"][name] = {
        "kind": "transfer_switch",
        "load_bus": "MV4",
        "source_buses": ["MV2", "MV3"],
        "normal_position": position,
    }
    return spec


def interlocks_only():
    spec = campus_spec()
    spec["campus"]["interlocks"] = {
        "IL-1": {"members": ["TR1", "TR2"], "max_closed": 1}
    }
    return spec


def stored_run(run, spec):
    run.mkdir(exist_ok=True)
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    return run


# --------------------------------------------------------------------------
# the gate


def _load(spec, tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(spec))
    return load_campus(path)


ENTRIES = {
    "build_campus": lambda s, d: build_campus(s),
    "build_campus, unknown reader": lambda s, d: build_campus(s, reader="services.new"),
    "load_campus": _load,
    "check_campus": lambda s, d: cs.check_campus(s),
    "prepare_campus": lambda s, d: cs.prepare_campus(d / "run", s, d / "none.nc"),
    "_run_campus_spec": lambda s, d: cs._run_campus_spec(stored_run(d / "r", s)),
    "load_run_campus": lambda s, d: cs.load_run_campus(stored_run(d / "r", s)),
    "aggregate": lambda s, d: aggregate(s),
    "freeze": lambda s, d: freeze(s, {}),
    "freeze, detailed only": lambda s, d: freeze(s, {}, aggregated=False),
    "ranking": lambda s, d: ranking._downstream(s),
}


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize(
    "spec, named",
    [(two_bars(), "switches"), (interlocks_only(), "interlocks")],
    ids=["switches", "interlocks"],
)
def test_every_entry_refuses_a_campus_with_switches_by_name(
    tmp_path, entry, spec, named
):
    with pytest.raises(ContractError, match=f"{named} are not supported here yet"):
        ENTRIES[entry](spec, tmp_path)
    assert not (tmp_path / "run").exists()


def test_both_blocks_are_named():
    spec = two_bars()
    spec["campus"]["interlocks"] = interlocks_only()["campus"]["interlocks"]
    with pytest.raises(
        ContractError, match="switches and interlocks are not supported"
    ):
        build_campus(spec)


@pytest.mark.parametrize("select", [select_assets, select_assets_milp])
def test_the_investment_choice_refuses_switches(select):
    hourly = pd.DataFrame(
        {
            "period": [2030],
            "hour": [0],
            "unit_id": ["DC_LOAD"],
            "p_mw": [-50.0],
            "status": [1],
        }
    )
    kinds = (
        "transformers",
        "cables",
        "capacitor_banks",
        "shunt_reactors",
        "statcoms",
        "switchgear",
    )
    with pytest.raises(ContractError, match="switches are not supported here yet"):
        select(
            two_bars(),
            hourly,
            pd.DataFrame({"period": [2030], "hour": [0]}),
            {k: [] for k in kinds},
            None,
            "eu_rfg_dcc_ce",
        )


@pytest.mark.parametrize("empty", [None, {}])
def test_an_empty_block_counts_as_no_switches(empty):
    spec = campus_spec()
    spec["campus"].update(switches=empty, interlocks=empty)
    campus = build_campus(spec)
    assert campus.switches == {} and campus.interlocks == {}
    assert campus.net.switch.empty


@pytest.mark.parametrize("bad", [5, ["BC-20"], "BC-20"])
def test_a_block_that_is_not_a_mapping_is_refused_for_every_reader(bad):
    spec = campus_spec()
    spec["campus"]["switches"] = bad
    with pytest.raises(ContractError, match="switches"):
        build_campus(spec)
    with pytest.raises(ContractError, match="switches must be a mapping"):
        build_campus(spec, reader=READER)


@pytest.mark.parametrize("spec", [None, [], {}, {"campus": None}, {"campus": []}])
def test_the_gate_leaves_a_file_that_is_no_campus_to_its_reader(spec):
    S.refuse_switches(spec, "any")


# --------------------------------------------------------------------------
# who may read a campus, and who reads its transformers or cables (S4)

GATE = "calls the gate, itself or through build_campus"
BUILT = "takes a net or a built campus; the gate refuses to build one with switches"
GRID = "reads the grid's model or a results file, never a campus file"
DRAFT = "writes a campus file and reads none"
LIBRARY = "names the kinds of the equipment library"

HOW = {
    "gridspine/drivers/campus_study.py": GATE,
    "gridspine/handoff/dgs_writer.py": BUILT,
    "gridspine/handoff/dyr_writer.py": BUILT,
    "gridspine/handoff/emt_network.py": BUILT,
    "gridspine/handoff/emt_workbook.py": BUILT,
    "gridspine/handoff/raw_writer.py": BUILT,
    "gridspine/handoff/seq_writer.py": BUILT,
    "gridspine/ingest/aggregate.py": GATE,
    "gridspine/ingest/campus.py": GATE,
    "gridspine/ingest/contingency_list.py": BUILT,
    "gridspine/ingest/dgs_import.py": GRID,
    "gridspine/ingest/excel_import.py": GRID,
    "gridspine/ingest/excel_layout.py": GRID,
    "gridspine/ingest/plexos_import.py": GRID,
    "gridspine/ingest/psse_dyr_parse.py": GRID,
    "gridspine/ingest/psse_import.py": GRID,
    "gridspine/producers/campus.py": DRAFT,
    "gridspine/producers/pypsa_nodal.py": GRID,
    "gridspine/ranking/campus.py": GATE,
    "gridspine/readback/results.py": GRID,
    "gridspine/static/cable_r.py": BUILT,
    "gridspine/static/campus_compliance.py": BUILT,
    "gridspine/static/campus_flow.py": BUILT,
    "gridspine/static/campus_invest.py": GATE,
    "gridspine/static/campus_milp.py": GATE,
    "gridspine/static/campus_ratings.py": BUILT,
    "gridspine/static/campus_reactive.py": BUILT,
    "gridspine/static/campus_taps.py": BUILT,
    "gridspine/static/contingency.py": BUILT,
    "gridspine/static/contingency_set.py": BUILT,
    "gridspine/static/harmonic_scan.py": BUILT,
    "gridspine/static/island_flow.py": BUILT,
    "gridspine/static/island_hours.py": BUILT,
    "gridspine/static/island_sc.py": BUILT,
    "gridspine/static/island_sc_seq.py": BUILT,
    "gridspine/static/loadflow.py": BUILT,
    "gridspine/static/lodf.py": BUILT,
    "gridspine/static/planning_criteria.py": BUILT,
    "gridspine/static/series_caps.py": BUILT,
    "gridspine/static/shortcircuit.py": BUILT,
    "gridspine/static/strength_outages.py": BUILT,
    "gridspine/templates/campus_assets.py": LIBRARY,
    "pypsa-gui/backend/harness/edit_card_campus.py": LIBRARY,
    "pypsa-gui/backend/services/equipment_schedule.py": GATE,
}


def _modules(folder):
    for path in sorted((ROOT / folder).rglob("*.py")):
        if "tests" not in path.parts and not path.name.startswith("test_"):
            yield path.relative_to(ROOT).as_posix(), ast.parse(path.read_text())


def _reads_branches(tree, words, attributes):
    return any(
        (isinstance(n, ast.Attribute) and n.attr in attributes)
        or (
            isinstance(n, ast.Constant)
            and isinstance(n.value, str)
            and n.value in words
        )
        for n in ast.walk(tree)
    )


def _calls(tree, *names):
    return [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and getattr(n.func, "id", getattr(n.func, "attr", None)) in names
    ]


def test_every_module_that_reads_transformers_or_cables_is_in_the_table():
    words = {"trafo", "line", "transformers", "cables"}
    found = {
        m
        for m, tree in _modules("gridspine")
        if _reads_branches(tree, words, {"trafo", "line"})
    }
    # in the backend "line" and "transformers" are the project's own words
    found |= {
        m
        for m, tree in _modules("pypsa-gui/backend")
        if _reads_branches(tree, {"trafo", "cables"}, {"trafo"})
    }
    assert found == set(HOW)


def test_the_table_says_what_the_modules_do():
    gate = ("refuse_switches", "build_campus", "load_campus")
    for module, how in HOW.items():
        calls = bool(_calls(ast.parse((ROOT / module).read_text()), *gate))
        assert calls == (how == GATE), module


def test_only_a_module_on_the_list_names_itself_as_a_reader():
    for folder in ("gridspine", "pypsa-gui/backend"):
        for module, tree in _modules(folder):
            for call in _calls(tree, "build_campus"):
                if len(call.args) + len(call.keywords) == 1:
                    continue
                (reader,) = [*call.args[1:], *(k.value for k in call.keywords)]
                assert isinstance(reader, ast.Name) and reader.id == "__name__", module
                name = module.removeprefix("pypsa-gui/backend/")
                assert name[:-3].replace("/", ".") in S.SWITCH_READERS, module


def test_every_module_on_the_list_exists():
    assert S.SWITCH_READERS == {READER}
    assert all((ROOT / f"{r.replace('.', '/')}.py").is_file() for r in S.SWITCH_READERS)


def test_the_study_reads_the_campus_of_a_run_in_one_place():
    tree = ast.parse(Path(cs.__file__).read_text())
    readers = [
        f.name
        for f in ast.walk(tree)
        if isinstance(f, ast.FunctionDef)
        and any("CAMPUS_YAML" in ast.unparse(c) for c in _calls(f, "_require"))
    ]
    assert readers == ["_run_campus_spec"]


# --------------------------------------------------------------------------
# the net


def _solved(net):
    pp.runpp(net, tolerance_mva=1e-10)
    return net.res_bus.set_index(net.bus["name"])[["vm_pu", "va_degree"]]


def _campus(spec):
    return build_campus(spec, reader=READER)


@pytest.mark.parametrize("position", ["open", "closed"])
def test_a_coupler_is_one_bus_switch_in_its_normal_position(position):
    net = _campus(two_bars(normal_position=position)).net
    (row,) = net.switch.to_dict("records")
    names = net.bus["name"]
    assert (row["name"], row["et"], bool(row["closed"])) == (
        "BC-20",
        "b",
        position == "closed",
    )
    assert (names[row["bus"]], names[row["element"]]) == ("MV1", "MV3")

    by_hand = _campus({"campus": {**two_bars()["campus"], "switches": {}}}).net
    a, b = (names.index[names == n][0] for n in ("MV1", "MV3"))
    if position == "closed":
        pp.create_switch(by_hand, a, b, et="b", closed=True)
    got = _solved(net)
    assert_frame_equal(got, _solved(by_hand), check_exact=False, atol=1e-10)
    same = abs(got.loc["MV1", "vm_pu"] - got.loc["MV3", "vm_pu"]) < 1e-12
    assert same == (position == "closed")


@pytest.mark.parametrize(
    "position, closed",
    [("MV2", [True, False]), ("MV3", [False, True]), ("open", [False] * 2)],
)
def test_a_transfer_switch_is_two_contacts_and_never_closes_both(position, closed):
    net = _campus(transfer_campus(position)).net
    contacts = net.switch[net.switch["name"] != "BC-20"]
    assert list(contacts["name"]) == ["TS-123456789~1", "TS-123456789~2"]
    assert list(contacts["closed"]) == closed
    names = net.bus["name"]
    assert [
        (names[b], names[e]) for b, e in zip(contacts["bus"], contacts["element"])
    ] == [
        ("MV2", "MV4"),
        ("MV3", "MV4"),
    ]


def test_a_bus_that_only_an_open_switch_reaches_builds():
    campus = _campus(transfer_campus("open"))
    assert pp.topology.unsupplied_buses(campus.net) == {
        campus.net.bus.index[campus.net.bus["name"] == "MV4"][0]
    }


def test_a_bus_that_no_position_reaches_is_refused():
    spec = two_bars()
    spec["campus"]["buses"]["MV9"] = {"vn_kv": 20.0}
    with pytest.raises(ContractError, match=r"\['MV9'\] are not connected to the PCC"):
        _campus(spec)


def test_the_switches_and_interlocks_are_on_the_campus_with_their_tagged_values():
    spec = two_bars(i_rated_ka=t(2.0, "datasheet"))
    spec["campus"]["interlocks"] = {
        "IL": {"members": ["TR1", "TR2", "BC-20"], "max_closed": 2}
    }
    campus = _campus(spec)
    assert campus.switches["BC-20"]["i_rated_ka"]["value"] == 2.0
    assert campus.interlocks == {
        "IL": {"members": ("TR1", "TR2", "BC-20"), "max_closed": 2}
    }
    assert campus.branches == {"TR1", "TR2", "CB1"}
    params = campus.params[campus.params["element"] == "BC-20"].set_index("param")
    assert params.loc["i_rated_ka", ["value", "source"]].tolist() == [2.0, "datasheet"]
    assert params.loc["switching_time_s", ["value", "source"]].tolist() == [
        0.1,
        "assumed",
    ]
    # a missing rating or test interval is missing, not a value
    assert set(params.index) == {"i_rated_ka", *S.LIBRARY}
    assert S.allowed_positions(campus, out=["TR2"])[1] == ({"BC-20": "closed"}, 1)


def test_a_switch_may_not_take_the_name_of_a_unit_or_cable():
    for taken in ("DC_LOAD", "CB1"):
        spec = two_bars()
        spec["campus"]["switches"] = {taken: coupler()}
        with pytest.raises(ContractError, match="already used by another element"):
            _campus(spec)


# --------------------------------------------------------------------------
# another position


def test_with_position_gives_the_net_built_in_that_position_and_keeps_the_campus():
    campus = _campus(two_bars())
    closed = with_position(campus, {"BC-20": "closed"})
    built = _campus(two_bars(normal_position="closed"))
    assert_frame_equal(closed.net.switch, built.net.switch)
    assert_frame_equal(_solved(closed.net), _solved(built.net))
    assert list(campus.net.switch["closed"]) == [False]
    assert closed.switches is campus.switches and closed.name == campus.name
    back = with_position(closed, {"BC-20": "open"})
    assert list(back.net.switch["closed"]) == [False]
    assert list(closed.net.switch["closed"]) == [True]


def test_with_position_moves_a_transfer_switch_and_leaves_the_others():
    campus = _campus(transfer_campus("MV2"))
    moved = with_position(campus, {"BC-20": "closed", "TS-123456789": "MV3"})
    assert dict(zip(moved.net.switch["name"], moved.net.switch["closed"])) == {
        "BC-20": True,
        "TS-123456789~1": False,
        "TS-123456789~2": True,
    }
    assert moved.net.switch["closed"].dtype == bool


def test_with_position_refuses_what_an_interlock_forbids_unless_a_member_is_out():
    spec = two_bars()
    spec["campus"]["interlocks"] = {
        "IL": {"members": ["TR1", "TR2", "BC-20"], "max_closed": 2}
    }
    campus = _campus(spec)
    with pytest.raises(
        ContractError, match="TEST_HUB: an interlock forbids this position"
    ):
        with_position(campus, {"BC-20": "closed"})
    assert list(
        with_position(campus, {"BC-20": "closed"}, out=["TR2"]).net.switch["closed"]
    ) == [True]


def test_a_switch_that_is_out_cannot_be_closed():
    campus = _campus(two_bars())
    with pytest.raises(ContractError, match="BC-20 is out and cannot be closed"):
        with_position(campus, {"BC-20": "closed"}, out=["BC-20"])
    with_position(campus, {"BC-20": "open"}, out=["BC-20"])


def test_a_position_must_name_every_switch():
    with pytest.raises(ContractError, match="names every switch and nothing else"):
        with_position(_campus(transfer_campus()), {"BC-20": "open"})


# --------------------------------------------------------------------------
# how a load and a battery take an interruption (S8)


def _unit(name, **fields):
    spec = campus_spec()
    spec["campus"]["units"][name].update(fields)
    return spec


def test_the_interruption_fields_are_kept_with_their_source_and_none_is_filled_in():
    assert build_campus(campus_spec()).load_interruption == {
        "DC_LOAD": {"ride_through_s": None, "restart_time_h": None},
        "BESS1": {"takes_over_without_gap": False},
    }
    spec = _unit("DC_LOAD", ride_through_s=t(0.02, "datasheet"), restart_time_h=t(0.0))
    campus = build_campus(spec)
    got = campus.load_interruption["DC_LOAD"]
    assert (got["ride_through_s"]["value"], got["ride_through_s"]["source"]) == (
        0.02,
        "datasheet",
    )
    assert got["restart_time_h"]["value"] == 0.0
    rows = campus.params[
        campus.params["param"].isin(["ride_through_s", "restart_time_h"])
    ]
    assert rows.values.tolist() == [
        ["DC_LOAD", "ride_through_s", 0.02, "datasheet"],
        ["DC_LOAD", "restart_time_h", 0.0, "assumed"],
    ]


@pytest.mark.parametrize(
    "field, value, match",
    [
        ("ride_through_s", 0.02, "ride_through_s"),
        ("ride_through_s", t(-1.0), "ride_through_s"),
        ("ride_through_s", t(86_401.0), "ride_through_s"),
        ("restart_time_h", t(float("nan")), "restart_time_h"),
        ("restart_time_h", t(8_761.0), "restart_time_h"),
        ("restart_time_h", t(1.0, "guess"), "unknown source"),
        ("takes_over_without_gap", True, "takes_over_without_gap"),
    ],
)
def test_a_wrong_interruption_field_of_a_load_is_refused_by_name(field, value, match):
    with pytest.raises(ContractError, match=match) as exc:
        build_campus(_unit("DC_LOAD", **{field: value}))
    assert "DC_LOAD" in str(exc.value)


@pytest.mark.parametrize("value", [86_400.0, 0.0])
def test_the_longest_and_the_shortest_ride_through_are_accepted(value):
    got = build_campus(_unit("DC_LOAD", ride_through_s=t(value))).load_interruption
    assert got["DC_LOAD"]["ride_through_s"]["value"] == value


def test_only_a_grid_forming_battery_takes_over_without_a_gap():
    forming = _unit("BESS1", takes_over_without_gap=True, island=gfm_bess())
    assert build_campus(forming).load_interruption["BESS1"] == {
        "takes_over_without_gap": True
    }
    for spec in (
        _unit("BESS1", takes_over_without_gap=True),
        _unit("BESS1", takes_over_without_gap=True, island=pv_qu()),
    ):
        with pytest.raises(
            ContractError, match="only a battery with grid-forming control"
        ):
            build_campus(spec)
    build_campus(_unit("BESS1", takes_over_without_gap=False))


def test_a_battery_that_takes_over_says_true_or_false():
    with pytest.raises(
        ContractError, match="BESS1.takes_over_without_gap must be true or false"
    ):
        build_campus(_unit("BESS1", takes_over_without_gap="yes", island=gfm_bess()))


@pytest.mark.parametrize("unit", ["PV1", "GEN1"])
@pytest.mark.parametrize("field", ["ride_through_s", "takes_over_without_gap"])
def test_no_other_unit_has_an_interruption_field(unit, field):
    with pytest.raises(ContractError, match=field):
        build_campus(
            _unit(unit, **{field: True}, island=genset() if unit == "GEN1" else pv_qu())
        )


# --------------------------------------------------------------------------
# nothing changes without switches


def test_the_switches_add_only_their_own_rows_to_a_campus():
    with_switch = _campus(two_bars())
    spec = copy.deepcopy(two_bars())
    del spec["campus"]["switches"]
    without = build_campus(spec)
    assert without.net.switch.empty and without.switches == {}
    kept = with_switch.params[with_switch.params["element"] != "BC-20"]
    assert_frame_equal(kept.reset_index(drop=True), without.params)
    for table in without.net.keys():
        frame = without.net[table]
        if isinstance(frame, pd.DataFrame) and table != "switch":
            assert_frame_equal(with_switch.net[table], frame, obj=table)


def test_the_file_keys_are_the_ones_the_checks_read():
    assert set(S.BLOCKS) <= ingest._TOP
