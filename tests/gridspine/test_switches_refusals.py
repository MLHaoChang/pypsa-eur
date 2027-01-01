# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Who may be handed a built campus with switches (``schema/switches.refuse_built``).

* every public function that takes a built campus refuses one with switches,
  or is listed here as one that knows them or reads only units;
* a function that takes a net cannot refuse for itself, because a grid's net
  may hold switches: each one a campus path reaches is listed with the
  function that refuses.

The same gate refuses a campus whose transformers and cables have build years
and that is in no period. The functions that take every period are listed.
"""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from gridspine.schema import switches as S
from gridspine.schema.contracts import ContractError
from gridspine.static.voltage_control import ppc_units
from tests.gridspine.test_switches_campus import _campus, two_bars
from tests.gridspine.test_switches_flow import one_bar

ROOT = Path(__file__).resolve().parents[2] / "gridspine"

#: They read the switches, or hand the campus only to functions that do.
KNOWS = {
    "schema/switches.py": {
        "refuse_beside_island",
        "refuse_built",
        "interlocks_hold",
        "allowed_positions",
        "positions_with_one_out",
    },
    "static/branch_years.py": {
        "at_period",
        "differs",
        "needs_period",
        "not_there",
        "one_state",
        "outside",
        "per_period",
        "states",
    },
    "static/harmonic_scan.py": {"campus_cases", "campus_scan"},
    "static/island_flow.py": {"cut_off"},
    "static/switches.py": {
        "at_connection_point",
        "in_position",
        "study_positions",
        "rated_currents",
        "standing",
        "switched_over",
        "with_position",
    },
    # campus_fault_levels and machine_net refuse them for the island only
    "static/campus_sc.py": {
        "campus_fault_levels",
        "fault_positions",
        "position_fault_levels",
    },
    # with switches, each level is calculated over every position
    "static/fault_level_assumed.py": {
        "annotate_faults",
        "annotate_ratings",
        "annotate_short_circuit",
        "assumed_sk_max",
        "assumption",
        "fault_tables",
    },
    "static/island_sc.py": {"machine_net"},
    "static/campus_compliance.py": {"supply_of"},
    "static/campus_flow.py": {
        "apply_hour",
        "held_groups",
        "held_transformers",
        "size_transformers",
        "solve_cases",
        "trafo_groups",
    },
    "static/campus_invest.py": {"taps_dispatch"},
    "static/campus_reactive.py": {"compensation_bus", "reactive_need"},
    "static/campus_taps.py": {"voltage_bands"},
}
#: They read a unit's own data or the file's tagged values, never what is connected to what.
UNITS_ONLY = {
    "handoff/campus_bundle.py": {"kinds_of_loads", "model_assignment", "steam_partner"},
    "handoff/converter_controls.py": {"converter_controls", "csv_text"},
    "handoff/psse_pack.py": {"grid_following"},
    "handoff/test_battery.py": {"check_plant_ratings"},
    "ingest/load_pf.py": {
        "load_mvar",
        "demand_sources",
        "link_pf",
        "link_mvar",
        "campus_pf_of",
    },  # the loads' and Links' power factors, a table
    "producers/campus.py": {"campus_hourly", "infinite_values"},
    "static/campus_reactive.py": {"ibr_q_capability", "ibr_q_curve", "supplier_rating"},
    "static/frequency.py": {
        "after_the_battery",
        "cold_gensets",
        "energy_assumed",
        "equipment",
    },
    "static/island_sc.py": {"converter_k", "genset_machine"},
    "static/island_sc_seq.py": {
        "grid_zero_seq",
        "line_zero_seq",
        "trafo_neutral_ohm",
    },
    "static/voltage_control.py": {"droop_from"},
}
#: They take a campus file, which ``refuse_switches`` checks.
FILE = {
    "drivers/campus_study.py": {"prepare_campus"},
    "producers/campus.py": {
        "branch_year_differences",
        "check_connections",
        "unstated_connections",
    },
    # Its switches are not counted; ``campus_study.SWITCH_BAYS`` says so in the ratings.
    "static/campus_bays.py": {"feeders", "kv_of", "rated_currents"},
    # The investment hands it the file that it has built through the gate.
    "static/campus_not_costed.py": {"not_costed"},
    # The bays that stand at a bus, from the file; its callers are those of ``campus_bays``.
    "static/campus_standing.py": {
        "_unchanged",
        "board",
        "not_said",
        "standing_feeders",
        "stands",
    },
}
#: They take a campus with build years in no period: they put it into the
#: period of each hour, or read nothing that the years change (``islands`` the
#: tie, ``campus_cases`` the grid's fault level, ``governor`` the units,
#: ``plant_ratings`` the plant's own values).
ALL_PERIODS = {
    "drivers/campus_study.py": {"campus_rerun", "_planning_hour"},
    "handoff/test_battery.py": {"plant_ratings"},
    "static/campus_invest.py": {"_study_hour", "study_from"},
    "static/frequency.py": {
        "campus_frequency_study",
        "e1_every_hour",
        "every_trip",
        "propose_cuts",
    },
    "static/governor.py": {"frequency_notes", "screen"},
    "static/island_hours.py": {"island_static_study"},
    "static/separation.py": {"separations"},
    "static/ssti_uif.py": {"islands"},
}
#: The methods with a built campus. The solver builds its campus itself, through the gate. Those of ``campus_bays``
#: take a campus file, as in ``FILE``.
METHODS = {
    "static/campus_bays.py": {
        "added",
        "added_note",
        "amps",
        "count",
        "lowest_pu",
        "note",
        "per_feeder",
    },
    "static/campus_milp.py": {
        "_constraints",
        "_reactive",
        "reference",
        "ts_values",
    },
    "static/campus_taps.py": {"__init__", "at", "settle"},
    # hands the campus to ``fault_tables``, which knows switches
    "static/fault_level_assumed.py": {"__init__"},
}

#: The methods that hand a campus net to a net function: ``_Problem`` builds
#: its campus from the file, behind the gate.
NET_METHODS = {"static/campus_milp.py:_Problem.evaluate"}
#: The taps know switches.
NET_METHODS |= {
    f"static/campus_taps.py:Taps.{f}" for f in ("__init__", "_vm", "settle")
}
#: The harmonic filter's site holds the run's campus, read behind the gate
#: (``campus_study._filter_site``).
NET_METHODS |= {
    f"static/filter_range.py:SiteImpedance.{f}" for f in ("__init__", "terms")
}
#: No net at all: its own ``share`` has the name of a function that takes one.
NET_METHODS |= {"static/fault_range.py:Terms.voltage"}
#: Those that work on the grid net, which may hold switches of its own.
GRID_METHODS = {
    "ingest/contingency_list.py:_NetIndex.__init__",
    "static/planning_criteria.py:_Handles.of",
    "static/voltage_stability.py:_Probe._set_load",
}
#: The outage screen within the machines' reactive limits: ``gridmodel_for`` refuses a closed coupler by name.
GRID_METHODS |= {
    f"static/contingency.py:_LimitedModel.{f}" for f in ("__init__", "outcome")
}
#: Its own ``solve`` has the name of ``q_limits``'s.
GRID_METHODS |= {"static/voltage_stability.py:_Probe.v_poc"}

#: The two ways to read a run's campus, both behind the gate.
RUN = ("load_run_campus", "_run_campus_spec")
#: In the place of who refuses: the function is in ``KNOWS`` and hands over the net of each position.
READS = "reads the switches"
#: ``{function: (the net functions it hands a campus net, who refuses)}``. A
#: private function names the public ones that call it.
NETS = {
    "drivers/campus_study.py:island_frequency_campus": (
        {"with_basis"},
        "the run's file",
    ),
    "drivers/campus_study.py:island_static_campus": ({"with_basis"}, "the run's file"),
    "drivers/campus_study.py:size_campus": ({"with_basis"}, "the run's file"),
    "static/harmonic_scan.py:campus_scan": ({"impedance_scan"}, READS),
    "drivers/campus_study.py:ssti_screens_campus": (
        {"far_side", "subsync_scan"},
        "the run's file",
    ),
    "drivers/campus_study.py:voltage_stability_campus": (
        {"voltage_stability"},
        "the run's file",
    ),
    "drivers/campus_study.py:voltage_control_campus": (
        {"grid_equivalent", "with_basis"},
        "the run's file",
    ),
    "drivers/campus_study.py:_gc03_hour_net": (
        {"apply_snapshot", "registry_from_net"},
        ("_gc03_fault_net", "_planning_hour"),
    ),
    "drivers/campus_study.py:planning_campus": (
        {"read_contingency_list"},
        "the run's file",
    ),
    "drivers/campus_study.py:_planning_hour": (
        {"branch_contingencies", "screen_planning"},
        "itself",
    ),
    "drivers/campus_study.py:_with_what_stands": (
        {"branch_contingencies"},
        ("_planning_hour", "planning_campus"),
    ),
    "drivers/campus_study.py:_gc03_fault_net": (
        {"genset_machine", "registry_from_net"},
        ("_gc03_strength", "campus_rerun"),
    ),
    "drivers/campus_study.py:_gc03_strength": (
        {"outage_fault_levels"},
        ("strength_campus",),
    ),
    "drivers/campus_study.py:campus_rerun": ({"strength_rerun"}, "itself"),
    "drivers/campus_study.py:powerfactory_campus": (
        {"run_lf", "with_filter_shunts", "write_dgs"},
        "the run's file",
    ),
    "handoff/campus_bundle.py:export_campus_bundle": (
        {"export_note", "model_assignment", "shunts_manifest", "write_raw"},
        "itself",
    ),
    "handoff/campus_bundle.py:model_assignment": (
        {"machine_records"},
        ("export_campus_bundle",),
    ),
    "handoff/emt_pack.py:write_emt_pack": (
        {"export_note", "network_tables", "network_texts"},
        "itself",
    ),
    "handoff/psse_pack.py:_no_record": ({"machine_records"}, ("write_psse_pack",)),
    "handoff/psse_pack.py:_incomplete": ({"machine_records"}, ("write_psse_pack",)),
    "handoff/psse_pack.py:_contingency_set": (
        {"branch_contingencies", "bus_section_contingencies", "registry_from_net"},
        ("write_psse_pack",),
    ),
    "handoff/psse_pack.py:_case_notes": ({"raw_elements"}, ("_case_row",)),
    "handoff/psse_pack.py:check_system_request": ({"machine_records"}, "itself"),
    "handoff/psse_system_cases.py:dispatch_ids": (
        {"fault_bypasses", "raw_elements"},
        "itself",
    ),
    "handoff/psse_system_cases.py:not_held": (
        {"machine_records", "raw_elements"},
        "itself",
    ),
    "handoff/psse_pack.py:write_psse_pack": (
        {
            "converter_records",
            "export_note",
            "fault_bypasses",
            "machine_records",
            "shunts_manifest",
            "unequal_dispatch",
            "write_con",
            "write_raw",
            "write_sub",
        },
        "itself",
    ),
    "handoff/seq_writer.py:write_seq": (
        {
            "branch_ids",
            "cap_ids",
            "cap_rx",
            "export_note",
            "machine_records",
            "trafo_impedance",
        },
        "itself",
    ),
    "static/campus_flow.py:_solve_controlled": ({"control_case"}, ("solve_cases",)),
    "static/campus_flow.py:solve_cases": ({"grid_equivalent"}, "itself"),
    "static/campus_sc.py:campus_fault_levels": ({"series_caps"}, "itself"),
    "static/island_sc.py:machine_net": (
        {
            "bypass_for_faults",
            "fault_basis",
            "fold_k_g_on_shared_buses",
            "genset_machine",
        },
        "itself",
    ),
    "static/island_sc.py:island_fault_levels": (
        {"current_source_fault", "series_caps"},
        "itself",
    ),
    "static/island_sc_seq.py:sequence_net": ({"fault_branches"}, "itself"),
    "static/separation.py:separation": (
        {"branch_contingencies", "take_out"},
        "itself",
    ),
    "static/separation.py:separations": (
        {"branch_contingencies", "take_out"},
        "itself",
    ),
    "static/ssti_uif.py:campus_uif": ({"fault_levels"}, "itself"),
    "static/voltage_control.py:control_case": ({"ppc_units", "share"}, "itself"),
    "static/voltage_control.py:poc_pq_chart": ({"ppc_units", "share"}, "itself"),
}


def _args(f):
    return {a.arg for a in (*f.args.posonlyargs, *f.args.args, *f.args.kwonlyargs)}


def _called(tree):
    return {
        getattr(n.func, "id", getattr(n.func, "attr", None))
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
    }


def _functions():
    """``(module, function)`` for every module-level function of gridspine."""
    for path in sorted(ROOT.rglob("*.py")):
        for n in ast.parse(path.read_text()).body:
            if isinstance(n, ast.FunctionDef):
                yield path.relative_to(ROOT).as_posix(), n


FUNCTIONS = list(_functions())


EVERY = "refuse_built(campus, all_periods=True)"


def test_the_functions_that_take_every_period_are_listed():
    found = {}
    for module, f in FUNCTIONS:
        if EVERY in ast.unparse(f):
            found.setdefault(module, set()).add(f.name)
    assert found == ALL_PERIODS


def test_the_gate_refuses_a_campus_with_build_years_and_no_period():
    timeless = SimpleNamespace(name="C", branch_years={"T1": (2040, 25)}, period=None)
    with pytest.raises(ContractError, match="needs the period"):
        S.refuse_built(timeless)
    S.refuse_built(timeless, all_periods=True)
    timeless.period = 2030
    S.refuse_built(timeless)


def _refuses_first(f):
    """``f``'s first statement after its text is ``refuse_built(campus)``."""
    body = f.body[1:] if ast.get_docstring(f) is not None else f.body
    return ast.unparse(body[0]) in ("refuse_built(campus)", EVERY)


