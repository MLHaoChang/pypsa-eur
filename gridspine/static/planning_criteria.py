"""Planning-criteria contingencies: emergency ratings and the two-stage check.

Planning criteria of the SAGC type go past plain N-1 on normal ratings: right
after an outage a branch may run up to its EMERGENCY rating, and once the
automatic controls have acted it must be back within its NORMAL rating. This
module judges each contingency of a set (branch, unit, bus section) in those
two stages, on one hour already on the net.

**Emergency ratings** are optional per element, as net columns beside the
normal ones: ``line.max_i_ka_emergency`` (kA) and ``trafo.sn_mva_emergency``
(MVA). Absent or NaN means none is given, and stage 1 then uses the normal
rating, which is conservative; the row says how many branches had none.
``validate_emergency_ratings`` refuses a figure below the normal one, at or
below zero, or present but not finite. Loading is ``branch_loading_pct``'s
definition (the larger of both ends) with the emergency figure in place of the normal one
(``emergency_loading_pct``), ``df`` and ``parallel`` kept.

**Stage 1**, right after the outage: taps and shunts as they were, thermal
only, every in-service branch against its emergency rating.

**Stage 2**, after the remedial controls the caller names (``Controls``):
on-load tap changers and switched shunts on automatic control. They walk
(``remedial_walk``) one step at a time from where they were: each pass tries
+-1 step on every named control in sorted order and keeps the best move by
``campus_taps._better`` on ``(voltage excursion, worst overload above normal,
steps moved)``; a move that does not converge is rejected, and the walk
stops when no move improves or after ``TAP_ROUNDS`` x the total step range.
The net is then judged on NORMAL ratings and the voltage band: with a
grid-code ``profile``, each bus's continuous ``voltage_bands`` entry for
its nominal kV, else the assumed band; each row and the report say which.

**Redispatch** (``Controls.redispatch``, optional): after the tap and
shunt walk, while a branch is still above its normal rating,
``redispatch_walk`` moves balanced pairs of named units, one up and one
down by ``redispatch_step_mw`` clipped to both units' ``min_p_mw``/
``max_p_mw`` headroom, so the slack takes only the change in losses. Each
pass keeps the pair with the lowest (voltage excursion, worst overload)
(ties: lower priority sum, then names, then MW moved), at most ``REDISPATCH_MAX_SOLVES`` solves; a row left
overloaded names why (a unit at its limit, no pair improving, the cap). It
is not cost-optimal (no OPF), and the slack is never a redispatch unit.
With none named, no redispatch is modelled and every stage-2 row says so.

**Bus sections** (``contingency_set.bus_section_contingencies``): the bus and
everything on it go out. The load and generation lost are reported, on the
section and on any bus left unsupplied, so a bus loss cannot read benign
because its load vanished; the lost generation is picked up by the slack.

**N-M-1 and N-1-1** (``contingency_set.n_m_1_contingencies`` /
``n_1_1_contingencies``): the first branch goes out, the named controls walk
to re-adjust, then the second goes out and the two stages are judged as for
any outage. In this static model the two kinds share these mechanics; they
differ only in which branches may go out first. ``max_compound`` caps each
compound kind to its first rows in id order; the report counts what it
skipped, and a kind with skipped rows never summarises as ``pass``.

**Angle limit** (``AngleLimit``, an argument, not a grid-code key): the
largest voltage-angle difference across each named branch (its two
terminals, net of a transformer's phase shift) or named bus pair (raw), on
the stage-1 state. With no pairs named, every in-service branch is
measured; the outaged branch (the standing angle across its open breaker)
only when named. No limit gives ``unknown``, never ``pass``.

An outage that leaves any other bus unsupplied is ISLANDED, as in
``static/contingency.py``: not solved, both stages ``not_solved``, and the
note names the buses cut off.

THE stage-order guard is ``check_net_carries_hour``, as in ``screen_n1``. The
caller's net is never mutated: everything happens on deep copies.

Allowed to import pandapower (``static/``); never pypsa.
"""
import copy
import dataclasses
import math
import time

import numpy as np
import pandapower as pp
import pandas as pd
from pandapower.pypower.idx_brch import SHIFT
from pandapower.topology import unsupplied_buses

from gridspine.schema.contingency import (
    COMPOUND_SEPARATORS,
    PLANNING_RESULT_COLUMNS,
    validate_contingency_set,
    validate_planning_results,
)
from gridspine.schema.contracts import ContractError
from gridspine.schema.dispatch import validate_dispatch, validate_loads
from gridspine.static.campus_taps import STEP_TOL, TAP_ROUNDS, V_TOL, _better, excursion
from gridspine.static.contingency import (
    LOADING_MAX_PCT,
    V_MAX_PU,
    V_MIN_PU,
    BaseCaseNotConverged,
    branch_loading_pct,
)
from gridspine.static.contingency_set import BRANCH_TABLE, branch_contingencies, take_out
from gridspine.static.loadflow import branch_keys, check_net_carries_hour
from gridspine.templates.grid_codes import (
    ANGLE_LIMIT_MAX_DEG,
    band_for,
    validate_profile,
)

LINE_EMERGENCY = "max_i_ka_emergency"
TRAFO_EMERGENCY = "sn_mva_emergency"

NO_REDISPATCH = "no redispatch modelled"
NO_CONTROLS = "no remedial controls named; " + NO_REDISPATCH
NO_CONTROLS_ON = "no named remedial control in service; " + NO_REDISPATCH
#: The most load flows stage-2 redispatch solves per walk; past it the walk
#: stops and the row says "solve cap reached".
REDISPATCH_MAX_SOLVES = 200
#: A pair move smaller than this (MW, after clipping to headroom) is not tried.
REDISPATCH_EPS_MW = 1e-3

