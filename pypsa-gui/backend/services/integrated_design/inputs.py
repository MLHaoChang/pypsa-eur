# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What an integrated design was worked out from, as digests its steps pin (P0).

The network's input fingerprint leaves out what a reliability run reads beside the inputs of a solve: failure rates,
repair times, the tags of a site, and the sizes the last solve gave. So a step pins these too:

* files (``files``): by their bytes. A file that is not there is a known state (``ABSENT``), one that cannot be read is
  not (None).
* ``outage_inputs``: the columns of ``OUTAGE_COLUMNS`` and the site tags, for every component.
* ``solved_sizes``: the sizes a solve gave, which the reliability engine takes for what the solve could size.
* ``settings``: the solver settings that are not the default, of an open project.
* ``grid_code``: the project's grid code, as its id and its profile: the bytes of a profile of the project's own, else its content.
* ``rules``: the code of the reliability engine, which has no version of its own.
* ``solve_rules``: the version of each rule of the solve that touches this project.

``take`` reads all of it once, under the project's lock, for a run; ``now`` reads it for a reader and never waits.
"""

from __future__ import annotations

import copy
import dataclasses
import dis
import functools
import hashlib
import importlib.resources
import importlib.util
import math
import os
import pathlib
import types
from collections.abc import Mapping
from typing import Any

from harness.guards import fingerprint
from services import study_chain
from services.integrated_design.store import Now
from services.solver import solve_rules

#: The digest of a file that is not there.
ABSENT = "absent"
OUTAGE_INPUTS, SETTINGS = "outage_inputs", "settings"
SOLVED_SIZES = "solved_sizes"
GRID_CODE, RULES, SOLVE_RULES = "grid_code", "rules", "solve_rules"
#: The pin of the grid code in a build without the campus study.
NO_STUDY = "no_campus_study"
#: The columns of a component table that only a reliability run reads.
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
    # Links with the same text fail together.
    "physical_connection",
    # On a Generator, ``grid_supply`` is the sign of a grid connection the app cannot place.
    "eh_role",
)
#: The modules that decide how outages become hours. A module one of them imports from the app is here too, or in
#: ``RULE_HELPERS`` with what they use of it, or named in the test of this list with the reason it changes no figure.
RULE_MODULES = (
    *(
        f"services.adequacy.{name}"
        for name in (
            "mc",
            "mc_zonal",
            "planned_stops",
            "battery_relief",
            "grid_connection",
            "copt",
            "critical_feeders",
            "critical_load",
            "link_supply",
            "connected",
            "supply_reach",
            "surplus",
            "aside",
            "lole_verdict",
            "occurrence",
            "rare_outages",
            "plant_chain",
            "joint_unit_failures",
            "joint_ends",
            "unit_sizes",
            "one_unit",
            "hub_parts",
            "run_up",
            "joint_outages",
            "assumed_ranges",
            "enough_draws",
            "range_certificate",
            "range_text",
            "common_cause",
            "maintenance",
            "eh_stages",
            "slack",
            "energization",
            "activity",
            "metrics",
            "demand",
            "rbd",
            "bop",
            "archetypes",
            "coupling",
        )
    ),
    "services.carrier_kind",
    "services.solver.bess_roles",
    "services.solver.storage_inventory",
    "services.period_utils",
    "models.energy_hub",
)
#: The design's own steps: what is offered, how it is searched, simulated and judged.
DESIGN_MODULES = (
    *(
        f"services.integrated_design.{name}"
        for name in (
            "engine",
            "candidates",
            "search",
            "normal_operation",
            "reliability",
            "known_effects",
            "grid_checks",
            "contracts",
            "input_values",
        )
    ),
    "services.adequacy.board_faults",
    # Whether a set can run without the grid: the project's own rule, and the campus study's answer.
    "services.adequacy.island_config",
    "services.adequacy.island_survival",
    "services.solver.island",
    "services.solver.import_room",
    "services.integrated_design.sharing",
    "services.solver.island_fuel",
    "services.solver.island_site",
    # What the island site reads of the network: the losses of its lines and the branches that are open.
    "services.solver.line_losses",
    "services.solver.open_branches",
    "services.campus_island_verdict",
    "services.site_facts",
    # The yearly cost of a unit.
    "services.solver.periodized_costs",
    # It drafts the electrical model and runs the study.
    "services.campus_electrical_service",
)
#: The campus study, with every module of gridspine that it reaches, and the data it takes equipment values from. The
#: grid codes are not among them: the project's own code is a pin.
CAMPUS_STUDY = "gridspine.drivers.campus_study"
CAMPUS_DATA = ("campus_assets.yaml", "wecc_generic.yaml")
#: The functions and constants the engine uses of modules that do much else, so an edit elsewhere in them changes nothing.
#: Modules that those use for a figure or an answer: pinned whole, but not followed further.
ALSO_PINNED = (
    "services.adequacy.critical_load_gate",
    "services.adequacy.dc_backup",
    "services.adequacy.front",
    "services.adequacy.fuel_source",
    "services.adequacy.process_loss",
    "services.adequacy.ram_inputs",
    "services.adequacy.site_peak",
    "services.adequacy.sweep",
    "services.asset_schema.access",
    "services.asset_schema.derive",
    "services.asset_schema.schema",
    "services.campus_island_sync",
    "services.commercial.lp_bindings",
    "services.dc_layout",
    "services.flow_service",
    "services.growth_placeholders",
    "services.solver.battery_wear",
    "services.solver.built_rings",
    "services.solver.candidate_start",
    "services.solver.committable_ramp",
    "services.solver.link_ports",
    "services.solver.process_uc",
    "services.solver.whole_numbers",
    "services.study_chain.mix",
    "services.template_marker",
    "services.year_basis",
)
RULE_HELPERS = {
    "models.process_unit": (
        "CRITICALITY_TIERS",
        "RELIEF_COLUMNS",
        "RELIEF_RESPONSE_MAX_S",
    ),
    "services.solver.assumptions": (
        "_canonical_load_carrier_key",
        "_LOAD_ELECTRICAL_ALIASES",
        "_LOAD_HEAT_TOKENS",
        "_LOAD_HYDROGEN_TOKENS",
        "resolve_branch_outages",
    ),
    "services.adequacy.eh_study": ("critical_buses",),
    "services.adequacy.eh_readiness": ("_NOT_EQUIPMENT_KW",),
    "services.adequacy.scr_gate": ("_solved",),
    "services.process_products": ("is_product_bus", "_cell"),
    "services.solver.adequacy": ("_grid_imports",),
    "services.solver.envelope_floors": ("_flagged",),
    "services.solver.held_reserves": ("time_unchecked",),
    "services.solver.process_uc": ("_fallback_truthy", "flag_column", "process_mask"),
    "services.solver.split_storage": ("_tagged",),
    "services.vintage_service": ("get_all_bounds",),
}


def _file_names() -> tuple[str, ...]:
    from services import solve_capture
    from services.adequacy import ram_inputs

    return (*solve_capture.sidecars(), ram_inputs.CC_FILE, ram_inputs.MW_FILE)


def _bytes(project_dir: pathlib.Path, name: str) -> bytes | None:
    """The content of one file, None when it is not there; OSError when it is there and cannot be read."""
    from services import solve_capture, template_marker

    path = solve_capture._source(project_dir, name)
    if path is not None:
        return path.read_bytes()
    if name == template_marker.MARKER_FILE:
        there = template_marker.resolve(project_dir).state != template_marker.NONE
    else:
        there = os.path.lexists(project_dir / name)
    if there:
        raise OSError(f"{name} is there and is no readable file")
    return None


def files(project_dir, into=None) -> dict[str, str | None]:
    """Each file by name, with the sha256 of its bytes, ``ABSENT``, or None when it cannot be read. With ``into``, the
    same bytes are written there, for a run to read."""
    out: dict[str, str | None] = {}
    for name in _file_names():
        try:
            data = _bytes(pathlib.Path(project_dir), name)
        except OSError:
            out[name] = None
            continue
        out[name] = ABSENT if data is None else hashlib.sha256(data).hexdigest()
        if into is not None and data is not None:
            own = pathlib.Path(into) / name
            own.parent.mkdir(parents=True, exist_ok=True)
            own.write_bytes(data)
    return out


def _set_value(value: Any) -> str | None:
    """``value`` as it is hashed, None when the cell says nothing: saving a network fills a column with blanks and
    False, which changes no input. 0 is a value, and so is an infinity, which an import can hold."""
    value = value.item() if hasattr(value, "item") else value
    if value is None or value is False or value == "":
        return None
    if isinstance(value, (int, float)):
        return None if math.isnan(value) else float(value).hex()
    return str(value)


def outage_inputs(n) -> dict[str, dict]:
    """What a reliability run reads from the tables of ``n`` and the network fingerprint leaves out."""
    from services.adequacy.eh_columns import eh_columns_for

    found: dict[str, dict] = {}
    for c in n.components.values():
        for col in (*OUTAGE_COLUMNS, *eh_columns_for(c.name)):
            if col not in c.static.columns:
                continue
            cells = {
                str(k): v
                for k, x in c.static[col].items()
                if (v := _set_value(x)) is not None
            }
            if cells:
                found.setdefault(c.name, {})[col] = cells
    return found


def _plain(value: Any) -> Any:
    """``value`` as JSON gives it back after a save: names as texts, and each number as ``_set_value`` has it."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return _set_value(value)


