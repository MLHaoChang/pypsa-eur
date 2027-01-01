# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""What a run of the integrated design pins (P0): every input it reads that the network fingerprint leaves out, taken at
one moment, so an edit during or after the run never leaves its result current."""

import ast
import copy
import dataclasses
import hashlib
import importlib
import importlib.util
import json
import pathlib
import os
import shutil
import subprocess
import sys
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from project_templates import eh_templates
from routers import projects
from services import grid_code_setting, solve_capture, study_chain
from services.adequacy import ram_inputs
from services.adequacy.eh_columns import eh_columns_for
from services.integrated_design import inputs, store
from services.project_context import ProjectContext
from services.provenance_graph import runs
from tests import _year_base

MARKER = "eh_template.json"
#: The columns that only a reliability run reads, and the modules that turn outages into hours. Written out, so one that
#: is dropped from the code fails here.
OUTAGE_COLUMNS = (
    "outage_rate_value",
    "outage_rate_basis",
    "mttr_hours",
    "p_max_pu_includes_outages",
    "outage_range",
    "failures_per_year_good",
    "repair_hours_good",
    "failures_per_year_bad",
    "repair_hours_bad",
    "common_mode_rate",
    "common_mode_mttr_hours",
    "common_mode_basis",
    "physical_connection",
    "eh_role",
)
RULE_MODULES = {
    "services.carrier_kind",
    "services.adequacy.mc",
    "services.adequacy.copt",
    "services.adequacy.critical_feeders",
    "services.adequacy.critical_load",
    "services.adequacy.link_supply",
    "services.adequacy.connected",
    "services.adequacy.supply_reach",
    "services.adequacy.surplus",
    "services.adequacy.aside",
    "services.adequacy.lole_verdict",
    "services.adequacy.occurrence",
    "services.adequacy.rare_outages",
    "services.adequacy.plant_chain",
    "services.adequacy.joint_unit_failures",
    "services.adequacy.joint_ends",
    "services.adequacy.unit_sizes",
    "services.adequacy.one_unit",
    "services.adequacy.hub_parts",
    "services.adequacy.single_feeds",
    "services.adequacy.run_up",
    "services.adequacy.joint_unit_failures",
    "services.adequacy.start_failures",
    "services.adequacy.start_range",
    "services.adequacy.starts",
    "services.adequacy.joint_outages",
    "services.adequacy.assumed_ranges",
    "services.adequacy.enough_draws",
    "services.adequacy.range_certificate",
    "services.adequacy.range_text",
    "services.adequacy.common_cause",
    "services.adequacy.maintenance",
    "services.adequacy.eh_stages",
    "services.adequacy.mc_zonal",
    "services.adequacy.battery_relief",
    "services.adequacy.grid_connection",
    "services.adequacy.slack",
    "services.adequacy.energization",
    "services.adequacy.activity",
    "services.adequacy.metrics",
    "services.adequacy.demand",
    "services.adequacy.rbd",
    "services.adequacy.bop",
    "services.adequacy.archetypes",
    "services.adequacy.coupling",
    "services.solver.bess_roles",
    "services.solver.storage_inventory",
    "services.period_utils",
    "models.energy_hub",
}
#: What the engine imports and no digest holds, with why it changes no figure.
_OWN_STUDY = "the project's own study: its files, queue, page or export, which a design never uses"
_FOLDER = "names or opens the folder; the design's is private"
CHANGES_NO_FIGURE = {
    "harness.guards": {"fingerprint": "makes the digest itself"},
    "services.user_timeseries": {
        "averaged_load_note": "writes a note beside the figures; no figure reads it"
    },
    "routers.projects": {
        "_drop_unopened_staged_flow": _OWN_STUDY,
        "_solver_config_from_dict": "reads the stored settings, whose values are pinned",
        "saved_flow_only": _OWN_STUDY,
    },
    "routers.results": {"_results_run": _OWN_STUDY},
    "services.reports.chapters": {
        "fmt_money_short": "writes a sum of money into a sentence"
    },
    "services": {
        "atomic_io": "writes a file",
        "emt_playback": _OWN_STUDY,
        "grid_code_setting": "reads the grid code, which is pinned",
        "project_registry": _FOLDER,
        "saved_solve": "refuses a solve that no longer fits its project, and gives no figure",
        "solve_queue": _OWN_STUDY,
        "study_solve": _OWN_STUDY,
    },
    "services.adequacy.grid_readiness": {"SCENARIO_WORDS": "the words for a case"},
    "services.atomic_io": {"atomic_write_text": "writes a file"},
    "services.campus_served": {
        "serving_only_plant": "says who owns bought equipment; the grid checks buy none"
    },
    "services.dc_load_profile": {"META_KEY": "the name of an entry of the network"},
    "services.dispatch_status": {"dispatch_status": "whether a stored solve is there"},
    "services.equipment_schedule": {"RATINGS_LIBRARY_FILE": _OWN_STUDY},
    "services.grid_compliance": {"model_sets": _OWN_STUDY, "tracker": _OWN_STUDY},
    "services.grid_compliance.store": {"GridComplianceError": _OWN_STUDY},
    "services.gridspine_service": {
        "CAPACITY_EXPANSION": "the kind of a project",
        "kind_of": "the kind of a project",
        "years_read_otherwise": "says whether a stored run is out of date",
    },
    "services.integrated_design": {
        "inputs": "makes the pins themselves",
        "job": "the run around the calculation",
    },
    "services.network_crud": {
        "rederive_imported_parts": "the prices at another rate, for a solve without a fill, which no design runs"
    },
    "services.provenance_graph": {
        "Pin": _OWN_STUDY,
        "pin_broken": _OWN_STUDY,
        "pin_stale": _OWN_STUDY,
    },
    "services.provenance_graph.runs": {
        "SavedRun": "whether a solve still fits its project"
    },
    "services.pypsa_service": {"PyPSAService": "holds the open network and its locks"},
    "services.request_text": {
        "sendable": "of a study's result only the scope of its purchases, which no design reads"
    },
    "services.results.cost_breakdown": {"compute_cost_breakdown": _OWN_STUDY},
    "services.run_actions": {"_display_name": "writes a name in a sentence"},
    "services.solver.cut_origin": {
        "time_digest": "whether applied frequency cuts fit the time steps; a design is held to none"
    },
    "services.study.findings": {"copy_network": "copies a network"},
    "services.study_chain.record": {"PROVENANCES": "the kinds of a source"},
    "services.workflow_tools": {"solve_freshness": _OWN_STUDY},
    "models.schemas": {"FIRM_POWER_K_MAX": "the limit of a sizing setting"},
    "services.adequacy.dc_backup": {
        "critical_loads": "the electrical model's marks, for a sentence beside a figure"
    },
    "services.adequacy.eh_review": {"_fmt": "writes a number in a sentence"},
    "services.adequacy.island_config": {
        "ContractError": "the electrical model's file, for that sentence",
        "project_island": "the electrical model's file, for that sentence",
    },
    "services.adequacy.ram_exchange": {
        "RamExchangeError": "a refusal",
        "floor_row": "the reserve of a sizing run, which no design runs",
    },
    "services.adequacy.redundancy": {
        "_detach_solver_model": "frees the solver's memory before a copy"
    },
    "services.adequacy.scope_statements": {
        "quoted": "how a sentence lists names from the project",
        "scope_statements": "the sentences beside a figure on what it leaves out",
        "shown_name": "a name as a sentence can hold it",
        "with_rounding": "the sentence on the step the import is counted in",
    },
    "services.adequacy.worksheet": {"zero_reason": "the words beside a zero"},
    "services.asset_schema.settings": {
        "eh_custom_columns": "the names of the tag columns, whose values are pinned"
    },
    "services.process_products": {"bus_unit": "refuses a grid side not in MW"},
    "services.solver": {
        "firm_power": "a sizing setting, which no design runs",
        "held_reserves": "marks what a dispatch holds; a design's holds the reserves itself",
    },
    "services.solver.dc_curtailment": {"IT_LOAD": "the name of a load of the network"},
    "services.solver.held_reserves": {
        "said_of_run": "the sentence beside an answer on what the dispatch holds"
    },
    "services.solver.partial_dispatch": {
        "FINGERPRINTS": "the names of a solve's record of its project, which is no figure"
    },
    "services.solver.runtime": {"_safe_log": "writes to the log"},
    "services.solver_service": {
        "SolverConfig": "the settings, whose values are pinned",
        "_canonical_load_carrier_key": "passes on the one of services.solver.assumptions",
    },
    "services.solver.unsolved_hours": {
        "has_unsolved_hours": "refuses the study's hub cost, which a design doesn't read"
    },
    "services.study_chain": {"record": "names the run of a sizing setting"},
    "services.validation_service": {
        "validate_for_run": "refuses what the solve itself refuses, and gives no figure"
    },
}
TEMPLATES = (
    "eh_ammonia_staged",
    "eh_concentrator_staged",
    "eh_datacenter",
    "eh_datacenter_staged",
    "eh_h2_hub",
    "eh_h2_hub_staged",
    "eh_ipp_hybrid",
    "eh_microgrid",
    "eh_microgrid_staged",
)
#: A value for each kind of column, other than what a blank one says.
OTHER = {"bool": True, "number": 3.0, "float": 3.0, "int": 3}


def network():
    n = pypsa.Network()
    n.add("Bus", ["b0", "b1"])
    n.add("Generator", "g", bus="b0", p_nom=10.0)
    n.add("Link", "l", bus0="b0", bus1="b1", p_nom=10.0)
    n.add("Load", "d", bus="b1", p_set=5.0)
    n.add("Store", "s", bus="b0", e_nom=1.0)
    n.add("StorageUnit", "u", bus="b0", p_nom=1.0)
    return n


@pytest.fixture
def ctx(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / MARKER).write_text(json.dumps({"template": "x", "ledger": []}))
    return ProjectContext(network=network(), storage_dir=str(folder))


def folder(ctx):
    from pathlib import Path

    return Path(ctx.storage_dir)


def _columns():
    for name, component in (
        ("Generator", "generators"),
        ("Link", "links"),
        ("Bus", "buses"),
        ("Load", "loads"),
        ("Store", "stores"),
        ("StorageUnit", "storage_units"),
    ):
        own = OUTAGE_COLUMNS if name in ("Generator", "Link") else ()
        for col in dict.fromkeys((*own, *eh_columns_for(name))):
            yield component, col, OTHER.get(eh_columns_for(name).get(col), 0.25)


# ── the outage inputs ────────────────────────────────────────────────────────


@pytest.mark.parametrize("table, col, value", list(_columns()))
def test_each_outage_input_moves_the_digest(table, col, value):
    n = network()
    before = inputs.outage_inputs(n)
    df = getattr(n, table)
    df[col] = None
    df[col] = df[col].astype(object)
    # A blank column says what no column says.
    assert inputs.outage_inputs(n) == before
    df.at[df.index[0], col] = value
    first = inputs.outage_inputs(n)
    assert first != before
    df.at[df.index[0], col] = "other"
    assert inputs.outage_inputs(n) != first


def test_the_network_fingerprint_does_not_move_with_a_failure_rate(ctx):
    """Why the outage inputs are pinned at all. If this fails, the network fingerprint covers them."""
    before = runs.input_fingerprint(ctx)
    ctx.network.generators["outage_rate_value"] = 0.1
    ctx.network.generators["mttr_hours"] = 24.0
    assert before and runs.input_fingerprint(ctx) == before
    ctx.network.loads["p_set"] = 6.0
    assert runs.input_fingerprint(ctx) != before


def test_a_blank_and_a_false_are_no_input_and_0_is_one():
    n = network()
    plain = inputs.outage_inputs(n)
    for blank in (None, "", float("nan")):
        n.generators["outage_rate_value"] = blank
        assert inputs.outage_inputs(n) == plain
    n.generators["outage_rate_value"] = 0.0
    zero = inputs.outage_inputs(n)
    assert zero != plain
    n.generators["outage_rate_value"] = 0
    assert inputs.outage_inputs(n) == zero
    # A column of mixed cells holds numpy's own numbers.
    n.generators["outage_rate_value"] = pd.Series([np.int64(0)], ["g"], dtype=object)
    assert inputs.outage_inputs(n) == zero
    n.generators["outage_rate_value"] = pd.Series([np.False_], ["g"], dtype=object)
    assert inputs.outage_inputs(n) == plain
    # An import can hold an infinity: a value of its own.
    n.generators["outage_rate_value"] = float("inf")
    infinite = inputs.outage_inputs(n)
    assert infinite not in (plain, zero) and inputs._digest(infinite)
    n = network()
    n.generators["p_max_pu_includes_outages"] = False
    assert inputs.outage_inputs(n) == plain


def test_the_outage_inputs_survive_a_saved_network(tmp_path):
    n = network()
    n.generators["outage_rate_value"] = 0.1
    n.generators["p_max_pu_includes_outages"] = True
    n.links["outage_rate_basis"] = "FOR"
    before = inputs.outage_inputs(n)
    n.export_to_netcdf(tmp_path / "n.nc")
    assert inputs.outage_inputs(pypsa.Network(tmp_path / "n.nc")) == before


# ── files, settings, grid code, rules ────────────────────────────────────────


def test_every_file_a_run_reads_is_pinned(ctx):
    names = set(inputs.files(ctx.storage_dir))
    assert names == {
        *solve_capture.sidecars(),
        ram_inputs.CC_FILE,
        ram_inputs.MW_FILE,
    }
    assert MARKER in names


def test_a_file_is_known_absent_or_unreadable(ctx, tmp_path):
    d = folder(ctx)
    before = inputs.files(d)
    assert before.pop(MARKER) == hashlib.sha256((d / MARKER).read_bytes()).hexdigest()
    assert set(before.values()) == {inputs.ABSENT}
    for name in before:
        path = d / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("{}")
        assert inputs.files(d)[name] == hashlib.sha256(b"{}").hexdigest(), name
        path.unlink()
        path.mkdir()
        assert inputs.files(d)[name] is None, name
        path.rmdir()
        path.symlink_to(tmp_path / "gone")
        assert inputs.files(d)[name] is None, name
        path.unlink()
    (d / MARKER).unlink()
    assert inputs.files(d)[MARKER] == inputs.ABSENT
    (d / MARKER).mkdir()
    assert inputs.files(d)[MARKER] is None


def test_the_settings_that_are_not_the_default_are_pinned(ctx):
    config = ctx.solver_state["solver_config"]
    before = inputs.settings(config)
    assert inputs.settings(type(config)()) == before
    assert before == {}
    config.mc_draws = 1234
    assert inputs.settings(config) == {"mc_draws": 1234}
    assert inputs.settings(config) != before


def test_the_grid_code_is_pinned_with_its_content(ctx, monkeypatch):
    from services import campus_electrical_service as ce
    from services.study_chain import basis

    d = folder(ctx)
    before = inputs.grid_code(d)
    assert before
    load = basis.load_project_profile
    changed = {"title": "changed"}
    monkeypatch.setattr(
        basis, "load_project_profile", lambda *a: {**load(*a), **changed}
    )
    assert inputs.grid_code(d) not in (before, None)
    monkeypatch.setattr(basis, "load_project_profile", load)
    assert inputs.grid_code(d) == before
    setting = d / ce.SUBDIR / grid_code_setting.GRID_CODE_FILE
    setting.parent.mkdir(exist_ok=True)
    other = sorted(set(grid_code_setting._profiles(d / ce.SUBDIR)) - {"eu_rfg_dcc_ce"})
    setting.write_text(json.dumps({"profile": other[0]}))
    assert inputs.grid_code(d) not in (before, None)
    for bad in ("{", '{"profile": "nobody_knows_it"}'):
        setting.write_text(bad)
        assert inputs.grid_code(d) is None
    # A code that is not found is unknown, whatever would load in its place.
    monkeypatch.setattr(basis, "load_project_profile", lambda *_a: {})
    assert inputs.grid_code(d) is None
    monkeypatch.setattr(basis, "load_project_profile", load)

    def broken(*_a):
        raise ValueError("no")

    setting.unlink()
    monkeypatch.setattr(basis, "load_project_profile", broken)
    assert inputs.grid_code(d) is None
    monkeypatch.setattr(ce, "CAMPUS_AVAILABLE", False)
    assert inputs.grid_code(d) is None


def test_a_profile_of_the_project_is_pinned_by_the_bytes_of_its_file(ctx, monkeypatch):
    from services import campus_electrical_service as ce
    from services.study_chain import basis

    d = folder(ctx)
    shipped = inputs.grid_code(d)
    assert shipped["file"] is None
    from gridspine.templates import grid_codes

    own = grid_code_setting.profile_dirs(d)[0] / "our_code.yaml"
    own.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(grid_codes.load_grid_code("eu_rfg_dcc_ce", raw=True))
    own.write_text(text)
    (d / ce.SUBDIR / grid_code_setting.GRID_CODE_FILE).write_text(
        json.dumps({"profile": "our_code"})
    )
    first = inputs.now(d, ctx).pins["grid_code"]
    code = inputs.grid_code(d)
    assert code["file"] == hashlib.sha256(text.encode()).hexdigest()
    # The same content in other bytes is another file.
    own.write_text(text + "\n")
    assert inputs.grid_code(d)["profile"] == code["profile"]
    second = inputs.now(d, ctx).pins["grid_code"]
    assert None not in (first, second) and first != second
    # One the loader would refuse for its size is not read.
    from gridspine.schema import refusal

    with monkeypatch.context() as m:
        m.setattr(refusal, "MAX_WRITTEN_CHARS", len(text))
        m.setattr(inputs, "_bytes", lambda *_: pytest.fail("the file was read"))
        with pytest.raises(ValueError, match="too large"):
            inputs._own_profile("our_code", grid_code_setting.profile_dirs(d))
        assert inputs.grid_code(d) is None
    # The same bytes under another name are another code.
    assert inputs._code_pin(code) != inputs._code_pin({**code, "id": "other"})
    load = basis.load_project_profile

    def swapped(*a):
        found = load(*a)
        own.write_text(text)
        return found

    monkeypatch.setattr(basis, "load_project_profile", swapped)
    assert inputs.grid_code(d) is None
    assert inputs.grid_code(d) is not None


def test_a_changed_rule_of_the_solve_puts_a_result_out_of_date(ctx, monkeypatch):
    from services.solver import solve_rules

    touching = solve_rules.touching_in
    before = inputs.now(ctx.storage_dir, ctx).pins
    monkeypatch.setattr(
        solve_rules, "touching_in", lambda c: {**touching(c), "new_rule": 2}
    )
    after = inputs.now(ctx.storage_dir, ctx).pins
    assert None not in (before["solve_rules"], after["solve_rules"])
    assert {k for k in before if before[k] != after[k]} == {"solve_rules"}


READ_ERRORS = (OSError, ValueError, TypeError, RecursionError, OverflowError, KeyError, AttributeError)  # fmt: skip


def _raising(error):
    def broken(_x):
        raise error("no")

    return broken


def test_an_input_that_cannot_be_read_is_unknown_and_starts_no_run(
    ctx, tmp_path, monkeypatch
):
    for name in ("outage_inputs", "solved_sizes", "settings"):
        for error in READ_ERRORS:
            with monkeypatch.context() as m:
                m.setattr(inputs, name, _raising(error))
                got = inputs.now(ctx.storage_dir, ctx).pins
                assert got[name] is None
                assert sum(v is None for v in got.values()) == 1
                with pytest.raises(inputs.NotReadable, match=name) as told:
                    inputs.take(ctx, ctx.storage_dir, tmp_path / name / error.__name__)
                # The user reads no internal name.
                assert "_" not in told.value.told
                assert "read in the project" in told.value.told
    for error in READ_ERRORS:
        with monkeypatch.context() as m:
            m.setattr(grid_code_setting, "resolve_dir", _raising(error))
            assert inputs.grid_code(ctx.storage_dir) is None


@pytest.mark.parametrize("bound_to", [None, "another"])
def test_a_run_reads_one_project(ctx, tmp_path, bound_to):
    """A rename or a Save As between the request and the lock: the network is of one project, the files of another."""
    d = ctx.storage_dir
    ctx.storage_dir = bound_to and str(tmp_path / bound_to)
    with pytest.raises(inputs.NotReadable, match="another folder"):
        inputs.take(ctx, d, tmp_path / "run")
    assert not (tmp_path / "run").exists()
    assert ctx.mutation_lock.acquire(blocking=False)
    ctx.mutation_lock.release()
    # The same folder in another spelling is the same project.
    ctx.storage_dir = os.path.join(d, "..", os.path.basename(d))
    assert inputs.take(ctx, d, tmp_path / "run")


def _code(source):
    return inputs._of_code(compile(source, "x.py", "exec"))


def test_the_rules_change_with_what_the_code_does_and_not_with_comments():
    base = "def f(a):\n    return a + 1 if a in {1, 2, 'x'} else g(a)\n"
    same = "# words\n\n\ndef f(a):\n    # more\n    return a + 1 if a in {1, 2, 'x'} else g(a)\n"
    assert _code(base) == _code(same)
    for old, new in (
        ("a + 1", "a - 1"),
        ("a + 1", "a + 2"),
        ("a + 1", "a + 1.0"),
        ("g(a)", "h(a)"),
        ("2, 'x'", "3, 'x'"),
        ("f(a)", "f(a, b=1)"),
    ):
        assert _code(base.replace(old, new)) != _code(base), new


def test_the_rules_are_those_of_the_reliability_engine(monkeypatch):
    from services.adequacy import assumed_ranges, occurrence

    assert occurrence.FLAG_COL in OUTAGE_COLUMNS
    assert {
        assumed_ranges.CLASS_COL,
        *assumed_ranges.GOOD_COLS,
        *assumed_ranges.BAD_COLS,
    } <= set(OUTAGE_COLUMNS)
    assert set(inputs.RULE_MODULES) == RULE_MODULES
    whole = inputs.rules()
    with monkeypatch.context() as m:
        m.setattr(inputs, "RULE_MODULES", inputs.RULE_MODULES[1:])
        assert inputs.rules.__wrapped__() != whole
    for name, used in inputs.RULE_HELPERS.items():
        for x in used:
            with monkeypatch.context() as m:
                m.setattr(importlib.import_module(name), x, "other")
                assert inputs.rules.__wrapped__() != whole, (name, x)


#: Modules of the design that its steps import and no digest holds, with why an edit there leaves a result current.
NOT_RULES = {
    "job": "starts, stops and stores a run",
    "store": "reads and writes the result",
    "inputs": "names what a run reads; the digests are made here",
}


def _reached(start, inside):
    """Every module under ``inside`` that ``start`` imports, itself or through another, read from the sources."""
    found, left = set(), [start]
    while left:
        name = left.pop()
        try:
            spec = importlib.util.find_spec(name)
        except ModuleNotFoundError:
            continue  # a name in a module
        if name in found or not name.startswith(inside) or spec is None:
            continue
        found.add(name)
        with open(spec.origin, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                left += [x.name for x in node.names]
            elif isinstance(node, ast.ImportFrom):
                module = importlib.util.resolve_name("." * node.level + node.module, name.rpartition(".")[0])  # fmt: skip
                left += [module, *(f"{module}.{x.name}" for x in node.names)]
    return found


def test_the_rules_hold_every_step_of_the_design():
    package = "services.integrated_design"
    direct, left = set(), [f"{package}.engine"]
    while left:
        name = left.pop()
        short = name.removeprefix(f"{package}.")
        if name in direct or short in NOT_RULES:
            continue
        direct.add(name)
        for module, what in _imports(name):
            whole = f"{module}.{what}" if module == package else module
            if whole.startswith(f"{package}."):
                left.append(whole)
    own = {x for x in inputs.DESIGN_MODULES if x.startswith(package)}
    assert direct == own


def test_the_rules_hold_the_whole_campus_study():
    found = set(inputs._campus_study())
    assert found == _reached(inputs.CAMPUS_STUDY, "gridspine") | set(inputs.CAMPUS_DATA)
    assert {f"gridspine.static.{x}" for x in ("campus_compliance", "campus_sc", "frequency", "voltage_stability", "campus_flow")} <= found  # fmt: skip


@pytest.mark.parametrize("name", [
    "gridspine.static.campus_compliance", "gridspine.schema.campus", "services.integrated_design.grid_checks",
    "services.integrated_design.search", "services.campus_electrical_service", "services.adequacy.board_faults",
    "services.adequacy.island_survival", "services.solver.island", "services.solver.island_fuel",
    "services.campus_island_verdict",
    "services.adequacy.island_config", "services.site_facts", "services.solver.periodized_costs",
    "services.asset_schema.derive",
])  # fmt: skip
def test_a_change_of_a_check_puts_every_result_out_of_date(monkeypatch, name):
    whole, code_of = inputs.rules(), inputs._code_of
    other = compile("LIMIT = 2", "x.py", "exec")
    monkeypatch.setattr(inputs, "_code_of", lambda x: other if x == name else code_of(x))  # fmt: skip
    assert inputs.rules.__wrapped__() != whole


def test_a_change_of_the_equipment_data_puts_every_result_out_of_date(monkeypatch):
    whole, read = inputs.rules(), pathlib.Path.read_bytes
    monkeypatch.setattr(pathlib.Path, "read_bytes", lambda p: read(p) + b"#" if p.name == "campus_assets.yaml" else read(p))  # fmt: skip
    assert inputs.rules.__wrapped__() != whole


def test_a_build_without_the_campus_study_has_rules_too(monkeypatch):
    monkeypatch.setattr(inputs, "CAMPUS_STUDY", "no_such_package.study")
    assert inputs._campus_study() == {}
    assert inputs.rules.__wrapped__() != inputs.rules()


#: The campus service is one module for the pages, the queue, the exports and the study. A design calls these of it.
STUDY = "services.campus_electrical_service"
OF_THE_STUDY = ("campus_dir", "draft", "grid_codes_dir", "run", "save_campus")


def _used(tree, start):
    """The nodes of the functions ``start`` and of all in the module that they reach, with the module's own top, and
    every name that they use."""
    bodies = {
        x.name: x
        for x in tree.body
        if isinstance(x, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
    }
    assert set(start) <= set(bodies)
    # A table at the top of the module can hold functions too.
    tables = {
        t.id: x
        for x in tree.body
        if isinstance(x, (ast.Assign, ast.AnnAssign))
        for t in (x.targets if isinstance(x, ast.Assign) else [x.target])
        if isinstance(t, ast.Name)
    }
    left, seen, nodes, names = list(start), set(), list(tree.body), set()
    while left:
        name = left.pop()
        body = bodies.get(name) or tables.get(name)
        if name in seen or body is None:
            continue
        seen.add(name)
        found = list(ast.walk(body))
        nodes += found
        here = {x.id for x in found if isinstance(x, ast.Name)}
        names |= here
        left += here
    return nodes, names


def _imports(name):
    """What the module ``name`` imports from the app, also inside its functions: ``(module, name in it or None)``."""
    spec = importlib.util.find_spec(name)
    with open(spec.origin, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    used = _used(tree, OF_THE_STUDY) if name == STUDY else None
    for node in ast.walk(tree) if used is None else used[0]:
        if isinstance(node, ast.Import):
            found = [(a.name, None) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert not node.level, "a relative import: this reads only whole names"
            found = [(node.module, a.name) for a in node.names]
        else:
            continue
        if used is not None:
            # What stands at the top of the module counts only where such a function uses it.
            top = node in tree.body
            local = [a.asname or a.name for a in node.names]
            found = [x for x, own in zip(found, local) if not top or own in used[1]]
        for module, what in found:
            if module.split(".")[0] in ("services", "models", "routers", "harness"):
                yield module, what


def _pinned():
    return {*inputs.RULE_MODULES, *inputs.DESIGN_MODULES, *inputs.ALSO_PINNED}


def _left_out(name):
    """What the module ``name`` uses of the app that no digest holds and ``CHANGES_NO_FIGURE`` does not name."""
    return {
        (module, what)
        for module, what in _imports(name)
        if module not in _pinned()
        and f"{module}.{what}" not in _pinned()
        and what not in inputs.RULE_HELPERS.get(module, ())
        and what not in CHANGES_NO_FIGURE.get(module, {})
    }


@pytest.mark.parametrize("name", sorted({*RULE_MODULES, *inputs.DESIGN_MODULES}))
def test_nothing_the_engine_imports_is_left_out(name):
    assert _left_out(name) == set()


def test_a_module_that_is_dropped_from_the_rules_is_found(monkeypatch):
    monkeypatch.setattr(
        inputs,
        "RULE_MODULES",
        tuple(m for m in inputs.RULE_MODULES if m != "services.adequacy.mc_zonal"),
    )
    assert _left_out("services.adequacy.eh_stages")


def test_nothing_is_named_that_the_engine_does_not_import():
    used = {
        x for name in (*RULE_MODULES, *inputs.DESIGN_MODULES) for x in _imports(name)
    }
    named = {(m, x) for m, xs in CHANGES_NO_FIGURE.items() for x in xs}
    assert named <= used


def test_the_rules_are_the_same_in_every_process():
    source = "a in {'one', 'two', 'three', 'four', 'five', 'six'}"
    script = (
        "from services.integrated_design import inputs\n"
        f"code = compile({source!r}, 'x.py', 'exec')\n"
        "print(inputs.rules(), inputs.fingerprint(inputs._of_code(code)))"
    )
    runs_ = [
        subprocess.Popen(
            [sys.executable, "-c", script],
            env={
                "PYTHONPATH": ":".join(p for p in sys.path if p),
                "PYTHONHASHSEED": s,
            },
            stdout=subprocess.PIPE,
            text=True,
        )
        for s in ("1", "2")
    ]
    here = f"{inputs.rules()} {inputs.fingerprint(_code(source))}"
    assert {p.communicate(timeout=100)[0].strip() for p in runs_} == {here}


# ── one moment ───────────────────────────────────────────────────────────────


def _record(ctx, taken):
    d = folder(ctx)
    kw = dict(
        network_fingerprint=taken.network_fingerprint,
        files=taken.files,
        pins=taken.pins,
    )
    goal = {"upgrade": dict(judged=study_chain.stage_limits(d, "upgrade"))}
    return {
        s: store.record_step(d, s, **kw, **goal.get(s, {}))
        for s in study_chain.R.DESIGN.stages
    }


def _state(ctx):
    from tests import test_integrated_design_contracts as made

    result = made.result(inputs=())
    d = folder(ctx)
    records = study_chain._parse_part(
        json.loads((d / "metadata.json").read_text())["study_chain"],
        study_chain.R.DESIGN,
    )[0]
    store.store_result(d, result, records)
    # What the result shows of the inputs is the engine's to say (PR 2); here it shows none.
    got = store.read(d, dataclasses.replace(inputs.now(d, ctx), inputs=()))
    return got.state, got.because


def _touch_file(ctx):
    (folder(ctx) / ram_inputs.CC_FILE).write_text('{"groups": []}')


def _touch_network(ctx):
    ctx.network.loads["p_set"] = 7.0


def _touch_rate(ctx):
    ctx.network.generators["outage_rate_value"] = 0.2


def _touch_settings(ctx):
    ctx.solver_state["solver_config"].mc_draws = 77


def test_a_design_that_nothing_changed_is_current(ctx, tmp_path):
    _record(ctx, inputs.take(ctx, ctx.storage_dir, tmp_path / "run"))
    assert _state(ctx) == (store.CURRENT, ())


@pytest.mark.parametrize("template", TEMPLATES)
def test_a_design_of_every_shipped_template_is_stored_and_read_back(tmp_path, template):
    d = tmp_path / template
    shutil.copytree(projects._PROJECT_TEMPLATES_DIR / template, d)
    # The concentrator on its first period: its full plan is large, and the pins are the same.
    n = _year_base.build_for_solve(eh_templates, template)
    ctx = ProjectContext(network=n, storage_dir=str(d))
    _record(ctx, inputs.take(ctx, d, tmp_path / "run"))
    assert _state(ctx) == (store.CURRENT, ())
    _touch_rate(ctx)
    assert _state(ctx) == (store.OUT_OF_DATE, ("pin:outage_inputs",))


@pytest.mark.parametrize(
    "edit, because",
    [
        (_touch_file, f"file:{ram_inputs.CC_FILE}"),
        (_touch_network, "network"),
        (_touch_rate, "pin:outage_inputs"),
        (_touch_settings, "pin:settings"),
    ],
)
def test_an_edit_during_the_run_leaves_the_result_out_of_date(
    ctx, tmp_path, edit, because
):
    taken = inputs.take(ctx, ctx.storage_dir, tmp_path / "run")
    before = taken.network.loads.p_set.to_dict()
    edit(ctx)
    ctx.network_revision += 1
    _record(ctx, taken)
    state, found = _state(ctx)
    assert state == store.OUT_OF_DATE and because in found
    # What the run reads did not move with it.
    assert taken.network.loads.p_set.to_dict() == before
    assert "outage_rate_value" not in taken.network.generators
    assert (
        inputs._digest(inputs.outage_inputs(taken.network))
        == taken.pins["outage_inputs"]
    )


def test_the_bytes_that_are_pinned_are_the_ones_copied(ctx, tmp_path, monkeypatch):
    """A file replaced right after it was read: the copy and its digest are of the same bytes."""
    d, read = folder(ctx), inputs._bytes

    def and_then_replaced(project_dir, name):
        data = read(project_dir, name)
        if name == MARKER:
            (d / MARKER).write_text("{}")
        return data

    monkeypatch.setattr(inputs, "_bytes", and_then_replaced)
    old = (d / MARKER).read_bytes()
    taken = inputs.take(ctx, d, tmp_path / "run")
    copied = (tmp_path / "run" / MARKER).read_bytes()
    assert copied == old and taken.files[MARKER] == hashlib.sha256(old).hexdigest()


def test_a_run_has_the_settings_and_the_grid_code_that_are_pinned(ctx, tmp_path):
    ctx.solver_state["solver_config"].mc_draws = 55
    taken = inputs.take(ctx, ctx.storage_dir, tmp_path / "run")
    ctx.solver_state["solver_config"].mc_draws = 56
    assert taken.solver_config.mc_draws == 55
    assert taken.pins["settings"] == inputs._digest({"mc_draws": 55})
    assert taken.grid_code == inputs.grid_code(ctx.storage_dir)
    assert set(taken.grid_code) == {"id", "profile", "file"}
    assert taken.pins["grid_code"] == inputs._code_pin(taken.grid_code)


@pytest.mark.parametrize(
    "where, name",
    [
        (inputs, "files"),
        (inputs, "grid_code"),
        (inputs, "outage_inputs"),
        (inputs, "settings"),
        (runs, "input_fingerprint"),
        (pypsa.Network, "copy"),
        (copy, "deepcopy"),
    ],
)
def test_everything_is_taken_under_the_lock(ctx, tmp_path, monkeypatch, where, name):
    real, free = getattr(where, name), []

    def try_lock():
        if ctx.mutation_lock.acquire(blocking=False):
            ctx.mutation_lock.release()
            free.append(True)
        else:
            free.append(False)

    def watched(*a, **kw):
        t = threading.Thread(target=try_lock)
        t.start()
        t.join(10)
        return real(*a, **kw)

    monkeypatch.setattr(where, name, watched)
    inputs.take(ctx, ctx.storage_dir, tmp_path / "run")
    monkeypatch.undo()
    assert free and not any(free)


def test_a_solved_network_can_be_taken(ctx, tmp_path):
    """PyPSA copies no network that still holds its solver's model."""
    ctx.network.generators["marginal_cost"] = 1.0
    ctx.network.optimize(solver_name="highs")
    with pytest.raises(ValueError, match="solver_model"):
        ctx.network.copy()
    taken = inputs.take(ctx, ctx.storage_dir, tmp_path / "run")
    assert taken.network.loads.p_set.to_dict() == {"d": 5.0}