def _listed(module, name):
    return [t for t in (KNOWS, UNITS_ONLY, FILE) if name in t.get(module, ())]


def test_every_function_that_takes_a_built_campus_refuses_or_is_listed():
    for module, f in FUNCTIONS:
        if "campus" in _args(f) and not f.name.startswith("_"):
            ways = len(_listed(module, f.name)) + _refuses_first(f)
            assert ways == 1, f"{module}: {f.name}"


def test_the_lists_name_only_functions_that_exist():
    real = {(module, f.name) for module, f in FUNCTIONS if "campus" in _args(f)}
    for table in (KNOWS, UNITS_ONLY, FILE):
        assert {(m, name) for m, names in table.items() for name in names} <= real


def test_a_listed_reader_of_units_never_touches_the_net():
    for module, f in FUNCTIONS:
        if f.name in UNITS_ONLY.get(module, ()):
            assert "campus.net" not in ast.unparse(f), f.name


#: Private and used in another module: the look-ups of one tagged value of the
#: file, the island net, whose only borrower ``units_from_campus`` refuses, and
#: the running units and the units' ratings, which read unit data and whose
#: borrowers ``island_static_hour`` and ``campus_fault_levels`` refuse; and one
#: study of a campus, whose borrower ``load_pf_cases`` builds that campus
#: through the gate.
BORROWED = {
    ("static/campus_invest.py", "_study"),
    ("handoff/campus_bundle.py", "_source"),
    (
        "static/campus_invest.py",
        "_hour_context",
    ),  # the joint choice builds its campus first, which refuses
    ("static/frequency.py", "_running_campus"),
    ("static/frequency.py", "_running_shares"),
    ("static/island_flow.py", "_build"),
    ("static/island_sc.py", "_param"),
    ("static/island_sc.py", "_sources"),
    ("static/island_sc_seq.py", "_p"),
}