def solved_sizes(n) -> dict:
    """What a solve wrote that a reliability run reads. A solve gives a part of a fixed size that size, or leaves 0
    there, and neither is news."""
    found: dict[str, Any] = {}
    for c in n.components.values():
        df = c.static
        for size in ("p_nom", "s_nom", "e_nom"):
            solved = f"{size}_opt"
            extendable = f"{size}_extendable"
            # Without the other two the column is no size that a solve gave.
            if not {solved, size, extendable} <= set(df.columns):
                continue
            of = zip(df.index, df[solved], df[size], df[extendable])
            rows = {
                str(k): _set_value(x)
                for k, x, fixed, free in of
                if free or x not in (0.0, fixed)
            }
            if rows:
                found.setdefault(c.name, {})[solved] = rows
    # The grid connection's size is the solved one only once there was a solve (``archetypes``).
    if n.is_solved and "Link" in found:
        found["solved"] = True
    if by_year := n.meta.get("vintage_results"):
        found["by_year"] = _plain(by_year)
    return found


def settings(config) -> dict:
    """The solver settings that are not the default. So a default an app update changes does not move this pin: one that
    changes a figure has to be in the code of ``RULE_MODULES``, or the update has to say so in another way."""
    default = dataclasses.asdict(type(config)())
    own = dataclasses.asdict(config)
    return {k: v for k, v in own.items() if v != default[k]}


