# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
The PSS/E v35 study pack for one campus island hour (GC-04).

Written next to the campus bundle, in its own folder:

* ``<case>.raw`` (v35), ``<case>.seq`` (v35, maximum short-circuit case) and
  ``<case>.dyr`` (v35): the bundle's synchronous and grid records, plus WECC
  converter records for every grid-following converter;
* ``<case>.con``, ``.sub`` and ``.mon``: the contingency set given, or else
  the generated branch, unit and bus-section set;
* ``run_<case_id>.py``: one psspy script per test-battery case, written only
  for the aggregated plant (GC-01), or a detailed plant (GC-04b), which
  carries the PoC branch. Each writes, under ``results/``,
  ``<case_id>.out``, ``<case_id>.csv`` (battery contract
  :data:`PSSE_CONTRACT_VERSION`, ``connected`` included) and
  ``<case_id>.status.txt`` (failed status polls, text only); with them
  ``battery.json``, the battery the scripts run;
* ``ratings.json`` when ratings are given (GC-13);
* with system-event cases (DC 47, ``psse_system_cases``): ``dp_<label>.raw``,
  one RAW per dispatch point, each case's ``run_<case_id>.py`` and playback
  CSV, and ``system_cases.json``;
* ``README.md`` and ``manifest.json``.

The pack read-back (``readback.pack.judge_pack``) judges it as it does the
EMT pack (GC-27): the manifest names the pack, lists every other file with its
SHA-256 and carries their ``data_hash``.

A grid-following converter with no supplied dynamic parameters gets the
public generic WECC set (``templates/wecc_generic.py``, owner decision
GC04-DEFAULTS-1). Every value is assumed, each unit's assumed groups are
listed, and the pack is marked ``NOT_FOR_SUBMISSION``. The campus bundle's
own files are unchanged.

The manifest cites the GC-01 model set (``model_set_id``, ``data_hash``,
``variant``, ``model_hash``) only when one is given (GK S3), and every script
is checked against the manifest's file list (GK S1).
"""

import dataclasses
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from gridspine.handoff.contingencies import conmap_path, write_con, write_mon, write_sub
from gridspine.handoff.dyr_writer import (
    PIN_NOTE,
    PocBranch,
    converter_records,
    machine_records,
    source_reactances,
    unequal_dispatch,
)
from gridspine.handoff.psse_system_cases import (
    ASSUMED,
    CONL_SPLIT,
    GRID_CORNERS,
    ISLANDED,
    QUANTITIES,
    SYSTEM_EVENT_CALLS,
    DispatchPoint,
    case_grids,
    case_outputs,
    check_caps,
    check_cases,
    dispatch_ids,
    not_held,
    whole_gensets,
    write_system_scripts,
)
from gridspine.handoff.psspy_scripts import PENDING as PSSPY_NOTE
from gridspine.handoff.psspy_scripts import (
    RESULTS_DIR,
    STATUS_SIDECAR,
    check_script,
    write_scripts,
)
from gridspine.handoff.raw_writer import (
    ZX_PU,
    _bus_numbers,
    fault_bypasses,
    raw_elements,
    shunts_manifest,
    shunts_readme,
    write_raw,
)
from gridspine.handoff.seq_writer import NOT_WRITTEN, write_seq
from gridspine.handoff.test_battery import (
    C_BRACKET_NOTE,
    RATINGS_JSON,
    battery_json,
    build_battery,
    check_plant_ratings,
    file_sha256,
    files_hash,
    ratings_json,
)
from gridspine.ingest.pandapower_source import registry_from_net
from gridspine.schema.chain import chain_record
from gridspine.schema.contracts import ContractError
from gridspine.schema.model_set import manifest as model_set_manifest
from gridspine.schema.switches import refuse_built
from gridspine.static.cable_r import OPERATING_WRITTEN, PSSE_SPLIT, export_note
from gridspine.static.contingency_set import (
    branch_contingencies,
    bus_section_contingencies,
    unit_contingencies,
)
from gridspine.templates.unit_params import IBR_PARAMS, REECC1_ONLY, WECC_GROUP_PARAMS
from gridspine.templates.wecc_generic import (
    BLOCKS,
    NOT_FOR_SUBMISSION,
    SOURCE,
    converter_set,
    groups,
    load_generic,
)
from gridspine.templates.wecc_generic import (
    PATH as GENERIC_PATH,
)

VERSION = 35
#: The battery contract version the pack's scripts write (GC-12): version 2,
#: since each script polls ``connected``; caller-given ``cases`` must be built at it.
PSSE_CONTRACT_VERSION = "2"
SUBDIR = "psse_v35"
#: the manifest's ``pack`` / ``pack_version``, as the read-back knows them (GC-27)
PACK = "psse"
PACK_VERSION = "1"
BATTERY_JSON = "battery.json"
#: What a pack says when a genset has no governor, or no dynamic model at all.
INCOMPLETE = (
    "This pack is incomplete. {}A run can look plausible and still be wrong. Its island cases give no "
    "frequency result until {} data is added."
)
NO_GOVERNOR = "No governor is written for {}, so its engine keeps a constant power. "
NO_DYNAMICS = (
    "No dynamic model is written for {}: the campus file gives it no island data. "
)
#: the manifest's ``system_cases`` and ``dispatch_points``, repeated as a hashed file
SYSTEM_JSON = "system_cases.json"
#: the pack's .dyr as the system scripts read it
SYSTEM_DYR = "dispatch_points.dyr"
MANIFEST = "manifest.json"
RESULTS_NOTE = (
    f"Each run_<case>.py writes <case>.out, <case>.csv and <case>.status.txt under "
    f"`{RESULTS_DIR}/` beside itself (it creates the folder). Leave them there: the "
    f"read-back judges this pack from `{RESULTS_DIR}/`, one result per battery case in "
    f"`{BATTERY_JSON}`, and checks every file above against its SHA-256 in `{MANIFEST}`."
)
#: Why the README lists a series capacitor's bypass branch (``fault_bypasses``).
_BYPASS_NOTE = (
    "Our fault levels short this capacitor (IEC 60909-0 neglects a series capacitor "
    "with a voltage-limiting device in parallel); the RAW and .seq keep it in, bypass "
    "open, as in steady state. A PSS/E fault run should close this bypass branch."
)
BUSR_NOTE = "BUSR = BUS2, BUS1→BUS2 export: pending verification on first PSS/E load"
#: The .mon voltage band. The campus carries no planning band of its own, so
#: the pack uses this one and lists it as assumed.
MON_BAND_PU = (0.90, 1.10)
MON_ASSUMED = (
    ".mon: voltage band 0.90-1.10 pu (assumed; no planning band in the campus data)"
)
#: The test battery's grid zero sequence when the caller gives no cases: the
#: same Z0 = Z1 the .seq assumes for the grid, and X0/R0 at the grid's largest X/R.
BATTERY_ASSUMED = (
    "test battery: grid |Z0|/|Z1| = 1.0 (as the .seq's grid X0 = X1)",
    "test battery: grid X0/R0 = the grid's largest X/R",
    f"test battery: {C_BRACKET_NOTE}; c_min from the PoC kV (GC-14)",
)
#: GC-14: the psspy Thevenin source carries IEC 60909 c; older packs did not say.
C_NOTE = (
    "The psspy scripts' Thevenin source is |Z| = c·Un²/Sk'' with c_max = 1.1 on the "
    "Sk-min corners and c_min on the Sk-max corners. Packs written before GC-14 used "
    "c = 1 (Sk-min |Z| 10 % lower); regenerate them."
)
#: GC-04 PR6: the README says which transformer convention this pack uses, since
#: the manifest has no writer-version field to tell old packs apart.
TRAFO_NOTE = (
    "Transformer R/X are written at the winding's own voltage and PSS/E applies "
    "WINDV2² itself. Packs written before this fix carry an impedance too high by "
    "WINDV2² for every transformer with an LV tap or an LV rating off its bus "
    "voltage; regenerate them."
)
_SCRIPTS_NEED_PLANT = (
    "psspy scripts not written: the SMIB cases need the aggregated plant's PoC branch and "
    "machine (GC-01)"
)
_REPCA1_NEEDS_PLANT = (
    "plant controller (REPCA1) not written: no aggregated plant (GC-01) is given; a pack "
    "written by the campus bundle has none yet (issue 04c)"
)
#: The head line of a .dyr record: bus number, 'MODEL', 'ID'.
_DYR_HEAD = re.compile(r"^\s*(\d+)\s+'[^']*'\s+'([^']*)'")
#: how a load case changes its load, per kind (D3, D4)
_LOAD_NOTES = {
    "load_step": "one step of constant-MVA PL at t_event_s",
    "load_playback": "zero-order hold: constant-MVA PL is set to each sample and held "
    "to the next; the last holds to t_end_s",
}
#: the conl split by part, in percent
_SPLIT = tuple(zip(("PI", "PY", "QI", "QY"), CONL_SPLIT))
_BASE_UNVERIFIED = "base unverified: no public PSS/E document was cited for it"
#: Campus unit kinds behind a converter (a load, a genset and a UPS are not).
CONVERTER_KINDS = ("bess", "pv", "wind", "fuel_cell")
_COLUMNS = ["mbase_mva", *IBR_PARAMS, *REECC1_ONLY, *WECC_GROUP_PARAMS]


@dataclasses.dataclass(frozen=True)
class Plant:
    """
    The aggregated plant (GC-01): its converter's unit id and PoC branch.
    It takes the REPCA1 record, and the psspy scripts drive it.

    A detailed plant (GC-04b) names its converters in ``members``; ``unit_id``
    is then the plant's name. Every member gets a gain-shared REPCA1 on
    ``branch`` (``dyr_writer.share_repca1``), the scripts step all of them,
    and the status poll covers all of them.
    """

    unit_id: str
    branch: PocBranch
    members: tuple = ()

    @property
    def machine_ids(self) -> tuple:
        """The plant's converters: the members, or the aggregated machine."""
        return tuple(self.members) or (self.unit_id,)