def test_a_private_function_with_a_campus_is_used_in_its_own_module_only():
    private = {
        (module, f.name)
        for module, f in FUNCTIONS
        if "campus" in _args(f) and f.name.startswith("_")
    }
    for path in sorted(ROOT.rglob("*.py")):
        here = path.relative_to(ROOT).as_posix()
        for n in ast.walk(ast.parse(path.read_text())):
            if isinstance(n, ast.ImportFrom) and (n.module or "").startswith(
                "gridspine"
            ):
                source = n.module.removeprefix("gridspine.").replace(".", "/") + ".py"
                borrowed = {(source, a.name) for a in n.names} & private - BORROWED
                assert not borrowed, f"{here} borrows {borrowed}"


def test_the_methods_with_a_campus_are_listed():
    found = {}
    for path in sorted(ROOT.rglob("*.py")):
        for c in ast.parse(path.read_text()).body:
            for f in c.body if isinstance(c, ast.ClassDef) else ():
                if isinstance(f, ast.FunctionDef) and "campus" in _args(f):
                    found.setdefault(path.relative_to(ROOT).as_posix(), set()).add(
                        f.name
                    )
    assert found == METHODS


def _net_calls():
    """``{module: {function: the public net functions it calls}}`` on the campus paths."""
    takes_net = {
        f.name
        for _, f in FUNCTIONS
        if not f.name.startswith("_") and _args(f) & {"net", "base", "work"}
    }
    # calc_sc is pandapower's own calculation with this package's voltage factor
    # copy_net keeps the switches as they are
    known = {
        "dead_buses",
        "joined",
        "no_supply",
        "switch_flow",
        "apply_setpoints",
        "calc_sc",
        "copy_net",
    }
    out = {}
    for module, f in FUNCTIONS:
        if (
            "campus" in _args(f)
            or _called(f) & set(RUN)
            or module == "drivers/campus_study.py"
        ):
            hit = (_called(f) & takes_net) - known
            if hit:
                out[f"{module}:{f.name}"] = hit
    return out