def _or_none(read):
    """``read``, with None where its input cannot be read or holds what no digest can."""

    @functools.wraps(read)
    def tried(*args):
        try:
            return read(*args)
        except (
            OSError,
            ValueError,
            TypeError,
            RecursionError,
            OverflowError,
            LookupError,
            AttributeError,
        ):
            return None

    return tried


@_or_none
def grid_code(project_dir) -> dict | None:
    """The project's grid code: its ``id``, its ``profile`` and, for a profile of the project's own, the sha256 of its
    ``file``. None when it cannot be read."""
    from services import campus_electrical_service, grid_code_setting
    from services.study_chain import basis

    if not campus_electrical_service.CAMPUS_AVAILABLE:
        return None
    code = grid_code_setting.resolve_dir(project_dir)
    if code["missing"]:
        return None
    dirs = grid_code_setting.profile_dirs(project_dir)
    before = _own_profile(code["id"], dirs)
    profile = basis.load_project_profile(code["id"], dirs)
    if _own_profile(code["id"], dirs) != before:
        raise OSError("the grid code changed while it was read")
    return {"id": code["id"], "profile": profile, "file": before}


def _own_profile(name: str, dirs) -> str | None:
    """The digest of the bytes of the project's own profile ``name``, None for a shipped one."""
    try:
        from gridspine.schema.refusal import MAX_WRITTEN_CHARS
    except ImportError as exc:
        raise OSError(
            "a grid code needs the grid study engine, which this build does not have"
        ) from exc

    for path in (pathlib.Path(d) / f"{name}.yaml" for d in dirs):
        # The loader takes none that is larger, so it is not read at all.
        if path.exists() and path.stat().st_size > MAX_WRITTEN_CHARS:
            raise ValueError("the grid code file is too large")
    found = [data for d in dirs if (data := _bytes(d, f"{name}.yaml")) is not None]
    return hashlib.sha256(b"".join(found)).hexdigest() if found else None