PLANNING_LEDGER = (
    "stage 1 judges thermal loading only, right after the outage with taps and "
    "shunts as they were, against each branch's emergency rating; where none "
    "is given, against its normal rating (conservative)",
    "loading is the from/HV-side definition of static/contingency.py; the "
    "emergency figure replaces the normal one, df and parallel kept",
    f"stage 2 judges loading against the normal rating and each bus voltage against "
    "the selected grid-code profile's continuous voltage band for its nominal kV "
    f"(v_min/v_max; v_max_30min is not judged), else the assumed [{V_MIN_PU}, {V_MAX_PU}] pu "
    "band of static/contingency.py; the report names the profile, or says assumed, "
    "and counts the buses on each; the profile's campus_voltage (the design "
    "band for buses inside a campus) is not applied by this screen; "
    "after the named on-load tap changers and switched shunts walk one step at "
    "a time to lower (voltage excursion, worst overload, steps moved)",
    "without a redispatch control stage 2 models no redispatch: a branch above "
    "its normal rating that taps and shunts cannot relieve fails stage 2",
    "with redispatch named (Controls.redispatch), after the tap and shunt walk and "
    "only while a branch is above its normal rating, balanced pairs of named units "
    "move, one up and one down by the same MW: the step, clipped to both units' "
    "headroom within min_p_mw/max_p_mw on the hour's dispatch; each pass keeps the "
    "pair that lowers (voltage excursion, worst overload) most (ties: lower priority "
    "sum, then names, then MW moved), at most "
    f"{REDISPATCH_MAX_SOLVES} solves (REDISPATCH_MAX_SOLVES); it is not cost-optimal "
    "(no OPF), and the slack is never a redispatch unit; stage 1 and the angle check "
    "are judged before the judged outage's walk, so for N-1-1 and N-M-1 they follow "
    "the re-adjustment between outages, redispatch included",
    "a bus-section loss takes out the bus and everything on it; the load and "
    "generation lost (p_mw x scaling) are reported, and the lost generation is "
    "picked up by the slack",
    "generation lost counts each unit's injection clipped at 0: a charging storage "
    "unit lost is neither generation nor load lost; its removed draw is named in the "
    "note and the load flow runs with it out",
    "an outage that leaves any other bus unsupplied is islanded: not solved, "
    "both stages not_solved",
    "N-M-1 and N-1-1 share mechanics in this static model: the first branch "
    "goes out, the named controls re-adjust, then the second goes out; they "
    "differ only in which branches may go out first (a maintenance list or any)",
    "max_compound keeps the first rows of each compound kind in contingency_id "
    "order, so a small cap covers the lexically first outages only; the rest "
    "are skipped, counted in the report, and the kind's summary is then "
    "incomplete, never pass",
    "the angle check is judged on the stage-1 state (taps and shunts barely "
    "move angles); with no pairs named, every in-service branch is measured, "
    "and the outaged branch (the standing angle across its open breaker) only "
    "when named; across a transformer the angle is net of its phase shift "
    "(vector group and phase-shifting tap); a named (bus, bus) pair is measured "
    "raw, since it may span several transformers; a pair with a bus out of "
    "service is skipped and named in the note; no limit set gives unknown, "
    "never pass",
    "the angle limit is the angle_limit argument, else the grid-code profile's "
    "angle_limit_deg (a code figure as basis sagc, an assumed one as assumed, an "
    "extracted one as assumed and named unconfirmed on each judged row), with the "
    "profile named in the reference; the report says which was used; pairs are "
    "only ever an argument",
)

ANGLE_BASES = frozenset({"assumed", "sagc"})


@dataclasses.dataclass(frozen=True)
class Controls:
    """The remedial controls stage 2 may move: on-load tap changers by their
    branch id (``"{hv_bus}-{lv_bus}-{ckt}"``, as ``branch_contingencies``
    names them), switched shunts by ``net.shunt`` name, and redispatch units
    as ``(gen or sgen name, priority)`` moved in balanced pairs of up to
    ``redispatch_step_mw`` (``redispatch_walk``)."""
    oltc: tuple = ()
    switched_shunts: tuple = ()
    redispatch: tuple = ()
    redispatch_step_mw: float | None = None


def _finite_number(v) -> bool:
    """A real, finite number; bool and strings are not."""
    return not isinstance(v, bool) and isinstance(v, (int, float, np.integer, np.floating)) \
        and math.isfinite(float(v))


@dataclasses.dataclass(frozen=True)
class AngleLimit:
    """The voltage-angle limit across a branch or bus pair, in degrees.
    ``basis`` is ``"assumed"`` or ``"sagc"``; ``"sagc"`` names the public
    SAGC clause in ``reference`` (one built from a profile reads
    ``"<profile>: <clause>"``). ``deg`` is bounded 0 < deg < 90, as the
    profile key ``angle_limit_deg`` is. ``pairs`` holds branch ids and (bus, bus)
    name pairs; empty means every in-service branch on the net. A branch
    pair is measured net of a transformer's phase shift; a (bus, bus) pair
    is measured raw, since it may span several transformers, so name a
    shifted transformer by its branch id."""
    deg: float
    basis: str
    reference: str = ""
    pairs: tuple = ()

    def __post_init__(self):
        d = self.deg
        if not _finite_number(d):
            raise ContractError(f"angle limit must be a finite number of degrees, got {d!r}")
        if float(d) <= 0.0:
            raise ContractError(f"angle limit must be > 0 degrees, got {d!r}")
        if float(d) >= ANGLE_LIMIT_MAX_DEG:
            raise ContractError(f"angle limit must be an angle below {ANGLE_LIMIT_MAX_DEG:g} degrees, got {d!r}")
        if self.basis not in ANGLE_BASES:
            raise ContractError(f"angle limit basis must be one of {sorted(ANGLE_BASES)}, got {self.basis!r}")
        if self.basis == "sagc" and not (isinstance(self.reference, str) and self.reference.strip()):
            raise ContractError("an angle limit on basis 'sagc' needs the SAGC clause in reference")
        for p in self.pairs:
            if not (isinstance(p, str) or (isinstance(p, tuple) and len(p) == 2
                                           and all(isinstance(b, str) for b in p))):
                raise ContractError(f"angle pair must be a branch id or a (bus, bus) tuple, got {p!r}")

    def ledger(self) -> dict:
        return {"deg": float(self.deg), "basis": self.basis, "reference": self.reference}


# ---------------------------------------------------------------------------
# emergency ratings
# ---------------------------------------------------------------------------

def _branch_ids(net) -> list:
    """Branch ids in ``branch_keys`` order (lines, transformers, then series
    capacitors). The per-branch loading arrays (``_branches_on``,
    ``branch_loading_pct``) cover the lines and transformers only, so a
    position below their length is the same branch in both; a capacitor has
    no rating in the net and is not loading-judged."""
    keys = branch_keys(net)
    return [f"{f}-{t}-{c}" for f, t, c in zip(keys["from_bus"], keys["to_bus"], keys["ckt"])]