def _with_free_sizes(ctx):
    n = ctx.network
    n.generators[["p_nom_extendable", "capital_cost"]] = [True, 1.0]
    n.links["p_nom_extendable"] = True
    return n


def test_a_solve_after_the_run_leaves_the_design_out_of_date(ctx, tmp_path):
    """The reliability engine takes the solved size of what a solve can size, and no input changed."""
    from services.adequacy.copt import solved_capacity

    n = _with_free_sizes(ctx)
    before = inputs.now(ctx.storage_dir, ctx).network.fingerprint
    _record(ctx, inputs.take(ctx, ctx.storage_dir, tmp_path / "run"))
    assert _state(ctx) == (store.CURRENT, ())
    assert solved_capacity(n.generators.loc["g"]) == 0
    n.optimize(solver_name="highs")
    assert solved_capacity(n.generators.loc["g"]) == 5
    assert inputs.now(ctx.storage_dir, ctx).network.fingerprint == before
    assert _state(ctx) == (store.OUT_OF_DATE, ("pin:solved_sizes",))


def test_what_a_solve_gives_that_changes_no_figure_is_no_news(ctx):
    n = ctx.network
    assert inputs.solved_sizes(n) == {}
    # A solve gives a fixed part its own size, and another says nothing of the engine's.
    n.generators["p_nom_opt"], n.links["p_nom_opt"] = n.generators.p_nom, 0.0
    n._objective = 1.0
    assert inputs.solved_sizes(n) == {}