def test_every_net_function_a_campus_path_reaches_is_listed_with_who_refuses():
    assert _net_calls() == {k: set(v) for k, (v, _) in NETS.items()}


def test_the_methods_that_call_a_net_function_are_listed():
    nets = {
        f.name
        for _, f in FUNCTIONS
        if not f.name.startswith("_") and _args(f) & {"net", "base", "work"}
    }
    found = {
        f"{path.relative_to(ROOT).as_posix()}:{c.name}.{f.name}"
        for path in ROOT.rglob("*.py")
        for c in ast.parse(path.read_text()).body
        for f in (c.body if isinstance(c, ast.ClassDef) else ())
        if isinstance(f, ast.FunctionDef) and _called(f) & nets
    }
    assert found == NET_METHODS | GRID_METHODS


def _refuses(module, name):
    """It refuses itself, reads the run through the gate, or is private and all its callers do."""
    calls = {n: _called(f) for m, f in FUNCTIONS if m == module for n in [f.name]}
    if calls[name] & {*RUN, "refuse_built"}:
        return True
    users = [n for n, called in calls.items() if name in called]
    return bool(users) and all(_refuses(module, n) for n in users)


def test_who_is_named_as_refusing_does():
    for caller, (_, by) in NETS.items():
        module, name = caller.split(":")
        calls = {f.name: _called(f) for m, f in FUNCTIONS if m == module}
        if by == READS:
            assert name in KNOWS[module], caller
            continue
        if by == "the run's file":
            assert calls[name] & set(RUN), caller
        elif by == "itself":
            assert "refuse_built" in calls[name], caller
        else:
            assert {n for n, called in calls.items() if name in called} == set(by), (
                caller
            )
        assert _refuses(module, name), caller


@pytest.mark.parametrize("named", S.BLOCKS)
def test_a_built_campus_is_refused_in_the_words_of_the_file(named):
    campus = _campus(one_bar(two_bars()))
    setattr(campus, named, {"X": {}})  # interlocks without switches too
    with pytest.raises(ContractError, match=S.NOT_CALCULATED) as built:
        ppc_units(campus.net, campus)
    with pytest.raises(ContractError) as file:
        S.refuse_switches({"campus": {named: {"X": {}}}}, "some.reader")
    assert str(built.value) == str(file.value)


def test_a_campus_without_them_is_not_refused():
    S.refuse_built(_campus(one_bar(two_bars())))
    S.refuse_built(SimpleNamespace())


def test_island_data_without_switches_is_not_refused():
    from types import SimpleNamespace

    from gridspine.schema import switches as sw

    island = {"units": {"GEN": {}}, "requirements": None}
    campus = SimpleNamespace(island=island, **{key: {} for key in sw.BLOCKS})
    sw.refuse_beside_island(campus)
    setattr(campus, next(iter(sw.BLOCKS)), {"S1": {}})
    with pytest.raises(ContractError, match="island data"):
        sw.refuse_beside_island(campus)