def _branches_on(net) -> np.ndarray:
    return np.concatenate([net.line["in_service"].to_numpy(dtype=bool),
                           net.trafo["in_service"].to_numpy(dtype=bool)])


def _emergency(net) -> np.ndarray:
    """Emergency ratings in ``branch_keys`` order, NaN where none is given."""
    def column(table, col):
        if col not in table.columns:
            return np.full(len(table), np.nan)
        return pd.to_numeric(table[col], errors="coerce").to_numpy(dtype=float)
    return np.concatenate([column(net.line, LINE_EMERGENCY), column(net.trafo, TRAFO_EMERGENCY)])


def validate_emergency_ratings(net) -> None:
    """Refuse an emergency rating below the normal one, at or below zero, or
    present but not finite; equal to the normal rating is allowed."""
    names = _branch_ids(net)
    nl = len(net.line)
    for table, col, normal, offset in ((net.line, LINE_EMERGENCY, "max_i_ka", 0),
                                       (net.trafo, TRAFO_EMERGENCY, "sn_mva", nl)):
        if col not in table.columns:
            continue
        norm = table[normal].to_numpy(dtype=float)
        for pos, v in enumerate(table[col].tolist()):
            if v is None or (not isinstance(v, str) and pd.isna(v) and not np.isinf(v)):
                continue
            what = f"{names[offset + pos]} ({col} = {v!r})"
            if isinstance(v, bool) or not isinstance(v, (int, float, np.integer, np.floating)) \
                    or not math.isfinite(float(v)):
                raise ContractError(f"emergency rating must be a finite number: {what}")
            if float(v) <= 0.0:
                raise ContractError(f"emergency rating must be > 0: {what}")
            if float(v) < norm[pos]:
                raise ContractError(f"emergency rating below the normal rating {norm[pos]:g}: {what}")


def emergency_loading_pct(net, i_from_ka, i_hv_ka, i_to_ka, i_lv_ka) -> np.ndarray:
    """``branch_loading_pct`` against each branch's emergency rating, its
    normal rating where none is given: max_i_ka_emergency for a line,
    sn_mva_emergency for a transformer."""
    normal = branch_loading_pct(net, i_from_ka, i_hv_ka, i_to_ka, i_lv_ka)
    rated = np.concatenate([net.line["max_i_ka"].to_numpy(dtype=float),
                            net.trafo["sn_mva"].to_numpy(dtype=float)])
    emerg = _emergency(net)
    return normal * rated / np.where(np.isnan(emerg), rated, emerg)


def _rating_note(net) -> str:
    """The row's "no emergency rating given (k of n branches)", over the
    branches in service after its outage; empty when every one has one."""
    on = _branches_on(net)
    k = int((on & np.isnan(_emergency(net))).sum())
    return f"no emergency rating given ({k} of {int(on.sum())} branches)" if k else ""


# ---------------------------------------------------------------------------
# solving one state
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class _State:
    loading: np.ndarray        # normal-rating loading, %, per branch (NaN out of service)
    emergency: np.ndarray      # emergency-rating loading, %
    vm: dict                   # {bus name: vm_pu} of the buses judged


def _solve(net, judged) -> _State | None:
    try:
        pp.runpp(net)
    except pp.LoadflowNotConverged:
        return None
    line, trafo = net.res_line, net.res_trafo
    amps = [t[c].to_numpy(dtype=float) for t, c in
            ((line, "i_from_ka"), (trafo, "i_hv_ka"), (line, "i_to_ka"), (trafo, "i_lv_ka"))]
    on = _branches_on(net)
    loading = np.where(on, branch_loading_pct(net, *amps), np.nan)
    emergency = np.where(on, emergency_loading_pct(net, *amps), np.nan)
    vm = {str(net.bus.at[b, "name"]): float(net.res_bus.at[b, "vm_pu"]) for b in judged}
    if any(not math.isfinite(v) or v <= 0.0 for v in vm.values()):
        return None
    return _State(loading, emergency, vm)


def _worst(values: np.ndarray, ids: list):
    if np.isnan(values).all():
        return 0.0, ""
    k = int(np.nanargmax(values))
    return float(values[k]), ids[k]


def _verdict(pct: float) -> str:
    return "pass" if pct <= LOADING_MAX_PCT else "fail"


# ---------------------------------------------------------------------------
# stage 2: the remedial walk
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class _Knob:
    """One named control: ``net[table].at[index, column]`` moves in lo..hi."""
    name: str
    table: str
    index: int
    column: str
    lo: int
    hi: int

    def get(self, net) -> int:
        return int(net[self.table].at[self.index, self.column])

    def put(self, net, value) -> None:
        net[self.table].at[self.index, self.column] = value

    def in_service(self, net) -> bool:
        return bool(net[self.table].at[self.index, "in_service"])


def _knobs(work, controls: Controls, trafo_pos: dict) -> list:
    """The named controls as ``_Knob``s, in sorted name order."""
    knobs = []
    for name in sorted(controls.oltc):
        if name not in trafo_pos:
            raise ContractError(f"OLTC {name!r} is not a transformer on the net")
        i = trafo_pos[name]
        lo, hi, pos = (work.trafo.at[i, c] for c in ("tap_min", "tap_max", "tap_pos"))
        if not all(isinstance(v, (int, float, np.integer, np.floating)) and math.isfinite(float(v))
                   for v in (lo, hi, pos)):
            raise ContractError(f"OLTC {name!r} has no tap range (tap_min, tap_max, tap_pos)")
        if work.trafo.get("tap_changer_type", pd.Series(dtype=object)).get(i) != "Ratio":
            # pandapower 3 leaves a tap without a changer type inert (raw_writer reads it the same way)
            raise ContractError(f"OLTC {name!r} has no tap_changer_type 'Ratio': its taps would not act")
        knobs.append(_Knob(name, "trafo", i, "tap_pos", int(lo), int(hi)))
    shunt_idx = {str(work.shunt.at[i, "name"]): i for i in work.shunt.index}
    for name in sorted(controls.switched_shunts):
        if name not in shunt_idx:
            raise ContractError(f"switched shunt {name!r} is not on the net")
        i = shunt_idx[name]
        for col in ("step", "max_step"):
            v = work.shunt.at[i, col]
            if not _finite_number(v):
                raise ContractError(f"switched shunt {name!r} has no finite {col} (got {v!r})")
        knobs.append(_Knob(name, "shunt", i, "step", 0, int(work.shunt.at[i, "max_step"])))
    return knobs