def grid_following(campus, unit_id) -> bool:
    """
    A converter the campus bundle leaves without a dynamic record: not a
    genset or UPS, and not grid-forming (the bundle's own rule).
    """
    if unit_id not in campus.units.index:
        return False
    if campus.units.at[unit_id, "kind"] not in CONVERTER_KINDS:
        return False
    block = campus.island["units"].get(unit_id)
    return block is None or block.get("control") not in ("gfm_droop", "gfm_vsm")


#: What the README says of a pack with a genset (DC 47, issue 83)
ZX_NOTE = (
    "Each genset's ZX in a RAW is the X''d of its record in the .dyr. PSS/E requires the two to "
    "match (SPP Model Development Procedure Manual v9.0, XSOURCE Table). That X''d is the "
    "campus's xd_pp. The manual asks for the unsaturated value, and the campus does not state "
    "whether it is the saturated or the unsaturated one. ZR is 0 (assumed)."
)


def _dyr_heads(dyr_lines) -> set:
    """The ``(bus, id)`` of every machine with a record in ``dyr_lines``."""
    return {
        (int(h[1]), h[2].strip())
        for h in (_DYR_HEAD.match(ln) for ln in dyr_lines)
        if h is not None
    }


def _incomplete(campus, dyr_lines) -> dict:
    """
    What the gensets of ``dyr_lines`` lack, by unit: a machine without a governor record (``no_governor``) and
    a genset without a machine record (``no_dynamics``), with the pack's words for it. Empty when none lacks any.
    """
    models = {}
    for ln in dyr_lines:
        if h := _DYR_HEAD.match(ln):
            models.setdefault((int(h[1]), h[2].strip()), set()).add(ln.split("'")[1])
    kinds = campus.units["kind"].to_dict()
    no_governor, no_dynamics = [], []
    for uid, num, mid, *_ in machine_records(campus.net):
        own = models.get((num, mid.strip()), set())
        if "GENSAL" in own:
            if not own & {"DEGOV1", "GGOV1", "TGOV1"}:
                no_governor.append(uid)
        elif kinds.get(uid) == "genset":
            no_dynamics.append(uid)
    if not no_governor and not no_dynamics:
        return {}
    said = (NO_GOVERNOR.format(", ".join(no_governor)) if no_governor else "") + (
        NO_DYNAMICS.format(", ".join(no_dynamics)) if no_dynamics else ""
    )
    needs = " and ".join(
        ["the supplier's governor"] * bool(no_governor)
        + ["the island"] * bool(no_dynamics)
    )
    return {
        **({"no_governor": no_governor} if no_governor else {}),
        **({"no_dynamics": no_dynamics} if no_dynamics else {}),
        "why": INCOMPLETE.format(said, needs),
    }


