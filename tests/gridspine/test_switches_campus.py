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
import itertools
import random
import time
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
from gridspine.schema import switches as S
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_invest import select_assets
from gridspine.static.campus_milp import select_assets_milp
from gridspine.static.switches import with_position
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_island_schema import genset, gfm_bess, pv_qu, requirements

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


def beside(spec, *blocks):
    """``spec`` with ``blocks`` one level up, beside ``campus``."""
    spec = copy.deepcopy(spec)
    for key in blocks:
        spec[key] = spec["campus"].pop(key)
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
    "_run_campus_spec": lambda s, d: cs._run_campus_spec(stored_run(d / "r", s)),
    "load_run_campus": lambda s, d: cs.load_run_campus(stored_run(d / "r", s)),
    "aggregate": lambda s, d: aggregate(s),
    "freeze": lambda s, d: freeze(s, {}),
    "freeze, detailed only": lambda s, d: freeze(s, {}, aggregated=False),
}


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize(
    "spec",
    [
        two_bars(),
        interlocks_only(),
        beside(two_bars(), "switches"),
        beside(interlocks_only(), "interlocks"),
    ],
    ids=["switches", "interlocks", "switches beside", "interlocks beside"],
)
def test_every_closed_entry_refuses_a_campus_with_switches(tmp_path, entry, spec):
    with pytest.raises(ContractError) as exc:
        ENTRIES[entry](spec, tmp_path)
    assert str(exc.value) == S.NOT_CALCULATED


def on_an_island(where):
    spec = two_bars()
    if where == "unit":
        spec["campus"]["units"]["BESS1"]["island"] = gfm_bess()
    else:
        spec["campus"]["island"] = requirements() | {"genset_redundancy_n": t(0)}
    return spec


SAVE = {
    "check_campus": lambda s, d: cs.check_campus(s),
    "prepare_campus": lambda s, d: cs.prepare_campus(d / "run", s, d / "none.nc"),
}


@pytest.mark.parametrize("entry", SAVE)
@pytest.mark.parametrize("where", ["unit", "requirements"])
def test_the_save_and_the_run_refuse_switches_beside_island_data(
    tmp_path, entry, where
):
    spec = on_an_island(where)
    with pytest.raises(ContractError, match="^Switches together with island"):
        SAVE[entry](spec, tmp_path)
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("entry", SAVE)
def test_the_save_and_the_run_refuse_a_block_beside_the_campus(tmp_path, entry):
    with pytest.raises(ContractError, match="stand beside “campus”"):
        SAVE[entry](beside(two_bars(), "switches"), tmp_path)


def test_a_campus_with_switches_can_be_saved():
    cs.check_campus(two_bars())


def both_blocks():
    spec = two_bars()
    spec["campus"]["interlocks"] = interlocks_only()["campus"]["interlocks"]
    return spec


@pytest.mark.parametrize("up", [("switches",), ("interlocks",), S.BLOCKS])
def test_a_block_beside_the_campus_is_refused_for_a_listed_reader_too(up):
    named = " and ".join(up)
    with pytest.raises(ContractError) as exc:
        build_campus(beside(both_blocks(), *up), reader=READER)
    assert str(exc.value) == (
        f"Campus file: {named} stand beside “campus”, where no study reads them. "
        "Move them under “campus”, or take them out of the file."
    )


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
    with pytest.raises(ContractError, match=S.NOT_CALCULATED):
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
    spec.update(switches=empty, interlocks=empty)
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
FEEDERS = "counts a bus's feeders; its callers refuse switches or say that their bays are not counted"
OWN_DRAFT = (
    "reads only the campus it has drafted itself, and a draft writes no switches"
)
NOT_COSTED = "names what the purchase table leaves out; its caller, the investment, has built the campus through the gate"
KNOWS = "knows switches and takes them into account"
LIBRARY = "names the kinds of the equipment library"
TEXT = "names a line of a text file, never a cable or an overhead line"
RESULT = "names a result table, a class of the project or a check, never the campus file's block"
NETWORK = "names a table of the project's PyPSA network, never the campus file's block"