def _bands(net, judged, profile: dict | None, by_kv: dict) -> tuple:
    """``({bus name: (v_min, v_max)}, {bus name: (kv, profile band or None)})``
    for the ``judged`` buses: the profile's continuous band for each bus's
    ``vn_kv``, else the assumed ``(V_MIN_PU, V_MAX_PU)`` (no profile, or no
    band covering that kV; ``None``). ``by_kv`` caches the lookup per kV across
    one screen."""
    bands, used = {}, {}
    for b in judged:
        name, kv = str(net.bus.at[b, "name"]), float(net.bus.at[b, "vn_kv"])
        if kv not in by_kv:
            band = None
            if profile is not None:
                try:
                    band = band_for(profile, kv)
                except ContractError:  # no profile band covers this kV
                    band = None
            by_kv[kv] = ((V_MIN_PU, V_MAX_PU) if band is None
                         else (float(band["v_min"]), float(band["v_max"])), band)
        bands[name], used[name] = by_kv[kv][0], (kv, by_kv[kv][1])
    return bands, used


def _band_note(used: dict, profile: dict | None) -> str:
    """``"voltage band: 110 kV 0.95-1.05 pu (profile p, <clause>, code); 20 kV
    0.9-1.1 pu (assumed)"``, one entry per nominal kV judged."""
    by_kv = {}
    for kv, band in used.values():
        by_kv.setdefault(kv, band)
    parts = []
    for kv in sorted(by_kv, reverse=True):
        band = by_kv[kv]
        if band is None:
            parts.append(f"{kv:g} kV {V_MIN_PU:g}-{V_MAX_PU:g} pu (assumed)")
        else:
            parts.append(f"{kv:g} kV {float(band['v_min']):g}-{float(band['v_max']):g} pu "
                         f"(profile {profile['name']}, {band['clause']}, {band['source']})")
    return "voltage band: " + "; ".join(parts)


def _key(state: _State, bands: dict, moved: int):
    """The walk's key: (voltage excursion pu, worst overload above the normal
    rating in percentage points, steps moved). ``_better`` takes a lower
    excursion or overload only when it drops by more than ``STEP_TOL``."""
    over = max(0.0, float(np.nanmax(state.loading, initial=0.0)) - LOADING_MAX_PCT)
    return (excursion(state.vm, bands), over, moved)


def remedial_walk(work, knobs: list, bands: dict, judged, state: _State):
    """Walk the in-service ``knobs`` on ``work`` (module docstring) from
    ``state``, the solved post-outage state. Returns ``(state, moves)``: the
    last converged state, ``work`` left at its positions, and ``{name: steps
    moved}``."""
    on = [k for k in knobs if k.in_service(work)]
    start = {k.name: k.get(work) for k in on}
    pos = dict(start)
    cap = TAP_ROUNDS * sum(k.hi - k.lo for k in on)
    now = _key(state, bands, 0)
    for _ in range(cap):
        if now[0] <= V_TOL and now[1] == 0.0:
            break
        best = None
        for k in on:
            for d in (+1, -1):
                p = pos[k.name] + d
                if not k.lo <= p <= k.hi:
                    continue
                k.put(work, p)
                trial = _solve(work, judged)
                k.put(work, pos[k.name])
                if trial is None:
                    continue
                moved = sum(abs(pos[n] - start[n]) for n in pos if n != k.name) + abs(p - start[k.name])
                key = _key(trial, bands, moved)
                if best is None or _better(key, best[0]):
                    best = (key, k, p, trial)
        if best is None or not _better(best[0], now):
            break
        now, k, p, state = best
        k.put(work, p)
        pos[k.name] = p
    return state, {n: pos[n] - start[n] for n in pos if pos[n] != start[n]}


@dataclasses.dataclass(frozen=True)
class _Unit:
    """One named redispatch unit: ``net[table].at[index, "p_mw"]`` moves in lo..hi MW."""
    name: str
    table: str
    index: int
    priority: float
    lo: float
    hi: float

    def get(self, net) -> float:
        return float(net[self.table].at[self.index, "p_mw"])

    def put(self, net, value) -> None:
        net[self.table].at[self.index, "p_mw"] = value

    def room_up(self, net) -> float:
        return self.hi - self.get(net)

    def room_down(self, net) -> float:
        return self.get(net) - self.lo

    def live(self, net, judged: set) -> bool:
        """In service and on a bus still judged (not out or cut off)."""
        return (bool(net[self.table].at[self.index, "in_service"])
                and int(net[self.table].at[self.index, "bus"]) in judged)


def _units(net, controls: Controls, h) -> list:
    """The named redispatch units as ``_Unit``s, in (priority, name) order."""
    if not controls.redispatch:
        return []
    step = controls.redispatch_step_mw
    if not _finite_number(step) or step <= 0:
        raise ContractError(f"redispatch_step_mw must be a finite number above 0 MW, got {step!r}")
    slack = {str(n) for n in net.ext_grid["name"]}
    if "slack" in net.gen:   # a pandapower gen can be the slack too; its p_mw is not held
        slack |= {str(n) for n in net.gen.loc[net.gen["slack"].fillna(False).astype(bool), "name"]}
    units, seen = [], set()
    for entry in controls.redispatch:
        if not isinstance(entry, tuple) or len(entry) != 2:
            raise ContractError(f"a redispatch unit is (name, priority), got {entry!r}")
        name, priority = entry
        if not _finite_number(priority):
            raise ContractError(f"redispatch unit {name!r} has no finite priority (got {priority!r})")
        if name in seen:
            raise ContractError(f"redispatch unit {name!r} is named twice")
        seen.add(name)
        if name in slack:
            raise ContractError(f"redispatch unit {name!r} is the slack: it has no P setpoint to move")
        tables = [t for t in ("gen", "sgen") if name in getattr(h, t)]
        if len(tables) != 1:
            raise ContractError(f"redispatch unit {name!r} is " +
                                ("not a gen or sgen on the net" if not tables else "both a gen and an sgen"))
        table = tables[0]
        i = getattr(h, table)[name]
        if not bool(net[table].at[i, "in_service"]):
            raise ContractError(f"redispatch unit {name!r} is out of service at this hour")
        lim = {}
        for col in ("min_p_mw", "max_p_mw"):
            v = net[table][col].get(i) if col in net[table] else None
            if not _finite_number(v):
                raise ContractError(f"redispatch unit {name!r} has no finite {col} (got {v!r})")
            lim[col] = float(v)
        p = float(net[table].at[i, "p_mw"])
        if not lim["min_p_mw"] <= p <= lim["max_p_mw"]:
            raise ContractError(f"redispatch unit {name!r} runs at {p:g} MW, outside "
                                f"[{lim['min_p_mw']:g}, {lim['max_p_mw']:g}]")
        units.append(_Unit(name, table, int(i), float(priority), lim["min_p_mw"], lim["max_p_mw"]))
    return sorted(units, key=lambda u: (u.priority, u.name))