def _no_record(campus, dyr_lines):
    """
    Every RAW machine with no record in the pack's .dyr, with the reason read
    from the campus data: not a campus unit (a compensator such as a STATCOM),
    a grid-forming converter, or a unit of a kind that got none.
    """
    heads = _dyr_heads(dyr_lines)
    out = []
    for uid, num, mid, _mbase, _sync in machine_records(campus.net):
        if (num, mid.strip()) in heads:
            continue
        block = campus.island["units"].get(uid) or {}
        if uid not in campus.units.index:
            why = "not a campus unit (a compensator such as a STATCOM): no dynamic model supplied"
        elif block.get("control") in ("gfm_droop", "gfm_vsm"):
            why = (
                f"grid-forming converter ({block['control']}): no generic grid-forming model; "
                "its parameters are in the campus bundle's GFM table (gfm_models.csv) only"
            )
        else:
            why = f"{campus.units.at[uid, 'kind']}: no dynamic record supplied"
        out.append({"unit": uid, "bus": num, "id": mid.strip(), "reason": why})
    return out


def _following(campus, records) -> list:
    """The units of ``records`` that get WECC converter records in the .dyr."""
    return [
        uid
        for uid, *_, synchronous in records
        if not synchronous and grid_following(campus, uid)
    ]


def _battery_cases(net):
    g = net.ext_grid.iloc[0]
    for col in ("rx_max", "rx_min"):
        if not float(g[col]) > 0:
            raise ContractError(
                f"psse pack: the grid's {col}={float(g[col])!r} must be > 0 to build the test battery"
            )
    # rx_max/rx_min belong to the max/min short-circuit cases, not an ordered range
    xr_min, xr_max = sorted((1.0 / float(g["rx_max"]), 1.0 / float(g["rx_min"])))
    cases = build_battery(
        float(g["s_sc_min_mva"]),
        float(g["s_sc_max_mva"]),
        xr_min,
        xr_max,
        z0_over_z1=1.0,
        x0_over_r0=xr_max,
        contract_version=PSSE_CONTRACT_VERSION,
    )
    return cases, list(BATTERY_ASSUMED)


def _contingency_set(campus):
    return pd.concat(
        [
            branch_contingencies(campus.net),
            unit_contingencies(registry_from_net(campus.net)),
            bus_section_contingencies(campus.net),
        ],
        ignore_index=True,
    )


def _dispatch_raw(label) -> str:
    return f"dp_{label}.raw"


def _write_dispatch_raw(point, label, path, title, xdpp) -> None:
    try:
        write_raw(
            point.net,
            path,
            title=f"{title} dispatch point {label}",
            f_hz=float(point.net.f_hz),
            version=VERSION,
            xdpp=xdpp,
        )
    except ContractError as exc:
        raise ContractError(f"dispatch point {label}: {exc}") from exc


def _shared_records(net) -> dict:
    """
    What the pack's one .dyr shares with a RAW, whatever the hour: buses,
    machines with their MBASE, and branches. A status is the RAW's own.
    """
    raw = raw_elements(net)
    return {
        "frequency": {float(net.f_hz)},
        "bus": set(_bus_numbers(net).items()),
        "machine": {
            (uid, num, mid.strip(), mbase)
            for uid, num, mid, mbase, _sync in machine_records(net)
        },
        "branch": set(raw.branches),
    }


def _check_source(c, point) -> None:
    """Refuse a playback whose series is not of its dispatch point's hour and solve."""
    for name, what in (
        ("period", "period"),
        ("hour", "hour"),
        ("network_sha256", "solve (network_sha256)"),
    ):
        mine, own = getattr(c.source, name), getattr(point, name)
        if mine != own:
            raise ContractError(
                f"system case {c.case_id}: source.{name}: the series is of {what} {mine}, "
                f"and dispatch point {c.dispatch_point} of {own}"
            )


def _check_corners(cases, dispatch_points) -> None:
    """
    Refuse an event that runs at one grid corner without saying why the other is
    not run, and one that says so beside a case at that corner. An islanding that
    leaves no load and no machine on the grid runs at the minimum corner only, and
    :data:`ISLANDED` is the reason.
    """
    events = {}
    for c in cases:
        if _off_the_grid(c, dispatch_points[c.dispatch_point].campus.net):
            for field, ok in (
                ("grid_corner", c.grid_corner == "minimum"),
                ("other_corner_not_run", not c.other_corner_not_run),
            ):
                if not ok:
                    raise ContractError(
                        f"system case {c.case_id}: {field}: an islanding runs at the "
                        f"minimum corner only: {ISLANDED}"
                    )
            continue
        event = (c.kind, c.dispatch_point, c.target, *c.params.items())
        event += (c.clear_branch, c.playback, c.t_event_s, c.t_end_s)
        events.setdefault(event, []).append(c)
    for same in events.values():
        both = {c.grid_corner for c in same} == set(GRID_CORNERS)
        for c in same:
            if both and c.other_corner_not_run:
                raise ContractError(
                    f"system case {c.case_id}: other_corner_not_run: a case at the "
                    f"{_other(c)} corner is in this pack"
                )
            if not both and not c.other_corner_not_run:
                raise ContractError(
                    f"system case {c.case_id}: other_corner_not_run: no case runs this "
                    f"event at the {_other(c)} corner; say why"
                )


def _other(c) -> str:
    return next(corner for corner in GRID_CORNERS if corner != c.grid_corner)


def _not_run(c, net) -> dict | None:
    """The grid corner ``c``'s event is not run at, with the reason; None when a case runs there."""
    why = ISLANDED if _off_the_grid(c, net) else c.other_corner_not_run
    return {"grid_corner": _other(c), "not_run": why} if why else None