HOW = {
    "gridspine/drivers/campus_study.py": GATE,
    "gridspine/handoff/dgs_writer.py": BUILT,
    "gridspine/handoff/dyr_writer.py": BUILT,
    "gridspine/handoff/emt_network.py": BUILT,
    "gridspine/handoff/emt_workbook.py": BUILT,
    "gridspine/handoff/psse_system_cases.py": BUILT,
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
    "gridspine/schema/refusal.py": TEXT,
    "gridspine/static/branch_years.py": BUILT,
    "gridspine/static/cable_r.py": BUILT,
    "gridspine/static/campus_bays.py": FEEDERS,
    "gridspine/static/campus_compliance.py": BUILT,
    "gridspine/static/campus_flow.py": BUILT,
    "gridspine/static/campus_hours.py": RESULT,
    "gridspine/static/campus_invest.py": GATE,
    "gridspine/static/campus_joint.py": GATE,
    "gridspine/static/campus_load_pf.py": GATE,
    "gridspine/static/campus_milp.py": GATE,
    "gridspine/static/campus_not_costed.py": NOT_COSTED,
    "gridspine/static/campus_ratings.py": BUILT,
    "gridspine/static/campus_sc.py": KNOWS,
    "gridspine/static/campus_standing.py": FEEDERS,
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
    "gridspine/static/separation.py": BUILT,
    "gridspine/static/series_caps.py": BUILT,
    "gridspine/static/shortcircuit.py": BUILT,
    "gridspine/static/strength_outages.py": BUILT,
    "gridspine/static/switches.py": BUILT,
    "gridspine/templates/campus_assets.py": LIBRARY,
    "pypsa-gui/backend/harness/edit_card.py": RESULT,
    "pypsa-gui/backend/harness/edit_card_campus.py": LIBRARY,
    "pypsa-gui/backend/services/campus_electrical_service.py": GATE,
    "pypsa-gui/backend/services/equipment_schedule.py": GATE,
    "pypsa-gui/backend/services/integrated_design/engine.py": RESULT,
    "pypsa-gui/backend/services/integrated_design/grid_checks.py": OWN_DRAFT,
    # the sizes of the network's branches; of the campus file it only asks whether there is one
    "pypsa-gui/backend/services/integrated_design/take.py": NETWORK,
    "pypsa-gui/backend/services/results_workbook/views_grid.py": RESULT,
    "pypsa-gui/backend/services/run_gates.py": RESULT,
    "pypsa-gui/backend/services/study_chain/feedback_template.py": GRID,
    "pypsa-gui/backend/services/study_chain/study_record.py": GRID,
}


def _modules(folder, *words):
    """The modules of ``folder`` that hold one of ``words`` (all without any), parsed."""
    for path in sorted((ROOT / folder).rglob("*.py")):
        if "tests" not in path.parts and not path.name.startswith("test_"):
            text = path.read_text()
            if not words or any(w in text for w in words):
                yield path.relative_to(ROOT).as_posix(), ast.parse(text)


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


#: The functions that take the transformers or cables from a campus description,
#: not from a net. Each must be reached only behind the gate; a new one is
#: added here after that is checked.
RAW = {
    "gridspine/drivers/campus_study.py": {
        "_compliance_not_judged",
        "_run_campus_spec",  # behind its own gate
        "invest_campus",
        "rate_campus",
        "size_campus",
        "split_buses",  # the ends of links, for their bays
    },
    "gridspine/handoff/emt_workbook.py": {"workbook"},  # names of its sheets
    "gridspine/ingest/aggregate.py": {
        "_collector",
        "_plan",
        "_tree",
        "_unit_transformer",
        "aggregate",
    },
    "gridspine/ingest/campus.py": {"build_campus"},
    "gridspine/ranking/campus.py": {"_downstream"},
    "gridspine/static/campus_invest.py": {
        "_add_candidates",
        "_apply",
        "_cable_candidates",
        "_cable_need",
        "_investment",
        "_needs",
        "_taken",
        "_trafo_candidates",
        "drawn_as",  # their names only, switched on or off
        "select_assets",
    },
    "gridspine/static/campus_ratings.py": {
        "assumptions_table",
        "choose_cable",
    },  # library
    # the name of a result table; and a draft made now, which writes no switches
    "pypsa-gui/backend/services/campus_electrical_service.py": {
        "_links_reason",  # rows of a result table
        "_loses_power",  # the lines and transformers of the project's PyPSA network
        "_read_site_values",
        "_run_results",
        "start_milp_job",  # "cables" is the name of an argument: the usable current
    },
    "pypsa-gui/backend/services/equipment_schedule.py": {
        "_compensation_bus",
        "_transformers",
    },
}