def _limits(net, on: list) -> str:
    """The units ``on`` at a P limit, ``"G1 at max_p_mw, G2 at min_p_mw"``."""
    out = []
    for u in on:
        p = u.get(net)
        if p >= u.hi - REDISPATCH_EPS_MW:
            out.append(f"{u.name} at max_p_mw")
        elif p <= u.lo + REDISPATCH_EPS_MW:
            out.append(f"{u.name} at min_p_mw")
    return ", ".join(out)


def redispatch_walk(work, units: list, step: float, bands: dict, judged, state: _State):
    """Move balanced pairs of the live ``units`` on ``work`` (module
    docstring) from ``state`` while a branch is above its normal rating.
    Returns ``(state, {name: MW moved}, why)``: the last converged state,
    ``work`` left at its setpoints, and why an overload is left ("" when
    none is)."""
    live = set(judged)
    start = {u.name: u.get(work) for u in units if u.live(work, live)}
    on = []
    now = _key(state, bands, 0.0)
    solves = 0
    why = ""
    while now[1] > 0.0 and not why:
        # liveness is checked before each pass; ``start`` stays the initial setpoints
        on = [u for u in units if u.name in start and u.live(work, live)]
        best, tried, capped, volts = None, False, False, False
        for up in on:
            for down in on:
                if up is down:
                    continue
                d = min(step, up.room_up(work), down.room_down(work))
                if d < REDISPATCH_EPS_MW:
                    continue
                if solves >= REDISPATCH_MAX_SOLVES:
                    capped = True
                    break
                tried = True
                p_up, p_down = up.get(work), down.get(work)
                up.put(work, p_up + d)
                down.put(work, p_down - d)
                trial = _solve(work, judged)
                solves += 1
                moved = sum(abs(u.get(work) - start[u.name]) for u in on)
                up.put(work, p_up)
                down.put(work, p_down)
                if trial is None:
                    continue
                key = _key(trial, bands, moved)
                volts |= key[1] < now[1] and key[0] > now[0] + STEP_TOL
                # (excursion, overload) first; ties go to the lower (priority sum, names), then MW moved
                order = (up.priority + down.priority, up.name, down.name, moved)
                k, b = (key[0], key[1], 0), best and (best[0][0], best[0][1], 0)
                if best is None or _better(k, b) or (not _better(b, k) and order < best[1]):
                    best = (key, order, up, down, d, trial)
            if capped:
                break
        if best is not None and _better(best[0], now):
            now, _, up, down, d, state = best
            up.put(work, up.get(work) + d)
            down.put(work, down.get(work) - d)
            if capped:
                why = "solve cap reached"
            continue
        if capped:
            why = "solve cap reached"
        elif len(on) < 2:
            why = "fewer than two named redispatch units in service"
        elif not tried:
            ups = [u for u in on if u.room_up(work) >= REDISPATCH_EPS_MW]
            why = "no up unit left" if not ups else "no down unit left"
        else:
            why = "every pair that relieves it worsens the voltage excursion" if volts else "no pair improves"
    if now[1] > 0.0:
        at = _limits(work, on)
        why = why + (f" ({at})" if at else "")
    mw = {u.name: u.get(work) - start[u.name] for u in units
          if u.name in start and abs(u.get(work) - start[u.name]) >= REDISPATCH_EPS_MW}
    return state, mw, why if now[1] > 0.0 else ""


# ---------------------------------------------------------------------------
# the screen
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class _Handles:
    """Where each contingency element sits on the net, by name."""
    branch: dict    # N-1 branch id -> (element_type, element_index)
    gen: dict
    sgen: dict
    bus: dict

    @classmethod
    def of(cls, net):
        n1 = branch_contingencies(net)
        return cls(
            {c: (t, int(i)) for c, t, i in zip(n1["contingency_id"], n1["element_type"], n1["element_index"])},
            {str(net.gen.at[i, "name"]): i for i in net.gen.index},
            {str(net.sgen.at[i, "name"]): i for i in net.sgen.index},
            {str(net.bus.at[i, "name"]): i for i in net.bus.index},
        )


def _apply_branches(work, cid, elems, h: _Handles) -> None:
    for e in elems:
        if e not in h.branch:
            raise ContractError(f"contingency {cid} names a branch not on the net: {e}")
        take_out(work, *h.branch[e])


def _apply_outage(work, r, h: _Handles) -> None:
    """Take out the row's elements; a compound row's SECOND branch only, since
    the screen takes out its first and re-adjusts before calling this."""
    if r.kind == "branch":
        _apply_branches(work, r.contingency_id, r.element_ids, h)
    elif r.kind in COMPOUND_SEPARATORS:
        _apply_branches(work, r.contingency_id, r.element_ids[1:], h)
    elif r.kind == "unit":
        uid = r.element_ids[0]
        if uid in h.gen:
            work.gen.at[h.gen[uid], "in_service"] = False
        elif uid in h.sgen:
            work.sgen.at[h.sgen[uid], "in_service"] = False
        else:
            raise ContractError(f"contingency {r.contingency_id} names a unit not on the net: {uid}")
    elif r.kind == "bus_section":
        bus = r.element_ids[0]
        if bus not in h.bus:
            raise ContractError(f"contingency {r.contingency_id} names a bus not on the net: {bus}")
        b = h.bus[bus]
        work.bus.at[b, "in_service"] = False
        for tbl, cols in (("line", ("from_bus", "to_bus")), ("trafo", ("hv_bus", "lv_bus")),
                          ("gen", ("bus",)), ("sgen", ("bus",)), ("load", ("bus",)), ("shunt", ("bus",))):
            t = work[tbl]
            hit = np.zeros(len(t), dtype=bool)
            for c in cols:
                hit |= (t[c] == b).to_numpy()
            t.loc[hit, "in_service"] = False
    else:
        raise ContractError(f"contingency {r.contingency_id}: kind {r.kind!r} is not judged here")


