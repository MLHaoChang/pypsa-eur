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
* ``grid_code``: the project's grid code, as its id and the content of its profile.
* ``rules``: the code of the reliability engine, which has no version of its own.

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

#: The digest of a file that is not there.
ABSENT = "absent"
OUTAGE_INPUTS, SETTINGS = "outage_inputs", "settings"
SOLVED_SIZES = "solved_sizes"
GRID_CODE, RULES = "grid_code", "rules"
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
            "battery_relief",
            "grid_connection",
            "copt",
            "critical_feeders",
            "link_supply",
            "lole_verdict",
            "occurrence",
            "rare_outages",
            "assumed_ranges",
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
        )
    ),
    "services.adequacy.board_faults",
    # It drafts the electrical model and runs the study.
    "services.campus_electrical_service",
)
#: The campus study, with every module of gridspine that it reaches, and the data it takes equipment values from. The
#: grid codes are not among them: the project's own code is a pin.
CAMPUS_STUDY = "gridspine.drivers.campus_study"
CAMPUS_DATA = ("campus_assets.yaml", "wecc_generic.yaml")
#: The functions and constants the engine uses of modules that do much else, so an edit elsewhere in them changes nothing.
RULE_HELPERS = {
    "models.process_unit": ("RELIEF_COLUMNS", "RELIEF_RESPONSE_MAX_S"),
    "services.solver.assumptions": (
        "_canonical_load_carrier_key",
        "_LOAD_ELECTRICAL_ALIASES",
        "_LOAD_HEAT_TOKENS",
        "_LOAD_HYDROGEN_TOKENS",
    ),
    "services.adequacy.eh_study": ("critical_buses",),
    "services.adequacy.eh_readiness": ("_NOT_EQUIPMENT_KW",),
    "services.adequacy.scr_gate": ("_solved",),
    "services.process_products": ("is_product_bus", "_cell"),
    "services.solver.adequacy": ("_grid_imports",),
    "services.solver.envelope_floors": ("_flagged",),
    "services.solver.process_uc": ("_fallback_truthy",),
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
            if solved not in df.columns:
                continue
            of = zip(df.index, df[solved], df[size], df[f"{size}_extendable"])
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


def grid_code(project_dir) -> dict | None:
    """The project's grid code: its ``id`` and its ``profile``. None when it cannot be read."""
    from services import campus_electrical_service, grid_code_setting
    from services.study_chain import basis

    if not campus_electrical_service.CAMPUS_AVAILABLE:
        return None
    code = grid_code_setting.resolve_dir(project_dir)
    if code["missing"]:
        return None
    try:
        profile = basis.load_project_profile(
            code["id"], grid_code_setting.profile_dirs(project_dir)
        )
    except (OSError, ValueError, TypeError, RecursionError):
        return None
    return {"id": code["id"], "profile": profile}


def _digest(value: Any) -> str | None:
    """The digest of ``value``, None when it is None or holds what has no digest (an infinite number)."""
    try:
        return None if value is None else fingerprint(value)
    except (ValueError, TypeError, RecursionError):
        return None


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
    """The digest of the compiled code of ``RULE_MODULES``, ``DESIGN_MODULES``, the campus study and ``RULE_HELPERS``,
    which the packaged app has too."""
    out = _campus_study()
    for name in (*RULE_MODULES, *DESIGN_MODULES):
        out[name] = _of_code(_code_of(name))
    for name, used in RULE_HELPERS.items():
        module = importlib.import_module(name)
        for x in used:
            own = getattr(module, x)
            out[f"{name}.{x}"] = _of_constant(getattr(own, "__code__", own))
    return fingerprint(out)


def _of_context(ctx) -> dict[str, str | None]:
    return {
        OUTAGE_INPUTS: _digest(outage_inputs(ctx.network)),
        SOLVED_SIZES: _digest(solved_sizes(ctx.network)),
        SETTINGS: _digest(settings(ctx.solver_state["solver_config"])),
    }


class NotReadable(RuntimeError):
    """Something a run needs cannot be read, by name; no run starts on it."""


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
        found = files(project_dir, into)
        code, config = grid_code(project_dir), ctx.solver_state["solver_config"]
        pins = {**_of_context(ctx), GRID_CODE: _digest(code), RULES: rules()}
        net = runs.input_fingerprint(ctx, exact=False)
        missing = [k for k, v in {**found, **pins, "network": net}.items() if v is None]
        if missing:
            raise NotReadable(f"cannot be read: {', '.join(missing)}")
        _detach_solver_model(ctx.network)
        own = copy.deepcopy(config)
        return Taken(ctx.network.copy(), own, code, net, found, pins)
    finally:
        ctx.mutation_lock.release()


def now(project_dir, ctx=None) -> Now:
    """The project as it is, for ``store.read``. ``ctx`` is its open context, None when it is not open. It never waits:
    while a change is in flight, what the network holds is not known."""
    from services.provenance_graph import runs

    pins: dict[str, str | None] = dict.fromkeys((OUTAGE_INPUTS, SOLVED_SIZES, SETTINGS))
    if ctx is not None:
        before = study_chain._quiet(ctx), runs._stamp(ctx)
        if before[0] is not None:
            own = _of_context(ctx)
            if (study_chain._quiet(ctx), runs._stamp(ctx)) == before:
                pins = own
    return Now(
        network=study_chain.context_probe(ctx),
        files=files(project_dir),
        pins={**pins, GRID_CODE: _digest(grid_code(project_dir)), RULES: rules()},
    )