def _raw_readers(tree):
    """The outermost functions that name a campus file's transformers or cables."""
    parts = [f for f in tree.body if isinstance(f, ast.FunctionDef | ast.ClassDef)]
    return {
        f.name for f in parts if _reads_branches(f, {"transformers", "cables"}, set())
    }


#: What a backend module that has to do with the campus study names.
CAMPUS_WORDS = (
    "import campus_electrical_service",
    "campus_electrical_service import",
    "import campus_study",
    "campus_study import",
)


def test_every_module_that_reads_transformers_or_cables_is_in_the_table():
    words = {"trafo", "line", "transformers", "cables"}
    found = {
        m
        for m, tree in _modules("gridspine")
        if _reads_branches(tree, words, {"trafo", "line"})
    }
    # "line" is the project's own word in the backend
    found |= {
        m
        for m, tree in _modules("pypsa-gui/backend", *CAMPUS_WORDS)
        if _reads_branches(tree, words - {"line"}, {"trafo"})
    }
    assert found == set(HOW)


def test_the_table_says_what_the_modules_do():
    gate = ("refuse_switches", "build_campus", "load_campus")
    for module, how in HOW.items():
        calls = bool(_calls(ast.parse((ROOT / module).read_text()), *gate))
        assert calls == (how == GATE), module


def test_every_function_that_reads_them_from_a_campus_file_is_listed():
    found = {}
    for module, how in HOW.items():
        if how in (GATE, BUILT):
            names = _raw_readers(ast.parse((ROOT / module).read_text()))
            if names:
                found[module] = names
    assert found == RAW


def _wrong_readers(module, tree):
    """
    The ``build_campus`` calls that name a reader other than their own listed
    module, and the ``refuse_switches`` calls that name another than their own.
    """
    name = module.removeprefix("pypsa-gui/backend/")[:-3].replace("/", ".")
    # the campus study hands on the name of the study that asks (test_switches_study.py checks who does)
    study = module == "gridspine/drivers/campus_study.py"
    wrong = []
    own_name = {  # a study that names itself
        id(call): f"_reader({f.name})"
        for f in ast.walk(tree)
        if study and isinstance(f, ast.FunctionDef)
        for call in _calls(f, "build_campus")
    }
    for call in _calls(tree, "build_campus"):
        given = [*call.args[1:], *(k.value for k in call.keywords if k.arg != "spec")]
        own = [isinstance(r, ast.Name) and r.id == "__name__" for r in given]
        asked = study and [ast.unparse(r) for r in given] in (
            ["_reader(study) if study else None"],
            [own_name[id(call)]],
        )
        if given and not asked and not (all(own) and name in S.SWITCH_READERS):
            wrong.append(ast.unparse(call))
    for call in _calls(tree, "refuse_switches"):
        given = [ast.unparse(a) for a in call.args[1:]]
        given += [ast.unparse(k.value) for k in call.keywords if k.arg != "spec"]
        # build_campus hands on the reader its own callers name, checked above
        handed_on = module == "gridspine/ingest/campus.py" and given == ["reader"]
        asked = study and given == ["_reader(study) if study else __name__"]
        if given != ["__name__"] and not handed_on and not asked:
            wrong.append(ast.unparse(call))
    return wrong