def _p_mw(table) -> pd.Series:
    scaling = table["scaling"] if "scaling" in table.columns else 1.0
    return table["p_mw"] * scaling


def _units_off(base, work, gone, tbl) -> pd.Series:
    b, w = base[tbl], work[tbl]
    return b["in_service"].astype(bool) & (~w["in_service"].astype(bool) | b["bus"].isin(gone))


def _lost(base, work, gone) -> tuple:
    """(load MW, generation MW) on ``gone`` buses plus units the outage took off.
    Generation counts each unit's injection clipped at 0 before the sum: a
    charging storage unit (p < 0) lost is neither generation nor load lost
    (``_draw_lost`` reports it), and netting it would hide a lost generator."""
    on = base.load["in_service"].astype(bool) & base.load["bus"].isin(gone)
    load = float(_p_mw(base.load)[on].sum())
    gen = 0.0
    for tbl in ("gen", "sgen"):
        gen += float(_p_mw(base[tbl])[_units_off(base, work, gone, tbl)].clip(lower=0.0).sum())
    return load, gen


def _draw_lost(base, work, gone) -> float:
    """MW of charging draw (sgen p < 0) the outage took off: still load-flowed
    with the unit out, so its thermal and voltage effect is screened."""
    p = _p_mw(base.sgen)[_units_off(base, work, gone, "sgen")]
    return float(-p.clip(upper=0.0).sum())


def _draw_note(base, work, gone) -> list:
    draw = _draw_lost(base, work, gone)
    return [f"charging storage lost: {draw:.1f} MW of draw removed"] if draw > 0 else []


def _row(r, hour, **kw):
    row = {
        "contingency_id": r.contingency_id, "kind": r.kind, "hour": hour,
        "converged": False, "islanded": False, "load_lost_mw": 0.0, "gen_lost_mw": 0.0,
        "stage1_loading_pct": np.nan, "stage1_branch": "", "stage1_verdict": "not_solved",
        "stage2_loading_pct": np.nan, "stage2_branch": "", "stage2_min_vm_pu": np.nan,
        "stage2_max_vm_pu": np.nan, "stage2_verdict": "not_solved", "remedial": "",
        "angle_deg": np.nan, "angle_pair": "", "angle_verdict": "not_solved", "note": "",
    }
    row.update(kw)
    return row


# ---------------------------------------------------------------------------
# the angle check
# ---------------------------------------------------------------------------

def _angle_pairs(net, angle_limit: AngleLimit | None, keys, ids, h: _Handles) -> list:
    """``[(label, bus index, bus index, branch)]`` to measure: the limit's
    pairs, or every branch when it names none (or no limit is set).
    ``branch`` is ``(element type, index, default)`` for a branch pair, where
    ``default`` marks one measured only while in service, and None for a
    (bus, bus) pair."""
    ends = {}
    for bid, t, i in zip(ids, keys["element_type"], keys["element_index"]):
        a, b = ("hv_bus", "lv_bus") if t == "trafo" else ("from_bus", "to_bus")
        t = BRANCH_TABLE[t]                            # the table its in_service lives in
        ends[bid] = (int(net[t].at[i, a]), int(net[t].at[i, b]), t, i)
    default = angle_limit is None or not angle_limit.pairs
    named = tuple(ids) if default else angle_limit.pairs
    out = []
    for p in named:
        if isinstance(p, str):
            if p not in ends:
                raise ContractError(f"angle pair {p!r} is not a branch on the net")
            a, b, t, i = ends[p]
            out.append((p, a, b, (t, i, default)))
        else:
            unknown = [b for b in p if b not in h.bus]
            if unknown:
                raise ContractError(f"angle pair {p!r} names bus(es) not on the net: {unknown}")
            out.append((f"{p[0]}:{p[1]}", h.bus[p[0]], h.bus[p[1]], None))
    return out


def _trafo_shift(work, i) -> float:
    """The phase shift, in degrees, the last load flow applied across
    transformer ``i`` (vector group and phase-shifting tap; 0 when the flow
    ran without voltage angles), read from pandapower's branch matrix."""
    start, _ = work._pd2ppc_lookups["branch"]["trafo"]
    return float(work._ppc["branch"][start + work.trafo.index.get_loc(i), SHIFT].real)


def _angle(work, pairs, live: set):
    """``(largest |angle difference| in degrees, its label, skipped labels)``
    over ``pairs`` whose two buses are both in ``live``; NaN when none is.
    Across a transformer the difference is net of its phase shift; a default
    branch pair out of service is not measured."""
    va = work.res_bus["va_degree"]
    worst, label, skipped = np.nan, "", []
    for name, a, b, branch in pairs:
        if branch is not None and branch[2] and not bool(work[branch[0]].at[branch[1], "in_service"]):
            continue
        if a not in live or b not in live:
            skipped.append(name)
            continue
        shift = _trafo_shift(work, branch[1]) if branch is not None and branch[0] == "trafo" else 0.0
        d = abs((float(va.at[a]) - float(va.at[b]) - shift + 180.0) % 360.0 - 180.0)
        if not d <= worst:   # NaN worst takes the first
            worst, label = d, name
    return worst, label, skipped


def _angle_limit_from(profile: dict) -> tuple:
    """``(AngleLimit or None, caveat)`` from the profile's ``angle_limit_deg``;
    the caveat names an extracted, unconfirmed figure ("" otherwise). The
    reference names the profile, so another code's clause never reads as SAGC."""
    lim = profile.get("angle_limit_deg")
    if lim is None:
        return None, ""
    ref = f"{profile['name']}: {lim['clause']}"
    if lim["source"] == "code":
        return AngleLimit(lim["value"], "sagc", ref), ""
    if lim["source"] == "extracted":
        ref = f"{ref}, p. {lim['page']}"
        return (AngleLimit(lim["value"], "assumed", f"{ref}, extracted, unconfirmed"),
                f"angle limit extracted, unconfirmed ({ref})")
    return AngleLimit(lim["value"], "assumed", ref), ""