def check_system_request(
    campus,
    case,
    sync_lines,
    *,
    plant=None,
    battery=None,
    system_cases=None,
    dispatch_points=None,
    chain_fingerprint=None,
    chain_stage=None,
) -> tuple:
    """
    ``(system cases, {raw: RawIds})`` of a pack for these ``write_psse_pack``
    inputs (``battery`` its ``cases``), or a ContractError. Every refusal of the
    system cases is here, so a writer calls it before its first file.

    Each dispatch point given is used and each one used is given; a case's RAW
    is its point's ``dp_<label>.raw``; the point's buses, machines and branches
    are the pack's, whose .dyr the cases share; a machine channel has a record
    in that .dyr; and no id is a battery case's, no file name already the pack's.
    """
    refuse_built(campus)
    chain_record("psse pack", chain_fingerprint, chain_stage)
    if (system_cases is None) != (dispatch_points is None):
        raise ContractError(
            "psse pack: give system_cases and their dispatch_points together, or neither"
        )
    if system_cases is None:
        return (), {}
    if not isinstance(dispatch_points, Mapping):
        raise ContractError(
            "psse pack: dispatch_points must map each dispatch point to its "
            f"DispatchPoint, got {type(dispatch_points).__name__}"
        )
    cases = check_caps(system_cases, dispatch_points, "psse pack")
    for label, point in dispatch_points.items():
        if not isinstance(point, DispatchPoint):
            raise ContractError(
                f"dispatch point {label}: {type(point).__name__} is not a DispatchPoint"
            )
    for c in cases:
        if c.dispatch_point not in dispatch_points:
            raise ContractError(
                f"system case {c.case_id}: dispatch_point: {c.dispatch_point!r} is not "
                "one of the pack's dispatch points"
            )
        if c.raw != _dispatch_raw(c.dispatch_point):
            raise ContractError(
                f"system case {c.case_id}: raw: {c.raw!r} is not "
                f"{_dispatch_raw(c.dispatch_point)!r}, its dispatch point's RAW"
            )
        if c.source is not None:
            _check_source(c, dispatch_points[c.dispatch_point])
    unused = sorted(set(dispatch_points) - {c.dispatch_point for c in cases}, key=str)
    if unused:
        raise ContractError(
            f"psse pack: no system case uses dispatch point(s) {unused}"
        )
    own, ids, xdpp = _shared_records(campus.net), {}, source_reactances(sync_lines)
    for label, point in ((k, p.campus) for k, p in dispatch_points.items()):
        ids[_dispatch_raw(label)] = dispatch_ids(point, label)
        for what, records in _shared_records(point.net).items():
            differ = sorted(records ^ own[what], key=str)
            if differ:
                raise ContractError(
                    f"dispatch point {label}: its {what} records differ from the pack's "
                    f"at {differ}; the cases share the pack's .dyr"
                )
        _write_dispatch_raw(
            point, label, os.devnull, case, xdpp
        )  # its own refusals, now
    cases = check_cases(cases, dyr=SYSTEM_DYR, ids=ids)
    _check_corners(cases, dispatch_points)
    records = machine_records(campus.net)
    following = set(_following(campus, records))
    recorded = _dyr_heads(sync_lines) | {
        (num, mid.strip()) for uid, num, mid, *_ in records if uid in following
    }
    if plant is None:
        battery = ()
    elif battery is None:
        battery, _notes = _battery_cases(campus.net)
    battery_ids = {b.case_id for b in battery}
    for c in cases:
        for ch in c.channels:
            if QUANTITIES[ch.quantity].element != "bus" and ch.element not in recorded:
                raise ContractError(
                    f"system case {c.case_id}: channel {ch.name}: machine "
                    f"{ch.element!r} has no record in the pack's .dyr; there is no "
                    "dynamic model to record"
                )
        if c.case_id in battery_ids:
            raise ContractError(
                f"system case {c.case_id}: case_id: is also a battery case of this pack"
            )
        if c.raw.casefold() == f"{case}.raw".casefold():
            raise ContractError(
                f"system case {c.case_id}: raw: {c.raw!r} is the pack's own RAW"
            )
    return cases, ids


def _write_system(out, cases, dispatch_points, ids, dyr, title, xdpp) -> tuple:
    """
    Write the dispatch points' RAWs and the cases' scripts and playback CSVs
    into ``out``; return ``(files written, manifest keys)``.
    """
    points = {}
    for label, point in dispatch_points.items():
        raw = _dispatch_raw(label)
        _write_dispatch_raw(point.campus, label, out / raw, title, xdpp)
        points[label] = {
            "raw": raw,
            "sha256": file_sha256((out / raw).read_bytes()),
            "period": point.period,
            "hour": point.hour,
            "network_sha256": point.network_sha256,
            "gensets": [dataclasses.asdict(g) for g in point.gensets],
            "not_held": not_held(point.campus, xdpp) + whole_gensets(point),
        }
    # the pack's .dyr under a fixed name: its own holds the campus's, which stays out of a script
    (out / SYSTEM_DYR).write_bytes((out / dyr).read_bytes())
    written = write_system_scripts(cases, out, dyr=SYSTEM_DYR, ids=ids)
    rows = {
        c.case_id: _case_row(
            c,
            out,
            points[c.dispatch_point],
            dispatch_points[c.dispatch_point].campus,
            ids,
        )
        for c in cases
    }
    new = [*ids, *(f for names in written.values() for f in names)]
    new += [SYSTEM_DYR, SYSTEM_JSON]
    return new, {"dispatch_points": points, "system_cases": rows}


def _off_the_grid(c, net) -> bool:
    """Whether ``c`` opens a branch and leaves no load and no machine of ``net`` on the grid."""
    if c.kind != "islanding":
        return False
    cut, held, _path = _opened(net, c.target)
    return bool(cut) and not held


def _opened(net, opened) -> tuple:
    """
    What the RAW branch ``opened`` leaves behind when it opens: the in-service
    buses the grid no longer reaches; the buses it still reaches that hold an
    in-service load or a machine other than the grid's own; and the branches of
    a shortest other path between its two ends, empty when there is none.
    """
    raw = raw_elements(net)
    live = {b for b, (on, _kv) in raw.buses.items() if on}
    links = [
        (i, j, ckt)
        for (i, j, ckt), on in raw.branches.items()
        if on and {i, j} <= live and (i, j, ckt) != opened and (j, i, ckt) != opened
    ]

    def paths(starts):
        found, wave = {b: [] for b in starts}, list(starts)
        for b in wave:
            for link in links:
                if b in link[:2]:
                    (far,) = {*link[:2]} - {b}
                    if far not in found:
                        found[far] = [*found[b], link]
                        wave.append(far)
        return found

    grid = {b for (b, _), m in raw.machines.items() if m.kind == "swing" and m.on}
    reached = set(paths(grid & live))
    holds = {b for (b, _), (on, _pl) in raw.loads.items() if on}
    holds |= {b for (b, _), m in raw.machines.items() if m.on and m.kind != "swing"}
    path = paths([opened[0]]).get(opened[1], [])
    return sorted(live - reached), sorted(holds & reached), path