def test_each_solved_size_moves_the_digest(ctx):
    n = ctx.network
    n.add("Line", "ln", bus0="b0", bus1="b1", s_nom=10.0)
    seen = [inputs.solved_sizes(n)]

    def news():
        seen.append(inputs.solved_sizes(n))
        assert seen[-1] not in seen[:-1]

    for table, size in (
        ("generators", "p_nom"),
        ("links", "p_nom"),
        ("lines", "s_nom"),
        ("storage_units", "p_nom"),
        ("stores", "e_nom"),
    ):
        df = getattr(n, table)
        # A fixed part with another solved size: the engine takes the first of the two.
        df[f"{size}_opt"] = 3.0
        news()
        df[f"{size}_extendable"], df[f"{size}_opt"] = True, 0.0
        # Sized to 0 is not the same as fixed.
        news()
        df[f"{size}_opt"] = 4.0
        news()
    n._objective = 1.0
    news()
    n.meta["vintage_results"] = {"generators": {"g": {"initial_capacity": 1.0}}}
    news()
    n.meta["vintage_results"]["generators"]["g"]["initial_capacity"] = 2.0
    news()


@pytest.mark.parametrize("table, size", [("generators", "s_nom"), ("buses", "p_nom")])
def test_a_column_that_is_no_solved_size_is_not_read(ctx, table, size):
    before = inputs.now(ctx.storage_dir, ctx).pins
    getattr(ctx.network, table)[f"{size}_opt"] = 5.0
    assert inputs.now(ctx.storage_dir, ctx).pins == before