def _angle_fields(work, pairs, live, angle_limit: AngleLimit | None, notes: list, caveat: str = "") -> dict:
    deg, pair, skipped = _angle(work, pairs, live)
    if skipped:
        notes.append(f"angle pairs skipped, a bus out of service: {', '.join(skipped)}")
    if angle_limit is None:
        verdict = "unknown"
    elif math.isnan(deg):
        verdict = "unknown"
        notes.append("no angle pair measurable")
    else:
        verdict = "pass" if deg <= float(angle_limit.deg) else "fail"
        if caveat:
            notes.append(caveat)
    return {"angle_deg": deg, "angle_pair": pair, "angle_verdict": verdict}


# ---------------------------------------------------------------------------
# the screen
# ---------------------------------------------------------------------------

def _capped(cset: pd.DataFrame, max_compound) -> tuple:
    """``(kept rows, {compound kind: rows skipped})``; ``max_compound`` None keeps all."""
    if max_compound is not None and (isinstance(max_compound, bool) or not isinstance(max_compound, (int, np.integer))
                                     or max_compound < 0):
        raise ContractError(f"max_compound must be a whole number >= 0 or None, got {max_compound!r}")
    skipped = {k: 0 for k in sorted(COMPOUND_SEPARATORS)}
    if max_compound is None:
        return cset, skipped
    keep = pd.Series(True, index=cset.index)
    for kind in skipped:
        ids = cset.loc[cset["kind"] == kind, "contingency_id"]
        dropped = ids.sort_values(kind="mergesort").iloc[int(max_compound):]
        keep[dropped.index] = False
        skipped[kind] = len(dropped)
    return cset[keep], skipped


def _summary(results: pd.DataFrame, kinds, skipped: dict) -> dict:
    """Per kind: the worst stage and angle verdicts; a kind with skipped rows
    is ``incomplete`` unless a judged row already fails."""
    out = {}
    for kind in sorted(kinds):
        rows = results[results["kind"] == kind]
        n_skip = skipped.get(kind, 0)
        stages = set(rows["stage1_verdict"]) | set(rows["stage2_verdict"])
        angles = set(rows["angle_verdict"])
        verdict = ("fail" if "fail" in stages else "incomplete" if n_skip
                   else "not_solved" if "not_solved" in stages else "pass")
        angle = ("fail" if "fail" in angles else "incomplete" if n_skip
                 else "unknown" if "unknown" in angles else "not_solved" if "not_solved" in angles else "pass")
        note = f"{n_skip} of {n_skip + len(rows)} {kind} rows skipped by max_compound" if n_skip else ""
        out[kind] = {"verdict": verdict, "angle_verdict": angle, "note": note}
    return out