def _code_pin(code: Mapping | None) -> str | None:
    """The project's own profile counts by its bytes, a shipped one by its content: an app update may change the shipped
    file without changing this profile."""
    from services import campus_electrical_service

    if code is None:
        # A build without the campus study makes no grid check, so no grid code changes its result.
        return None if campus_electrical_service.CAMPUS_AVAILABLE else NO_STUDY
    by = "file" if code["file"] else "profile"
    return _digest({"id": code["id"], by: code[by]})


@_or_none
def _digest(value: Any) -> str | None:
    """The digest of ``value``, None when it is None or holds what has no digest (an infinite number)."""
    return None if value is None else fingerprint(value)


def _of_constant(x: Any) -> Any:
    if isinstance(x, types.CodeType):
        return _of_code(x)
    if isinstance(x, frozenset):
        # A set has no order, and its own differs from one process to the next.
        return ["set", *sorted(map(repr, x))]
    return [type(x).__name__, repr(x)]


def _of_code(code: types.CodeType) -> list:
    """What ``code`` does, without where it stands in its file, so a comment or a moved function changes nothing."""
    names = (code.co_names, code.co_varnames, code.co_freevars, code.co_cellvars)
    return [
        code.co_name,
        code.co_code.hex(),
        code.co_exceptiontable.hex(),
        [code.co_argcount, code.co_posonlyargcount, code.co_kwonlyargcount],
        [code.co_flags, *map(list, names)],
        [_of_constant(x) for x in code.co_consts],
    ]


def _code_of(name: str) -> types.CodeType | None:
    """The compiled code of a module, None when there is no such module."""
    try:
        spec = importlib.util.find_spec(name)
    except ModuleNotFoundError:
        return None
    if spec is None or spec.loader is None:
        return None
    if not hasattr(spec.loader, "get_code"):
        # pytest loads a module named ``test_...`` in its own way, and gridspine has one.
        source = pathlib.Path(spec.origin).read_bytes()
        return compile(source, spec.origin, "exec", dont_inherit=True)
    return spec.loader.get_code(name)


def _imported(code: types.CodeType, package: str) -> set[str]:
    """The names that ``code`` of a module in ``package`` imports, also inside its functions: each module, and each name
    taken from one."""
    out, last, steps = set(), "", list(dis.get_instructions(code))
    for i, x in enumerate(steps):
        if x.opname == "IMPORT_NAME":
            # Before it stand how many levels up a relative import starts, and the names it takes.
            dots = "." * steps[i - 2].argval
            last = importlib.util.resolve_name(dots + x.argval, package)
            out.add(last)
        elif x.opname == "IMPORT_FROM":
            out.add(f"{last}.{x.argval}")
    for x in code.co_consts:
        if isinstance(x, types.CodeType):
            out |= _imported(x, package)
    return out


def _campus_study() -> dict[str, Any]:
    """The code of the campus study and of every module of its package that it reaches, and its data. Empty in a build
    without it."""
    found, left = {}, [CAMPUS_STUDY]
    package = CAMPUS_STUDY.split(".")[0]
    while left:
        name = left.pop()
        if name in found or name.split(".")[0] != package:
            continue
        code = _code_of(name)
        if code is not None:
            found[name] = _of_code(code)
            left += _imported(code, name.rpartition(".")[0])
    if found:
        data = importlib.resources.files(f"{package}.templates") / "data"
        for name in CAMPUS_DATA:
            found[name] = hashlib.sha256((data / name).read_bytes()).hexdigest()
    return found


@functools.cache
def rules() -> str:
    """The digest of the compiled code of ``RULE_MODULES``, ``DESIGN_MODULES``, ``ALSO_PINNED``, the campus study and ``RULE_HELPERS``,
    which the packaged app has too."""
    out = _campus_study()
    for name in (*RULE_MODULES, *DESIGN_MODULES, *ALSO_PINNED):
        out[name] = _of_code(_code_of(name))
    for name, used in RULE_HELPERS.items():
        module = importlib.import_module(name)
        for x in used:
            own = getattr(module, x)
            out[f"{name}.{x}"] = _of_constant(getattr(own, "__code__", own))
    return fingerprint(out)