def test_the_solved_sizes_survive_a_saved_network(ctx, tmp_path):
    n = _with_free_sizes(ctx)
    n.meta["vintage_results"] = {"generators": {"g": {"periods": [{2030: 1}, None]}}}
    n.optimize(solver_name="highs")
    n.model.solver_model = None
    n.export_to_netcdf(tmp_path / "n.nc")
    assert inputs.solved_sizes(pypsa.Network(tmp_path / "n.nc")) == (
        inputs.solved_sizes(n)
    )


def test_a_change_that_may_be_undone_starts_no_run(ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(type(ctx.write_epoch), "held_here", lambda _self: True)
    with pytest.raises(inputs.NotReadable, match="may yet be undone"):
        inputs.take(ctx, ctx.storage_dir, tmp_path / "run")


def test_a_value_without_a_digest_is_unknown_and_starts_no_run(ctx, tmp_path):
    ctx.solver_state["solver_config"].mc_draws = float("nan")
    assert inputs.now(ctx.storage_dir, ctx).pins["settings"] is None
    with pytest.raises(inputs.NotReadable, match="settings"):
        inputs.take(ctx, ctx.storage_dir, tmp_path / "run")


def test_a_run_does_not_start_on_what_cannot_be_read(ctx, tmp_path):
    (folder(ctx) / ram_inputs.MW_FILE).mkdir()
    with pytest.raises(inputs.NotReadable, match=ram_inputs.MW_FILE):
        inputs.take(ctx, ctx.storage_dir, tmp_path / "run")
    # The lock is let go.
    assert study_chain._quiet(ctx) is not None


def _held(ctx):
    """The context's lock, held by another thread."""
    ready, go = threading.Event(), threading.Event()

    def hold():
        with ctx.mutation_lock:
            ready.set()
            go.wait(30)

    t = threading.Thread(target=hold, daemon=True)
    t.start()
    assert ready.wait(10)
    return go, t


def test_a_busy_project_starts_no_run_and_reads_unknown_at_once(
    ctx, tmp_path, monkeypatch
):
    monkeypatch.setattr("harness.runner.LOCK_TIMEOUT_SECONDS", 0.05)
    go, t = _held(ctx)
    try:
        with pytest.raises(inputs.NotReadable, match="busy"):
            inputs.take(ctx, ctx.storage_dir, tmp_path / "run")
        got = inputs.now(ctx.storage_dir, ctx)
    finally:
        go.set()
        t.join(30)
    assert got.network.fingerprint is None
    assert got.pins["outage_inputs"] is None and got.pins["settings"] is None
    assert got.pins["rules"] and got.files[MARKER]
    assert inputs.now(ctx.storage_dir, ctx).pins["outage_inputs"]


def test_an_edit_while_it_is_read_is_unknown(ctx, monkeypatch):
    own = inputs._of_context

    def edited(c):
        c.network_revision += 1
        return own(c)

    monkeypatch.setattr(inputs, "_of_context", edited)
    assert inputs.now(ctx.storage_dir, ctx).pins["outage_inputs"] is None


def test_a_project_that_is_not_open_knows_only_its_files(ctx):
    got = inputs.now(ctx.storage_dir)
    assert got.network.fingerprint is None and got.pins["settings"] is None
    assert got.files == inputs.files(ctx.storage_dir) and got.pins["grid_code"]