#: Said of an opening that cuts no bus off; ``_event_name`` reads it.
_NO_ISLAND = "forms no island"


def _buses(nums) -> str:
    return f"bus{'es' if len(nums) > 1 else ''} {', '.join(map(str, nums))}"


def _case_notes(c, campus, ids) -> list:
    """What the reader of the case's results must know about its event."""
    from gridspine.handoff.campus_bundle import steam_partner  # noqa: PLC0415 (cycle)

    notes = []
    if c.kind == "islanding":
        cut, held, path = _opened(campus.net, c.target)
        other = f"branch {', '.join(map(str, path))}" if path else "another grid source"
        if not cut:
            notes.append(
                f"opening {c.target} {_NO_ISLAND}; the site stays connected through {other}"
            )
        elif held:
            notes.append(
                f"opening {c.target} cuts off {_buses(cut)}; {_buses(held)} "
                f"stay{'s' if len(held) == 1 else ''} connected to the grid"
            )
    if c.kind == "unit_trip":
        machines = raw_elements(campus.net).machines
        name = machines[c.target].name
        other = steam_partner(campus, name)
        at = next((k for k, m in machines.items() if m.name == other and m.on), None)
        if at is not None:
            notes.append(
                f"{name} is one machine of a combined-cycle unit; its other machine "
                f"{other} (bus {at[0]}, id '{at[1]}') stays connected"
            )
    if c.kind == "bus_fault" and ids[c.raw].fault_bypasses:
        notes.append(
            "series-capacitor bypass branch(es) "
            f"{', '.join(map(str, ids[c.raw].fault_bypasses))} are closed for the fault "
            "and reopened after it"
        )
    return notes


def _case_row(c, out, point, campus, ids) -> dict:
    row = {
        "kind": c.kind,
        "event": SYSTEM_EVENT_CALLS[c.kind][1],
        "notes": _case_notes(c, campus, ids),
        "dispatch_point": c.dispatch_point,
        "raw": c.raw,
        "target": list(c.target),
        "params": dict(c.params),
        "t_event_s": c.t_event_s,
        "t_end_s": c.t_end_s,
        "clear_branch": None if c.clear_branch is None else list(c.clear_branch),
        "channels": [
            {"name": ch.name, "unit": ch.unit}
            | ({"base": None, "base_note": _BASE_UNVERIFIED} if ch.unit == "pu" else {})
            for ch in c.channels
        ],
        "outputs": case_outputs(c),
        "grid_corner": c.grid_corner,
        "other_corner": _not_run(c, campus.net),
        "grid": [
            dataclasses.asdict(g) | {"z1_pu": list(g.z1_pu)}
            for g in case_grids(c, ids[c.raw])
        ],
        "playback": None,
        "assumed": [
            f"{n['element']} {n['field']}: {n['reason']}"
            for n in point["not_held"]
            if n["handling"] == ASSUMED
        ],
    }
    if c.playback_file:
        row["playback"] = {
            "file": c.playback_file,
            "sha256": file_sha256((out / c.playback_file).read_bytes()),
            "samples": len(c.playback),
            # a step of its own: the dispatch point's load to the first sample
            "first_step_mw": c.playback[0][1],
            "source": dataclasses.asdict(c.source),
        }
    if c.kind in _LOAD_NOTES:
        row["load_change"] = _LOAD_NOTES[c.kind]
        row["conl_split_pct"] = dict(_SPLIT)
    return row