def test_only_a_module_on_the_list_names_itself_as_a_reader():
    for folder in ("gridspine", "pypsa-gui/backend"):
        for module, tree in _modules(folder, "build_campus", "refuse_switches"):
            assert _wrong_readers(module, tree) == [], module


@pytest.mark.parametrize(
    "module, call, ok",
    [
        ("gridspine/static/switches.py", "build_campus(s, reader=__name__)", True),
        ("gridspine/static/campus_sc.py", "build_campus(s)", True),
        ("gridspine/static/campus_sc.py", "build_campus(s, reader=__name__)", False),
        (
            "gridspine/static/campus_sc.py",
            "ic.build_campus(s, 'gridspine.static.switches')",
            False,
        ),
        ("gridspine/static/switches.py", "build_campus(s, **kw)", False),
        ("gridspine/static/campus_sc.py", "S.refuse_switches(s, __name__)", True),
        ("gridspine/static/campus_sc.py", "refuse_switches(s, reader=__name__)", True),
        (
            "gridspine/static/campus_sc.py",
            "refuse_switches(s, 'gridspine.static.switches')",
            False,
        ),
        ("gridspine/static/campus_sc.py", "refuse_switches(s, reader)", False),
        ("gridspine/static/campus_sc.py", "refuse_switches(s, **kw)", False),
        ("gridspine/ingest/campus.py", "refuse_switches(spec, reader)", True),
        ("gridspine/ingest/campus.py", "refuse_switches(spec, READER)", False),
        (
            "gridspine/drivers/campus_study.py",
            "def a(s): build_campus(s, _reader(a))",
            True,
        ),
        (
            "gridspine/drivers/campus_study.py",
            "def a(s): build_campus(s, _reader(b))",
            False,
        ),
    ],
)
def test_the_check_of_the_readers_finds_a_borrowed_name(module, call, ok):
    assert (_wrong_readers(module, ast.parse(call)) == []) == ok


def test_every_module_on_the_list_exists():
    studies = {
        f"{cs.__name__}.{f}"
        for f in (
            "check_campus",
            "prepare_campus",
            "rank_campus",
            "size_campus",
            "rate_campus",
            "run_unstated",
            "counted_unbuilt",
        )
    }
    assert S.SWITCH_READERS == {READER, "gridspine.ranking.campus"} | studies
    assert all(
        (ROOT / f"{r.replace('.', '/')}.py").is_file()
        for r in S.SWITCH_READERS - studies
    )
    assert all(callable(getattr(cs, r.rpartition(".")[2])) for r in studies)


def test_the_study_reads_the_campus_of_a_run_in_one_place():
    tree = ast.parse(Path(cs.__file__).read_text())
    users = {
        f.name
        for f in ast.walk(tree)
        if isinstance(f, ast.FunctionDef)
        and any(isinstance(n, ast.Name) and n.id == "CAMPUS_YAML" for n in ast.walk(f))
    }
    assert users == {"prepare_campus", "_run_campus_spec"}  # the first one writes it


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


def with_bars(switches, interlocks=None, bars=("MV5", "MV6")):
    spec = two_bars()
    c = spec["campus"]
    c["buses"].update({b: {"vn_kv": 20.0} for b in bars})
    c["switches"].update(switches)
    c["interlocks"] = interlocks
    return spec


def chain():
    """MV1 to MV5 to MV6, by two ties."""
    ties = (("T-5", "MV1", "MV5"), ("T-6", "MV5", "MV6"))
    return {n: coupler(kind="tie", from_bus=a, to_bus=b) for n, a, b in ties}


def changeover(load, *sources):
    return {
        "kind": "transfer_switch",
        "load_bus": load,
        "source_buses": list(sources),
        "normal_position": sources[0],
    }


def test_a_transfer_switch_does_not_feed_one_source_bus_from_the_other():
    spec = with_bars({"TS": changeover("MV6", "MV2", "MV5")})
    with pytest.raises(ContractError, match=r"\['MV5'\] .* in any position"):
        _campus(spec)
    # a second way to MV5 makes it a source
    spec["campus"]["switches"]["T-5"] = chain()["T-5"]
    _campus(spec)