def _of_context(ctx) -> dict[str, str | None]:
    return {
        OUTAGE_INPUTS: _digest(_or_none(outage_inputs)(ctx.network)),
        SOLVED_SIZES: _digest(_or_none(solved_sizes)(ctx.network)),
        SETTINGS: _digest(_or_none(settings)(ctx.solver_state["solver_config"])),
        SOLVE_RULES: _digest(_or_none(solve_rules.touching_in)(ctx)),
    }


class NotReadable(RuntimeError):
    """Something a run needs cannot be read, by name; no run starts on it. ``told``: the same for the user."""

    def __init__(self, text: str, told: str | None = None):
        super().__init__(text)
        self.told = told or f"{text[:1].upper()}{text[1:]}. Start the run again."


@dataclasses.dataclass(frozen=True)
class Taken:
    """What one run reads: private copies of the network and the solver settings, the grid code, the files in the
    folder they were copied to, and the digests of exactly these, which its steps pin. A run reads nothing else of the
    project: what it read there later could be another value than the one pinned."""

    network: Any
    solver_config: Any
    grid_code: Mapping[str, Any]
    network_fingerprint: str
    files: Mapping[str, str]
    pins: Mapping[str, str]


def take(ctx, project_dir, into) -> Taken:
    """Everything a run reads, at one moment: under the context's lock, each file read once and copied to the private
    folder ``into``. An edit after it leaves the result out of date."""
    from harness.runner import LOCK_TIMEOUT_SECONDS
    from services.adequacy.redundancy import _detach_solver_model
    from services.provenance_graph import runs

    if ctx.write_epoch.held_here():
        raise NotReadable("the project is inside a change that may yet be undone")
    if not ctx.mutation_lock.acquire(timeout=LOCK_TIMEOUT_SECONDS):
        raise NotReadable("the project is busy with another change")
    try:
        own = ctx.storage_dir and pathlib.Path(ctx.storage_dir).resolve()
        if own != pathlib.Path(project_dir).resolve():
            raise NotReadable("the open project is in another folder than the run's")
        found = files(project_dir, into)
        code, config = grid_code(project_dir), ctx.solver_state["solver_config"]
        pins = {**_of_context(ctx), GRID_CODE: _code_pin(code), RULES: rules()}
        net = runs.input_fingerprint(ctx, exact=False)
        missing = [k for k, v in {**found, **pins, "network": net}.items() if v is None]
        if missing:
            from services.integrated_design.words import CHANGED, CHANGED_PINS

            named = {
                k: CHANGED_PINS.get(k, CHANGED["network" if k == "network" else "file"])
                for k in missing
            }
            raise NotReadable(
                f"cannot be read: {', '.join(missing)}",
                f"This cannot be read in the project: {', '.join(dict.fromkeys(named.values()))}. Correct it, or "
                "restore the project from a copy, then start the run again.",
            )
        _detach_solver_model(ctx.network)
        own = copy.deepcopy(config)
        return Taken(ctx.network.copy(), own, code, net, found, pins)
    finally:
        ctx.mutation_lock.release()


def was_busy(found: Now) -> bool:
    """Whether a change or another read kept ``now`` from reading the project, which is open."""
    own = (OUTAGE_INPUTS, SOLVED_SIZES, SETTINGS, SOLVE_RULES)
    return found.network.note == study_chain.BUSY or all(found.pins[x] is None for x in own)  # fmt: skip


def now(project_dir, ctx=None) -> Now:
    """The project as it is, for ``store.read``. ``ctx`` is its open context, None when it is not open. It never waits:
    while a change is in flight, what the network holds is not known."""
    from services.provenance_graph import runs

    pins: dict[str, str | None] = dict.fromkeys(
        (OUTAGE_INPUTS, SOLVED_SIZES, SETTINGS, SOLVE_RULES)
    )
    if ctx is not None:
        before = study_chain._quiet(ctx), runs._stamp(ctx)
        if before[0] is not None:
            own = _of_context(ctx)
            if (study_chain._quiet(ctx), runs._stamp(ctx)) == before:
                pins = own
    return Now(
        network=study_chain.context_probe(ctx),
        files=files(project_dir),
        pins={**pins, GRID_CODE: _code_pin(grid_code(project_dir)), RULES: rules()},
    )