def write_psse_pack(
    out,
    campus,
    case,
    sync_lines,
    grid_machine,
    *,
    plant=None,
    cases=None,
    contingency_set=None,
    model_set=None,
    variant=None,
    generic=None,
    ratings=None,
    system_cases=None,
    dispatch_points=None,
    chain_fingerprint=None,
    chain_stage=None,
) -> dict:
    """
    Write the pack into ``out`` and return its manifest (also written as
    ``manifest.json``).

    ``campus`` is the hour's campus (its ``net`` already set to the hour);
    ``sync_lines`` the bundle's synchronous and grid ``.dyr`` records;
    ``grid_machine`` the grid's ``(bus, id)``. ``plant`` (a ``Plant``) is the
    aggregated plant; ``cases`` the test battery (default: built from the
    grid's short-circuit range); ``contingency_set`` the ``.con`` input
    (default: the generated set); ``model_set``/``variant`` the GC-01 model
    set to cite; ``generic`` the generic WECC set (default: ``load_generic()``).
    ``ratings`` (a ``test_battery.PackRatings``, GC-13) is written to
    ``ratings.json`` and its keys repeated in the manifest, as the EMT pack
    does; read-back then judges on them. Ratings that are not the campus's
    declared plant ratings are refused before anything is written
    (``test_battery.check_plant_ratings``, GC-28), and so is a ``plant``
    other than the campus's declared one.

    ``system_cases`` (``psse_system_cases.SystemCase``, DC 47) come with
    ``dispatch_points``, ``{label: DispatchPoint}``: each label's network is
    written to ``dp_<label>.raw``, the RAW its cases run on, with the pack's
    ``.dyr``. The manifest's ``system_cases`` and ``dispatch_points`` are
    present only then, and ``system_cases.json`` repeats them. The dispatch
    points share ``sync_lines``: the caller drafts records that hold for all of
    them (``campus_bundle`` refuses others). ``chain_fingerprint`` (64 lower-case hex digits) is
    repeated in the manifest when given.

    The manifest names the pack (``pack``, ``pack_version``), lists every file
    but itself with its SHA-256 and carries their ``data_hash``
    (``test_battery.files_hash``); with scripts it holds ``battery.json``, the
    battery the scripts run, at the pack's contract version (GC-27).
    """
    refuse_built(campus)
    if (model_set is None) != (variant is None):
        raise ContractError(
            "psse pack: give the GC-01 model_set and its variant together, or neither"
        )
    if ratings is not None:
        check_plant_ratings(ratings, campus)
        declared = getattr(campus, "plant", None)
        if (
            plant is not None
            and declared is not None
            and plant.unit_id != declared.unit_id
        ):
            raise ContractError(
                f"The pack models plant unit {plant.unit_id}, but its ratings are this campus's "
                f"plant, unit {declared.unit_id}. Model the campus's declared plant, or "
                "correct the campus."
            )
    names = {ext: f"{case}.{ext}" for ext in ("raw", "seq", "dyr", "con", "sub", "mon")}
    sys_cases, raw_ids = check_system_request(
        campus,
        case,
        sync_lines,
        plant=plant,
        battery=cases,
        system_cases=system_cases,
        dispatch_points=dispatch_points,
        chain_fingerprint=chain_fingerprint,
        chain_stage=chain_stage,
    )
    xdpp = source_reactances(sync_lines)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    net = campus.net
    f_hz = float(net.f_hz)

    write_raw(
        net,
        out / names["raw"],
        title=f"{case} PSS/E v35 pack",
        f_hz=f_hz,
        version=VERSION,
        xdpp=xdpp,
    )
    seq_notes = write_seq(
        campus, out / names["seq"], version=VERSION, case="max", f_hz=f_hz
    )
    bypasses = fault_bypasses(net)
    raw_r_note = export_note(net, f"RAW branch R is {OPERATING_WRITTEN}; {PSSE_SPLIT}")

    generic = load_generic() if generic is None else generic
    records = machine_records(net)
    machines = {uid: (num, mid, mbase) for uid, num, mid, mbase, _ in records}
    rows, assumed = {}, []
    for uid in _following(campus, records):
        battery = campus.units.at[uid, "kind"] == "bess"
        is_plant = plant is not None and uid in plant.machine_ids
        rows[uid] = {"mbase_mva": machines[uid][2]} | converter_set(
            generic, battery, is_plant
        )
        assumed.append(
            {
                "unit": uid,
                "models": list(
                    dict.fromkeys(BLOCKS[g][2] for g in groups(battery, is_plant))
                ),
                "source": SOURCE,
                "from": GENERIC_PATH.name,
            }
        )
    for uid in plant.machine_ids if plant is not None else ():
        if uid not in rows:
            raise ContractError(
                f"psse pack: plant unit {uid!r} is not a grid-following converter of this campus"
            )
    ibr = pd.DataFrame.from_dict(rows, orient="index").reindex(columns=_COLUMNS)
    poc = {u: plant.branch for u in plant.machine_ids} if plant is not None else None
    plants = (
        {plant.unit_id: plant.members} if plant is not None and plant.members else None
    )
    conv_lines, _, repc = converter_records(
        net, ibr, version=VERSION, poc=poc, plants=plants
    )
    plant_assumed = unequal_dispatch(net, plants)
    with open(out / names["dyr"], "w", newline="\n") as f:
        f.write("".join(f"{ln}\n" for ln in [*sync_lines, *conv_lines]))
    no_record = _no_record(campus, [*sync_lines, *conv_lines])

    cs = _contingency_set(campus) if contingency_set is None else contingency_set
    con_skipped = write_con(cs, net, out / names["con"])
    write_sub(net, out / names["sub"])
    write_mon(out / names["mon"], *MON_BAND_PU)

    conmap_name = conmap_path(names["con"]).name if len(cs) > len(con_skipped) else None
    files = [
        *names.values(),
        *([conmap_name] if conmap_name else []),
        "README.md",
    ]
    scripts, outputs, battery_notes = {}, {}, []
    if plant is not None:
        if cases is None:
            cases, battery_notes = _battery_cases(net)
        ids = plant.machine_ids
        _busr, bus1, bus2, ckt = repc[ids[0]]
        num, mid, _mbase = machines[ids[0]]
        mbase = sum(machines[u][2] for u in ids)  # the plant rating
        # the machines the RAW models for the plant, polled for connected (GK A P3);
        # each plant converter is one RAW machine record
        plant_machines = [(n, i) for u, n, i, _m, _s in records if u in ids]
        if len(plant_machines) != len(ids):
            raise ContractError(
                f"psse pack: plant {plant.unit_id!r} has {len(plant_machines)} RAW machine "
                f"records for {len(ids)} converters; each must be exactly one"
            )
        plant_machines = [machines[u][:2] for u in ids]  # plant_machine first
        grid_mbase = next(
            (
                m
                for n, i, m in machines.values()
                if grid_machine is not None and (n, i) == tuple(grid_machine)
            ),
            None,
        )
        if grid_mbase is None:
            raise ContractError(
                f"psse pack: grid machine {grid_machine!r} is not a machine of the RAW"
            )
        scripts = write_scripts(
            cases,
            out,
            raw=names["raw"],
            seq=names["seq"],
            dyr=names["dyr"],
            poc_bus=bus2,
            poc_kv=float(net.bus.at[plant.branch.grid_bus, "vn_kv"]),
            grid_machine=tuple(grid_machine),
            grid_mbase_mva=grid_mbase,
            f0_hz=f_hz,
            plant_branch=(bus2, bus1, ckt),  # measured at the PoC (GK A2)
            plant_machine=(num, mid),
            plant_mbase_mva=mbase,
            contract_version=PSSE_CONTRACT_VERSION,
            status_machines=plant_machines,
            plant_machines=plant_machines if plant.members else None,
            fault_bypasses=[(i, j, ckt) for _, i, j, ckt in bypasses],
        )
        outputs = {
            cid: [
                f"{RESULTS_DIR}/{n}"
                for n in (
                    f"{cid}.out",
                    f"{cid}.csv",
                    STATUS_SIDECAR.format(case_id=cid),
                )
            ]
            for cid in scripts
        }
        files += sorted(scripts.values())
        (out / BATTERY_JSON).write_text(
            battery_json(cases, PSSE_CONTRACT_VERSION), encoding="utf-8", newline="\n"
        )
        files.append(BATTERY_JSON)
        allowed = set(files) | {f for pair in outputs.values() for f in pair}
        for c in cases:
            check_script((out / scripts[c.case_id]).read_text(), allowed, c.channels)

    if ratings is not None:
        (out / RATINGS_JSON).write_text(
            ratings_json(ratings), encoding="utf-8", newline="\n"
        )
        files.append(RATINGS_JSON)
    system = {}
    cited = chain_record("psse pack", chain_fingerprint, chain_stage)
    if sys_cases:
        new, system = _write_system(
            out, sys_cases, dispatch_points, raw_ids, names["dyr"], case, xdpp
        )
        files += new
        for label, point in dispatch_points.items():
            notes = unequal_dispatch(point.campus.net, plants)
            if notes:
                system["dispatch_points"][label]["plant_assumed"] = notes
        (out / SYSTEM_JSON).write_text(
            json.dumps(system | cited, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    manifest = {
        "pack": PACK,
        "pack_version": PACK_VERSION,
        "case": case,
        "psse_version": VERSION,
        "not_for_submission": NOT_FOR_SUBMISSION if assumed else None,
        "files": files,
        "outputs": outputs,
        "assumed": assumed,
        "seq": {
            "not_written": [n for n in seq_notes if NOT_WRITTEN in n],
            "assumed": [n for n in seq_notes if NOT_WRITTEN not in n],
        },
        **(
            {"raw_cable_r": raw_r_note} if raw_r_note else {}
        ),  # LG-05: only then, so bytes stay
        **(
            {
                "fault_bypasses": [
                    {"capacitor": n, "i": i, "j": j, "bypass_ckt": c}
                    for n, i, j, c in bypasses
                ]
            }
            if bypasses
            else {}
        ),
        **(
            {
                "raw_genset_zx": [
                    {"bus": num, "id": mid, "zx_pu": x}
                    for (num, mid), x in xdpp.items()
                ]
            }
            if xdpp
            else {}
        ),
        **shunts_manifest(net),
        "dyr": {"not_written": no_record},
        "contingencies": {
            "written": int(len(cs)) - len(con_skipped),
            "not_written": list(con_skipped),
            "label_map": conmap_name,
        },
        "scripts_not_written": None if plant is not None else _SCRIPTS_NEED_PLANT,
        "plant_controller_not_written": None
        if plant is not None
        else _REPCA1_NEEDS_PLANT,
        "battery_assumed": battery_notes,
        **({"plant_assumed": plant_assumed} if plant_assumed else {}),
        "mon_assumed": MON_ASSUMED,
        "pending_verification": [PIN_NOTE, BUSR_NOTE, PSSPY_NOTE],
    }
    if scripts:
        # a pack declares a contract version only with the scripts that write it (GK A2 T1)
        manifest["contract_version"] = PSSE_CONTRACT_VERSION
    if model_set is not None:
        manifest["model_set"] = model_set_manifest(model_set, variant)
    if ratings is not None:
        manifest.update(ratings.as_dict())
    manifest.update(system)
    if incomplete := _incomplete(campus, sync_lines):  # only then, so bytes stay
        manifest["incomplete"] = incomplete
    manifest.update(cited)
    (out / "README.md").write_text(_readme(manifest), encoding="utf-8")
    # every file but the manifest, hashed from its bytes on disk (GC-27)
    manifest["files"] = {f: file_sha256((out / f).read_bytes()) for f in files}
    manifest["data_hash"] = files_hash(manifest["files"])
    (out / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _cell(v) -> str:
    """One Markdown table cell: a ``|`` in a unit name is escaped."""
    return str(v).replace("|", "\\|")


def _event_name(row) -> str:
    """A case row's kind for a reader; an opening that forms no island is none."""
    if row["kind"] == "islanding" and any(_NO_ISLAND in n for n in row["notes"]):
        return "branch opening"
    return row["kind"]


def _system_readme(m) -> list:
    """The README's system-case sections; nothing without system cases."""
    if "system_cases" not in m:
        return []
    cases, points = m["system_cases"], m["dispatch_points"]
    split = ", ".join(f"{k} {v:g} %" for k, v in _SPLIT)
    lines = [
        "## System-event cases",
        "",
        f"Each case runs on its own dispatch point's RAW with `{SYSTEM_DYR}`, the pack's .dyr under a fixed name. Its script "
        f"writes under `{RESULTS_DIR}/`; no check of the test battery judges these results.",
        "",
        "| Case | Kind | RAW | Grid corner | Target | Parameters | Channels | Assumed inputs |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for cid, c in cases.items():
        params = [f"{k} = {v:g}" for k, v in c["params"].items()]
        if c["clear_branch"]:
            params.append(f"clears by tripping {tuple(c['clear_branch'])}")
        if c["playback"]:
            p = c["playback"]
            params.append(
                f"{p['samples']} samples from `{p['file']}` (SHA-256 {p['sha256']})"
            )
            src = p["source"]
            params.append(
                f"load {src['load']}, period {src['period']} hour {src['hour']}, "
                f"{src['length_s']:g} s from {src['start_s']:g} s of the {src['kind']} "
                f"{src['digest']}; first sample {p['first_step_mw']:+g} MW"
            )
        cells = [
            f"`run_{cid}.py`",
            _event_name(c),
            f"`{c['raw']}`",
            c["grid_corner"],
            tuple(c["target"]) if len(c["target"]) > 1 else c["target"][0],
            "; ".join(params) or "none",
            ", ".join(f"{ch['name']} [{ch['unit']}]" for ch in c["channels"]),
            f"{len(c['assumed'])}, listed below" if c["assumed"] else "none",
        ]
        lines.append("| " + " | ".join(_cell(v) for v in cells) + " |")
        if c["other_corner"]:
            o = c["other_corner"]
            blank = ["not run", *cells[1:3], o["grid_corner"], cells[4], o["not_run"]]
            lines.append("| " + " | ".join(_cell(v) for v in blank) + " | | |")
    lines += [
        "",
        f"Every pu channel: {_BASE_UNVERIFIED}.",
        "",
        "### Events",
        "",
        *(
            f"- {kind}: {note}"
            for kind, note in {c["kind"]: c["event"] for c in cases.values()}.items()
        ),
        *(f"- **{cid}**: {n}" for cid, c in cases.items() for n in c["notes"]),
        "",
        "### Grid",
        "",
        "Each case runs at the grid corner its row names, and each event at both corners "
        "unless the table says why one is not run. An islanding that leaves no load and no "
        "machine on the grid runs at the minimum corner only. The corner is the dispatch point's own "
        "minimum or maximum short-circuit power Sk'', with the R/X and the voltage factor c of "
        "that corner; "
        f"each script replaces the RAW's own grid impedance ({ZX_PU:g} pu) with the one below. "
        "Voltage and angle changes are usually worse on a weak grid; fault current and the "
        "stability of grid-forming converters can be worse on a strong one.",
        "",
        *(
            f"- `{raw}`, {corner} corner, bus {g['bus']}, id '{g['mid']}': Sk'' {g['sk_mva']:g} MVA, R/X "
            f"{g['r_over_x']:g}, c {g['c']:g}: Z1 = {g['z1_pu'][0]:.6g} + "
            f"j{g['z1_pu'][1]:.6g} pu on {g['mbase_mva']:g} MVA"
            for (raw, corner), grid in {
                (c["raw"], c["grid_corner"]): c["grid"] for c in cases.values()
            }.items()
            for g in grid
        ),
        "",
        "### Loads",
        "",
        f"Every script converts the loads with conl: {split}. The constant-MVA part PL is "
        "then 0, and the reactive part is constant admittance. A load step or playback "
        "sample sets PL, so it is that many MW of constant MVA on top of the converted load.",
        "",
    ]
    if any(c["playback"] for c in cases.values()):
        lines += [
            "A playback is a zero-order hold: PL is set to each sample and held to the next; "
            "the last sample holds to the end of the run. Each sample is the series' MW minus "
            "the target load's MW at the dispatch point, so the first sample is a step of its "
            "own; the table gives it. The series is of the dispatch point's own hour and solve.",
            "",
        ]
    lines += [
        "### Values the dispatch points do not hold",
        "",
        "PSS/E reads a blank RAW field as its own default, so each RAW states a value here. "
        "A starting value is solved by the power flow. An assumed value is an input: a "
        "machine with an assumed 0 Mvar gives no reactive support before the event, so the "
        "voltages the case starts from can differ from the real plant's. A "
        "converter's source impedance ZR, ZX is assumed too; of a genset's, only ZR is (see "
        "Genset source impedance).",
        "",
    ]
    for label, p in points.items():
        lines += [f"`{p['raw']}` (dispatch point {label}):", ""]
        lines += [
            f"- {n['element']} {n['field']}: {n['reason']} ({n['handling']})"
            if n["handling"] != ASSUMED
            else f"- {n['element']} {n['field']}: {n['reason']}"
            for n in p["not_held"]
        ]
        lines += [f"- {n}" for n in p.get("plant_assumed", [])]
        lines.append("")
    lines += [
        "The dispatch-point RAWs carry no harmonic-filter shunts, as the pack's own RAW.",
        "",
    ]
    return lines


def _readme(m) -> str:
    lines = [f"# {m['case']}: PSS/E v{m['psse_version']} study pack", ""]
    if "incomplete" in m:
        lines += [f"**{m['incomplete']['why']}**", ""]
    if m["not_for_submission"]:
        mark = m["not_for_submission"]
        lines += [f"**{mark[:1].upper()}{mark[1:]}.**", ""]
    lines += ["## Files", "", *(f"- `{f}`" for f in [*m["files"], MANIFEST]), ""]
    if m["outputs"]:
        lines += ["## Results", "", RESULTS_NOTE, ""]
    if m["contingencies"]["label_map"]:
        lines += [
            f"The contingencies in the .con are labelled C0001, C0002 and so on. "
            f"`{m['contingencies']['label_map']}` turns each label back into its contingency id.",
            "",
        ]
    if "model_set" in m:
        ms = m["model_set"]
        lines += [
            "## Model set (GC-01)",
            "",
            f"- model_set_id: `{ms['model_set_id']}`",
            f"- data_hash: `{ms['data_hash']}`",
            f"- variant: `{ms['variant']}`",
            f"- model_hash: `{ms['model_hash']}`",
            "",
        ]
    if "chain_fingerprint" in m:
        lines += [
            "## Study chain",
            "",
            f"- record: the {m['chain_stage']} stage's",
            f"- fingerprint: `{m['chain_fingerprint']}`",
            "",
        ]
    lines += _system_readme(m)
    lines += shunts_readme(m)
    lines += ["## Assumed values", ""]
    lines += [
        f"- {a['unit']}: {', '.join(a['models'])}, every value {a['source']} "
        f"(generic WECC set, `{a['from']}`)"
        for a in m["assumed"]
    ] or ["- none"]
    lines += [f"- .seq: {n.removeprefix('seq: ')}" for n in m["seq"]["assumed"]]
    lines += [f"- {n}" for n in m["battery_assumed"]]
    lines += [f"- {n}" for n in m.get("plant_assumed", [])]
    lines.append(f"- {m['mon_assumed']}")
    lines += ["", "## Not written", ""]
    not_written = [f".seq: {n.removeprefix('seq: ')}" for n in m["seq"]["not_written"]]
    not_written += [
        f".dyr: {d['unit']} (bus {d['bus']}, id '{d['id']}'): {d['reason']}"
        for d in m["dyr"]["not_written"]
    ]
    not_written += [
        f".con: {cid} (compound)" for cid in m["contingencies"]["not_written"]
    ]
    if m["scripts_not_written"]:
        not_written.append(m["scripts_not_written"])
    if m["plant_controller_not_written"]:
        not_written.append(m["plant_controller_not_written"])
    lines += [f"- {n}" for n in not_written] or ["- nothing"]
    if m.get("fault_bypasses"):
        lines += ["", "## Series capacitors bypassed for faults", ""]
        lines += [
            f"- {b['capacitor']}: bypass branch {b['i']}-{b['j']} circuit "
            f"'{b['bypass_ckt']}'. {_BYPASS_NOTE}"
            for b in m["fault_bypasses"]
        ]
    lines += [
        "",
        "## Pending verification",
        "",
        *(f"- {n}" for n in m["pending_verification"]),
        "",
        "## Transformer impedance",
        "",
        TRAFO_NOTE,
        "",
        *(
            ["## Genset source impedance", "", ZX_NOTE, ""]
            if "raw_genset_zx" in m
            else []
        ),
        "## Thevenin source voltage factor c",
        "",
        C_NOTE,
        "",
    ]
    return "\n".join(lines)