def test_a_bus_that_the_interlocks_never_let_through_is_refused():
    lock = {"IL": {"members": ["T-5", "T-6"], "max_closed": 1}}
    with pytest.raises(ContractError, match=r"\['MV6'\] .* in any position"):
        _campus(with_bars(chain(), lock))
    _campus(with_bars(chain()))
    # the way round the first tie leaves only one of the two closed
    more = {**chain(), "T-7": coupler(kind="tie", from_bus="MV3", to_bus="MV5")}
    _campus(with_bars(more, lock))


def test_a_way_counts_the_transformers_and_cables_on_it_and_none_beside_it():
    # MV5 hangs behind TR1, CB1 and T-5; TR2 may be out, so it does not count
    ties = {"T-5": coupler(kind="tie", from_bus="MV2", to_bus="MV5")}
    on_it = {"IL": {"members": ["TR1", "CB1", "T-5"], "max_closed": 2}}
    beside = {"IL": {"members": ["TR1", "TR2", "T-5"], "max_closed": 2}}
    _campus(with_bars(ties, beside, bars=("MV5",)))
    # another way in leaves TR1 out: TR2 and BC-20
    _campus(with_bars(ties, on_it, bars=("MV5",)))
    del (spec := with_bars(ties, on_it, bars=("MV5",)))["campus"]["switches"]["BC-20"]
    with pytest.raises(ContractError, match=r"\['MV5'\] .* in any position"):
        _campus(spec)


def _fed_by_trying(switching, start, edges, buses):
    """The rule by brute force: some choice of closed elements feeds the bus."""
    fed = {start}
    branches = sorted({e[2] for e in edges} - set(switching.switches))
    for closed in itertools.product([True, False], repeat=len(branches)):
        out = [b for b, on in zip(branches, closed) if not on]
        for place in itertools.product(
            *map(S.positions_of, switching.switches.values())
        ):
            position = dict(zip(switching.switches, place))
            if not S.interlocks_hold(switching, position, out):
                continue
            live = [
                (a, b)
                for a, b, name, *at in edges
                if name not in out and (not at or position[name] == at[0])
            ]
            fed |= ingest._connected_from(start, live, buses)
    return sorted(set(buses) - fed)


def test_the_search_agrees_with_trying_every_position_on_random_campuses():
    rng, some = random.Random(7), 0
    buses = {f"B{i}": 20.0 for i in range(6)}
    for _ in range(150):
        edges = [(*rng.sample(sorted(buses), 2), n) for n in ("C1", "C2")]
        switches = {}
        for i in range(4):
            a, b, c = rng.sample(sorted(buses), 3)
            switches[f"S{i}"] = (
                {**changeover(a, b, c), "normal_position": "open"}
                if rng.random() < 0.5
                else coupler(from_bus=a, to_bus=b)
            )
        members = rng.sample(["C1", "C2", *switches], 4)
        locks = {"IL": {"members": members, "max_closed": 2}}
        switching = S.check_switching(
            switches,
            locks,
            buses=buses,
            branches=["C1", "C2"],
            others=[],
            campus_name="X",
        )
        edges += [
            (a, b, n, at)
            for n, row in switching.switches.items()
            for _, a, b, at in S.contacts(n, row)
        ]
        want = _fed_by_trying(switching, "B0", edges, buses)
        assert S.unfed_buses(switching, "B0", edges, buses) == want
        some += want != sorted(set(buses) - ingest._connected_from("B0", edges, buses))
    assert some > 5  # the positions matter, not only the connections