def screen_planning(net, contingencies, dispatch, loads, hour, registry, *, controls: Controls | None = None,
                    max_compound: int | None = None, angle_limit: AngleLimit | None = None,
                    profile: dict | None = None):
    """``(results, report)``: one ``validate_planning_results`` row per
    contingency judged, in the set's order, and ``{"counts": {kind: n judged},
    "skipped": {compound kind: n}, "summary": {kind: {...}}, "angle_limit":
    {deg, basis, reference, from: "argument" or "profile <name>"} or
    "unset", "voltage_band": {"profile": name or "assumed", "buses":
    {"profile": n, "assumed": n}} (the base case's live buses), "seconds"}``. Kinds judged: branch (any
    order), unit, bus_section, n_m_1, n_1_1. ``profile`` is a grid-code profile
    (``load_grid_code``); stage 2 takes each bus's band from it (``_bands``),
    and its ``angle_limit_deg`` is the angle limit when ``angle_limit`` is None."""
    cset = validate_contingency_set(contingencies)
    dispatch = validate_dispatch(dispatch)
    loads = validate_loads(loads)
    hour = int(hour)
    controls = controls or Controls()
    if angle_limit is not None and not isinstance(angle_limit, AngleLimit):
        raise ContractError(f"angle_limit must be an AngleLimit or None, got {type(angle_limit).__name__}")
    if profile is not None:
        if not isinstance(profile, dict) or not profile.get("name"):
            raise ContractError("profile must be a grid-code profile (load_grid_code) with its name, or None")
        profile = validate_profile(profile["name"], profile)
    angle_from, caveat = "argument", ""
    if angle_limit is None and profile is not None:
        angle_limit, caveat = _angle_limit_from(profile)
        angle_from = f"profile {profile['name']}"
    check_net_carries_hour(net, dispatch, loads, hour, registry)
    validate_emergency_ratings(net)
    kinds = set(cset["kind"])
    cset, skipped = _capped(cset, max_compound)
    t0 = time.perf_counter()

    # the controls and angle pairs are checked before the base solve, so a bad one is named, not a divergence
    keys = branch_keys(net)
    ids = _branch_ids(net)
    trafo_pos = {c: int(i) for c, t, i in zip(ids, keys["element_type"], keys["element_index"]) if t == "trafo"}
    handles = _Handles.of(net)
    knobs = _knobs(net, controls, trafo_pos)
    units = _units(net, controls, handles)
    step = controls.redispatch_step_mw
    pairs = _angle_pairs(net, angle_limit, keys, ids, handles)
    base = copy.deepcopy(net)
    try:
        pp.runpp(base)
    except pp.LoadflowNotConverged as exc:
        raise BaseCaseNotConverged(f"base case at hour {hour} does not converge; nothing to screen") from exc
    cut_before = set(unsupplied_buses(base))
    out_before = set(base.bus.index[~base.bus["in_service"].astype(bool)])
    by_kv = {}   # nominal kV -> its band, for _bands

    def live(work):
        return [b for b in work.bus.index if bool(work.bus.at[b, "in_service"]) and b not in cut_before]

    def cut_off(work):
        out_bus = set(work.bus.index[~work.bus["in_service"].astype(bool)]) - out_before
        return out_bus, set(unsupplied_buses(work)) - cut_before - out_bus - out_before

    rows = []
    for r in cset.itertuples(index=False):
        work = copy.deepcopy(base)
        notes = []
        if r.kind in COMPOUND_SEPARATORS:
            first = r.element_ids[0]
            _apply_branches(work, r.contingency_id, [first], handles)
            _, cut = cut_off(work)
            if cut:
                load_lost, gen_lost = _lost(base, work, cut)
                names = ", ".join(sorted(str(base.bus.at[b, "name"]) for b in cut))
                rows.append(_row(r, hour, islanded=True, load_lost_mw=load_lost, gen_lost_mw=gen_lost,
                                 note="; ".join([f"islanded at the first outage ({first}): disconnects {names}",
                                                 *_draw_note(base, work, cut)])))
                continue
            judged = live(work)
            s0 = _solve(work, judged)
            if s0 is None:
                rows.append(_row(r, hour, note=f"load flow does not converge at the first outage ({first})"))
                continue
            first_bands = _bands(work, judged, profile, by_kv)[0]
            s0, pre = remedial_walk(work, knobs, first_bands, judged, s0)
            pre_mw, pre_why = {}, ""
            if units:
                _, pre_mw, pre_why = redispatch_walk(work, units, step, first_bands, judged, s0)
            notes.append(f"re-adjusted after the first outage ({first}): {_moved(pre, pre_mw)}"
                         + (f" (redispatch leaves an overload: {pre_why})" if pre_why else ""))
        _apply_outage(work, r, handles)
        out_bus, cut = cut_off(work)
        load_lost, gen_lost = _lost(base, work, out_bus | cut)
        notes += _draw_note(base, work, out_bus | cut)
        lost = {"load_lost_mw": load_lost, "gen_lost_mw": gen_lost}
        if r.kind == "bus_section":
            notes.append(f"bus section lost: {load_lost:.1f} MW load, {gen_lost:.1f} MW generation "
                         "(the generation picked up by the slack)")
        if cut:
            names = ", ".join(sorted(str(base.bus.at[b, "name"]) for b in cut))
            notes.append(f"islanded: disconnects {names}")
            rows.append(_row(r, hour, islanded=True, note="; ".join(notes), **lost))
            continue
        judged = live(work)
        bands, used = _bands(work, judged, profile, by_kv)
        s1 = _solve(work, judged)
        if s1 is None:
            notes.append("post-outage load flow does not converge")
            rows.append(_row(r, hour, note="; ".join(notes), **lost))
            continue
        s1_pct, s1_branch = _worst(s1.emergency, ids)
        stage1 = {"stage1_loading_pct": s1_pct, "stage1_branch": s1_branch, "stage1_verdict": _verdict(s1_pct)}
        angle = _angle_fields(work, pairs, set(judged), angle_limit, notes, caveat)
        notes.append(_rating_note(work))
        notes.append(_band_note(used, profile))
        notes.append(_controls_note(work, knobs, units, set(judged)))
        s2, moves = remedial_walk(work, knobs, bands, judged, s1)
        mw = {}
        if units:
            s2, mw, why = redispatch_walk(work, units, step, bands, judged, s2)
            if why:
                notes.append(f"redispatch leaves an overload: {why}")
        if moves or mw:
            # the walk keeps converged states only; the chosen positions are re-solved as the result
            final = _solve(work, judged)
            if final is None:
                pct, branch = _worst(s2.loading, ids)
                notes.append(f"stage 2 does not converge at the chosen controls; last converged state "
                             f"{pct:.1f} % ({branch}), {min(s2.vm.values()):.3f}-{max(s2.vm.values()):.3f} pu")
                rows.append(_row(r, hour, converged=True, remedial=_moved(moves, mw),
                                 note="; ".join(n for n in notes if n), **stage1, **angle, **lost))
                continue
            s2 = final
        s2_pct, s2_branch = _worst(s2.loading, ids)
        away = excursion(s2.vm, bands)
        ok2 = s2_pct <= LOADING_MAX_PCT and away <= V_TOL
        rows.append(_row(
            r, hour, converged=True, **stage1,
            stage2_loading_pct=s2_pct, stage2_branch=s2_branch,
            stage2_min_vm_pu=min(s2.vm.values()), stage2_max_vm_pu=max(s2.vm.values()), stage2_excursion_pu=away,
            stage2_verdict="pass" if ok2 else "fail",
            remedial=_moved(moves, mw), note="; ".join(n for n in notes if n), **angle, **lost,
        ))
    results = validate_planning_results(pd.DataFrame(rows, columns=list(PLANNING_RESULT_COLUMNS)))
    # how far the worst bus is outside its band after remedial action (0 within it), beside the contract's columns
    results["stage2_excursion_pu"] = [r.get("stage2_excursion_pu", np.nan) for r in rows]
    base_used = _bands(base, live(base), profile, by_kv)[1].values()
    report = {
        "counts": {k: int(n) for k, n in cset["kind"].value_counts().sort_index().items()},
        "skipped": skipped,
        "summary": _summary(results, kinds, skipped),
        "angle_limit": {**angle_limit.ledger(), "from": angle_from} if angle_limit is not None else "unset",
        "voltage_band": {"profile": profile["name"] if profile is not None else "assumed",
                         "buses": {"profile": sum(band is not None for _, band in base_used),
                                   "assumed": sum(band is None for _, band in base_used)}},
        "seconds": round(time.perf_counter() - t0, 3),
    }
    return results, report


def _moved(moves: dict, mw: dict | None = None) -> str:
    """``"SH1 +3, T1 -2, G1 +20.0 MW, G2 -20.0 MW"``: each control's steps and
    each redispatch unit's MW from where it was, or "none"."""
    parts = [f"{n} {d:+d}" for n, d in sorted(moves.items())]
    parts += [f"{n} {d:+.1f} MW" for n, d in sorted((mw or {}).items())]
    return ", ".join(parts) if parts else "none"


def _controls_note(work, knobs: list, units: list, judged: set) -> str:
    """The row's note on the controls named; without redispatch, today's
    ``NO_CONTROLS`` / ``NO_REDISPATCH`` / ``NO_CONTROLS_ON``."""
    taps_on = any(k.in_service(work) for k in knobs)
    if not units:
        return NO_CONTROLS if not knobs else NO_REDISPATCH if taps_on else NO_CONTROLS_ON
    live = sum(u.live(work, judged) for u in units)
    taps = "no tap or shunt named" if not knobs else "" if taps_on else "no named tap or shunt in service"
    return "; ".join(x for x in (taps, f"redispatch: {live} of {len(units)} named units live") if x)