def test_a_search_that_is_too_long_is_refused_and_not_cut_short(monkeypatch):
    lock = {"IL": {"members": ["T-5", "T-6"], "max_closed": 1}}
    monkeypatch.setattr(S, "MAX_STEPS", 13)
    with pytest.raises(ContractError, match=r"\['MV6'\] .* in any position"):
        _campus(with_bars(chain(), lock))
    monkeypatch.setattr(S, "MAX_STEPS", 12)
    with pytest.raises(
        ContractError, match="too many ways through the switches of TEST_HUB"
    ):
        _campus(with_bars(chain(), lock))


def test_the_largest_file_is_searched_in_a_short_time():
    # 64 transfer switches over 12 buses, 32 interlocks and one bus nothing can feed
    names = [f"B{i}" for i in range(12)]
    rng = random.Random(1)
    buses = dict.fromkeys(["PCC", *names, "X", "Y"], 20.0)
    switches = {f"S{i}": changeover(*rng.sample(names, 3)) for i in range(63)}
    switches["LAST"] = changeover("Y", "B0", "X")
    for s in switches.values():
        s["normal_position"] = "open"
    locks = {
        f"L{i}": {"members": rng.sample(sorted(switches), 32), "max_closed": 6}
        for i in range(32)
    }
    switching = S.check_switching(
        switches, locks, buses=buses, branches=["C"], others=[], campus_name="BIG"
    )
    edges = [("PCC", "B0", "C")] + [
        (a, b, n, at)
        for n, row in switching.switches.items()
        for _, a, b, at in S.contacts(n, row)
    ]
    # with a supply for every bus it stops as soon as it has found them all
    supply = ("PCC", "X", "C2")
    assert S.unfed_buses(switching, "PCC", [*edges, supply], buses) == []
    start = time.process_time()
    with pytest.raises(ContractError, match="too many ways"):
        S.unfed_buses(switching, "PCC", edges, buses)
    alone = time.process_time() - start
    assert alone < 30
    # cables that nothing limits cost next to nothing, however many there are
    more = [("B0", "B1", f"P{i}") for i in range(20_000)]
    start = time.process_time()
    with pytest.raises(ContractError, match="too many ways"):
        S.unfed_buses(switching, "PCC", [*edges, *more], buses)
    assert time.process_time() - start < 2 * alone + 2


def test_the_ways_that_wait_count_too(monkeypatch):
    # few buses with many interlocked elements between them: a way opens many others
    buses = dict.fromkeys(["PCC", "B0", "B1", "X"], 20.0)
    switches = {f"S{i}": coupler(from_bus="B0", to_bus="B1") for i in range(64)}
    locks = {"L": {"members": sorted(switches)[:32], "max_closed": 16}}
    locks["M"] = {"members": sorted(switches)[32:], "max_closed": 16}
    switching = S.check_switching(
        switches, locks, buses=buses, branches=["C"], others=[], campus_name="BIG"
    )
    edges = [("PCC", "B0", "C")] + [
        (a, b, n, at)
        for n, r in switching.switches.items()
        for _, a, b, at in S.contacts(n, r)
    ]
    put = []

    class Queue(S.deque):
        def append(self, way):
            put.append(way)
            super().append(way)

    monkeypatch.setattr(S, "deque", Queue)
    monkeypatch.setattr(S, "MAX_STEPS", 1000)
    with pytest.raises(ContractError, match="too many ways"):
        S.unfed_buses(switching, "PCC", edges, buses)
    assert 0 < len(put) <= 1000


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
    assert set(params.index) == {
        "i_rated_ka",
        "switching_time_s",
        "failure_rate_per_year",
        "repair_time_h",
        "monitored_share",
    }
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
        "BESS1": {"takes_over_without_gap": None},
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
    # "no" stays apart from "not entered"
    said_no = build_campus(_unit("BESS1", takes_over_without_gap=False))
    assert said_no.load_interruption["BESS1"] == {"takes_over_without_gap": False}


@pytest.mark.parametrize("value", ["yes", None])
def test_a_battery_that_takes_over_says_true_or_false(value):
    with pytest.raises(
        ContractError, match="BESS1.takes_over_without_gap must be true or false"
    ):
        build_campus(_unit("BESS1", takes_over_without_gap=value, island=gfm_bess()))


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
