"""
The tool-neutral test battery: DMAT and compliance cases as data.

TRGC 04/05 (dynamic model acceptance tests) asks for the same set of cases
in every simulation tool: a single-machine-infinite-bus (SMIB) equivalent at
the minimum and maximum short-circuit level and X/R, balanced and unbalanced
faults, voltage / reactive / active power setpoint steps, frequency steps and
ramps, and a phase-angle jump. This module holds that set once. The PSS/E pack
(psspy scripts), the PSCAD case schedule and the read-back judge all walk the
same :class:`Case` objects and name their output channels from the one
contract in :data:`CHANNELS`, so a result file maps back to a case id with no
translation table.

Nothing here imports an engine or a tool API; it is data plus its checks.
A :class:`Case` is immutable (``params`` is a read-only mapping) and is keyed
by ``case_id``, which is unique in a battery and safe as a file name.

**Thevenin source.** Each case runs against an ideal source behind an
impedance set by ``sk_mva`` (three-phase short-circuit level at the PoC) and
``x_over_r``; the negative-sequence impedance equals the positive. A source
for a single-phase fault also carries its zero sequence: ``z0_over_z1``
(|Z0| / |Z1|) and ``x0_over_r0``. The source voltage is 1.0 pu before the
event.

**Voltage factor c.** The source impedance carries the IEC 60909 voltage
factor c, ``|Z1| = c * Un**2 / sk_mva``. A source names which c it takes
(``Thevenin.c_kind``) and :func:`voltage_factor` resolves it at the nominal
voltage the impedance is taken at, since c_min depends on Un. The battery uses
a conservative bracket (GK A2 ruling GC-02 V1), not the IEC 60909 pairing:
``"c_max"`` (:data:`C_MAX`) on the Sk-min corners (weak grid, larger Z) and
``"c_min"`` (:func:`c_min`: 1.0 above 1 kV, 0.95 at or below) on the Sk-max
corners (strong grid, smaller Z); ``"unity"`` is c = 1 for a source that is no
IEC 60909 case. Each case names its ``c_kind`` in the frame and the JSON. A
source with ``c_kind=None`` has no c applied (c = 1): a battery written before
c existed reads back so and is never re-labelled with a c it was not made with.

**Fault definition.** ``v_retained_pu`` is the retained voltage at the PoC
with the plant DISCONNECTED (the open-circuit voltage the fault leaves), so
it fixes the fault impedance independently of the plant's response and every
tool applies the same fault. :func:`fault_impedance_ohm` turns it into the
fault impedance each tool applies, from the Thevenin source and the nominal
PoC voltage:

- three-phase: ``Z_f = Z_th * v / (1 - v)``, at the source's angle
  (``atan(x_over_r)``), so the divider ``Z_f / (Z_th + Z_f)`` is exactly ``v``;
- single-phase to earth: ``Z_f = v (2 Z1 + Z0) / (3 (1 - v))``, from the
  series-connected sequence networks, so the faulted phase's voltage
  ``3 Z_f / (Z1 + Z2 + Z0 + 3 Z_f)`` is exactly ``v``.

``v = 0`` is a bolted fault (``Z_f = 0``).

**Event parameters** (per kind, :data:`KIND_PARAMS`):

- ``fault_3ph`` / ``fault_1ph``: ``v_retained_pu`` as above, in [0, 1);
  ``duration_s`` is the time from fault inception to clearing, > 0.
- ``v_step``: ``step_pu`` is the change of the voltage setpoint, pu of
  nominal voltage; nonzero.
- ``q_step``: ``step_pu`` is the change of the reactive power setpoint, pu of
  the plant's rated apparent power; nonzero; positive = more injection.
- ``p_step``: ``step_pu`` is the change of the active power setpoint, pu of
  the plant's rated active power; nonzero.
- ``f_step``: ``step_hz`` is the step of the source frequency; nonzero.
- ``f_ramp``: ``ramp_hz_per_s`` is the source frequency slope, nonzero, held
  for ``duration_s`` > 0, then constant.
- ``phase_jump``: ``angle_deg`` is the step of the source voltage angle,
  0 < |angle| < 180.
- ``flat``: no event; the flat run that checks initialisation.

Every number is finite (``math.isfinite``; bool is not a number). A fault or
ramp must end before ``t_end_s``; the event must start at or after 0 and
before ``t_end_s``.

**Corners.** Faults and setpoint steps run at all four (Sk, X/R) corners:
a weak grid with high X/R is the hard case for reactive current and voltage
control, a strong grid with low X/R couples P and V most, and which corner
binds depends on the plant (generic engineering). Frequency events, which
barely depend on strength, run at the strong corner; the phase-angle jump,
hardest on a weak grid, at the weak corner (Sk min, X/R min).

**Sources.** The battery's event depths, durations and step sizes are generic
engineering defaults (``source='assumed'``); a case edited through
``build_battery(overrides=...)`` is marked ``source='supplied'``. Sk, X/R and
the zero sequence always come from the caller (a network study or the TSO's
data); nothing about the grid is defaulted.

**Serialisation.** :func:`battery_frame` / :func:`cases_from_frame` give a
flat table; :func:`battery_json` / :func:`cases_from_json` give the
manifest form. The JSON carries its contract version and that version's
channel contract, has sorted keys and Python's shortest round-trip float
repr, so the same battery always gives byte-equal JSON. A reader accepts each
version in :data:`CONTRACT_VERSIONS` and refuses any other.

**Contract versions** (:data:`CONTRACT_CHANNELS`). Version 1 has the eight
measured channels. Version 2 adds ``connected``, the PoC breaker status
(GC-12): every case of a version-2 battery carries it, and a version-1 battery
never names it. A pack declares a version only once its script or schedule
writes every channel of it, so writers default to :data:`CONTRACT_VERSION`
(still ``"1"``) and a pack passes ``contract_version="2"`` when it records
``connected``. A version-1 battery written before version 2 existed reads back
and re-serialises byte-equal.
"""

import cmath
import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

import pandas as pd

from gridspine.schema.contracts import ContractError, quoted
from gridspine.schema.switches import refuse_built

#: IEC 60909-0 Table 1 voltage factor c_max.
C_MAX = 1.1
#: The c a source may name (module docstring, "Voltage factor c").
C_KINDS = ("c_max", "c_min", "unity")
#: How the battery picks c per corner (module docstring, "Voltage factor c").
#: Exported to the packs (TSO-facing), so it cites the engineering basis only.
C_BRACKET_NOTE = (
    "IEC 60909 c bracket: c_max on Sk-min, c_min on Sk-max (c per IEC 60909-0 Table 1; "
    "conservative: larger |Z| on the weak grid, smaller on the strong)"
)


def c_min(vn_kv) -> float:
    """IEC 60909-0 Table 1 c_min at nominal voltage ``vn_kv``: 0.95 at or below 1 kV, else 1.0."""
    if not _finite(vn_kv) or vn_kv <= 0:
        raise ContractError(f"vn_kv={vn_kv!r} must be a finite number > 0")
    return 1.0 if vn_kv > 1.0 else 0.95


#: The version a writer uses unless it passes another (see "Contract versions").
CONTRACT_VERSION = "1"


@dataclass(frozen=True)
class Channel:
    unit: str
    base: str
    sign: str
    point: str
    meaning: str


_POC = "point of connection (PoC), grid side of the plant's main transformer"
#: The channel contract: every tool writes these names, every reader reads them.
CHANNELS = {
    "v_poc_pu": Channel(
        "pu",
        "nominal PoC voltage (line-line, kV)",
        "magnitude, >= 0",
        _POC,
        "positive-sequence voltage magnitude",
    ),
    "theta_poc_deg": Channel(
        "deg",
        "angle of the Thevenin source voltage",
        "positive = PoC voltage leads the source",
        _POC,
        "positive-sequence voltage angle",
    ),
    "f_hz": Channel(
        "Hz",
        "absolute frequency",
        "absolute value",
        _POC,
        "frequency of the PoC voltage",
    ),
    "p_poc_mw": Channel(
        "MW",
        "absolute",
        "positive = injection into the grid (generator convention)",
        _POC,
        "active power",
    ),
    "q_poc_mvar": Channel(
        "Mvar",
        "absolute",
        "positive = injection into the grid (generator convention, over-excited)",
        _POC,
        "reactive power",
    ),
    "id_pu": Channel(
        "pu",
        "plant rated current at the PoC",
        "positive = active power injection",
        _POC,
        "positive-sequence active current",
    ),
    "iq_pu": Channel(
        "pu",
        "plant rated current at the PoC",
        "positive = reactive injection (capacitive, voltage-raising)",
        _POC,
        "positive-sequence reactive current",
    ),
    "i_poc_pu": Channel(
        "pu",
        "plant rated current at the PoC",
        "magnitude, >= 0",
        _POC,
        "positive-sequence current magnitude",
    ),
    "connected": Channel(
        "status",
        "0/1",
        "1 = PoC breaker closed and the plant not tripped; 0 = open or tripped",
        _POC,
        "breaker status only: momentary cessation or current blocking is not a "
        "trip and does not show on this channel; sampled with the other channels",
    ),
}

#: The channel version 2 adds; every case of a version-2 battery carries it.
CONNECTED = "connected"
_V1_CHANNELS = (
    "v_poc_pu",
    "theta_poc_deg",
    "f_hz",
    "p_poc_mw",
    "q_poc_mvar",
    "id_pu",
    "iq_pu",
    "i_poc_pu",
)
#: Channels per contract version, in contract order; a reader accepts exactly these versions.
CONTRACT_CHANNELS = {"1": _V1_CHANNELS, "2": (*_V1_CHANNELS, CONNECTED)}
CONTRACT_VERSIONS = tuple(CONTRACT_CHANNELS)

#: Required event parameters per kind; no other parameter is accepted.
KIND_PARAMS = {
    "flat": (),
    "fault_3ph": ("v_retained_pu", "duration_s"),
    "fault_1ph": ("v_retained_pu", "duration_s"),
    "v_step": ("step_pu",),
    "q_step": ("step_pu",),
    "p_step": ("step_pu",),
    "f_step": ("step_hz",),
    "f_ramp": ("ramp_hz_per_s", "duration_s"),
    "phase_jump": ("angle_deg",),
}
PARAM_NAMES = tuple(sorted({p for ps in KIND_PARAMS.values() for p in ps}))
SOURCES = ("assumed", "supplied")
_NONZERO = ("step_pu", "step_hz", "ramp_hz_per_s")
_ZERO_SEQ = ("z0_over_z1", "x0_over_r0")
_ID = re.compile(r"[a-z0-9_]{1,64}")
CHANNEL_SEP = "|"


def _finite(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


@dataclass(frozen=True)
class Thevenin:
    label: str
    sk_mva: float
    x_over_r: float
    z0_over_z1: float | None = None
    x0_over_r0: float | None = None
    c_kind: str | None = None

    def __post_init__(self):
        if not isinstance(self.label, str) or not _ID.fullmatch(self.label):
            raise ContractError(f"thevenin label {self.label!r}: not a lower-case id")
        given = [n for n in _ZERO_SEQ if getattr(self, n) is not None]
        if given and len(given) != len(_ZERO_SEQ):
            raise ContractError(
                f"thevenin {self.label}: zero sequence needs both {list(_ZERO_SEQ)}, got {given}"
            )
        for name in ("sk_mva", "x_over_r", *given):
            v = getattr(self, name)
            if not _finite(v):
                raise ContractError(
                    f"thevenin {self.label}: {name}={v!r} is not a finite number"
                )
            object.__setattr__(self, name, float(v))
            if v <= 0:
                raise ContractError(
                    f"thevenin {self.label}: {name}={float(v)} must be > 0"
                )
        if self.c_kind is not None and self.c_kind not in C_KINDS:
            raise ContractError(
                f"thevenin {self.label}: c_kind={self.c_kind!r} is not one of {list(C_KINDS)}"
            )

    @property
    def has_zero_sequence(self) -> bool:
        return self.z0_over_z1 is not None


@dataclass(frozen=True)
class Case:
    case_id: str
    kind: str
    trgc: str
    grid: Thevenin
    t_event_s: float
    t_end_s: float
    channels: tuple
    params: Mapping = field(default_factory=dict)  # read-only after construction
    source: str = "assumed"

    def __post_init__(self):
        cid = self.case_id
        if not isinstance(cid, str) or not _ID.fullmatch(cid):
            raise ContractError(f"case id {cid!r}: not a lower-case id")
        if self.kind not in KIND_PARAMS:
            raise ContractError(f"case {cid}: unknown kind {self.kind!r}")
        if not isinstance(self.trgc, str) or not self.trgc:
            raise ContractError(f"case {cid}: trgc reference is empty")
        if not isinstance(self.grid, Thevenin):
            raise ContractError(f"case {cid}: grid is not a Thevenin source")
        if self.kind == "fault_1ph" and not self.grid.has_zero_sequence:
            raise ContractError(
                f"case {cid}: a single-phase fault needs the source's zero sequence {list(_ZERO_SEQ)}"
            )
        if self.source not in SOURCES:
            raise ContractError(f"case {cid}: source {self.source!r} not in {SOURCES}")
        self._check_times()
        self._check_channels()
        self._check_params()

    def _check_times(self):
        cid = self.case_id
        for name in ("t_event_s", "t_end_s"):
            v = getattr(self, name)
            if not _finite(v):
                raise ContractError(f"case {cid}: {name}={v!r} is not a finite number")
            object.__setattr__(self, name, float(v))
        if self.t_event_s < 0:
            raise ContractError(f"case {cid}: t_event_s={self.t_event_s} must be >= 0")
        if self.t_event_s >= self.t_end_s:
            raise ContractError(
                f"case {cid}: event at {self.t_event_s} s is not before t_end_s={self.t_end_s}"
            )

    def _check_channels(self):
        cid = self.case_id
        if not isinstance(self.channels, (tuple, list)):
            raise ContractError(
                f"case {cid}: channels must be a list of names, got {type(self.channels).__name__}"
            )
        chans = tuple(self.channels)
        if not chans:
            raise ContractError(f"case {cid}: names no output channels")
        unknown = [c for c in chans if c not in CHANNELS]
        if unknown:
            raise ContractError(
                f"case {cid}: unknown channel(s) {unknown}; the contract has {list(CHANNELS)}"
            )
        if len(set(chans)) != len(chans):
            raise ContractError(f"case {cid}: repeats a channel in {list(chans)}")
        object.__setattr__(self, "channels", chans)

    def _check_params(self):
        cid = self.case_id
        if not isinstance(self.params, Mapping):
            raise ContractError(
                f"case {cid}: params must be a mapping, got {type(self.params).__name__}"
            )
        params = dict(self.params)
        need = KIND_PARAMS[self.kind]
        missing = [p for p in need if p not in params]
        if missing:
            raise ContractError(
                f"case {cid}: kind {self.kind} needs parameter(s) {missing}"
            )
        extra = sorted(set(params) - set(need))
        if extra:
            raise ContractError(
                f"case {cid}: kind {self.kind} takes no parameter(s) {extra}"
            )
        for p, v in params.items():
            if not _finite(v):
                raise ContractError(f"case {cid}: {p}={v!r} is not a finite number")
            params[p] = float(v)
        if "v_retained_pu" in params and not 0.0 <= params["v_retained_pu"] < 1.0:
            raise ContractError(
                f"case {cid}: v_retained_pu={params['v_retained_pu']} must be in [0, 1)"
            )
        if "duration_s" in params:
            if params["duration_s"] <= 0:
                raise ContractError(
                    f"case {cid}: duration_s={params['duration_s']} must be > 0"
                )
            if self.t_event_s + params["duration_s"] >= self.t_end_s:
                raise ContractError(
                    f"case {cid}: event ends at {self.t_event_s + params['duration_s']} s, "
                    f"not before t_end_s={self.t_end_s}"
                )
        for p in _NONZERO:
            if p in params and params[p] == 0:
                raise ContractError(f"case {cid}: {p} must be nonzero")
        if "angle_deg" in params and not 0 < abs(params["angle_deg"]) < 180:
            raise ContractError(
                f"case {cid}: angle_deg={params['angle_deg']} must satisfy 0 < |angle| < 180"
            )
        object.__setattr__(
            self, "params", MappingProxyType(dict(sorted(params.items())))
        )


def voltage_factor(grid: Thevenin, vn_kv: float) -> float | None:
    """
    The c of ``grid`` at nominal voltage ``vn_kv`` (module docstring, "Voltage
    factor c"); ``None`` for a source with no c (``c_kind=None``).
    """
    if grid.c_kind is None:
        return None
    if grid.c_kind == "c_max":
        return C_MAX
    if grid.c_kind == "c_min":
        return c_min(vn_kv)
    return 1.0


def thevenin_impedances_ohm(grid: Thevenin, vn_kv: float) -> tuple:
    """
    ``(Z1, Z0)`` of the source in ohms at the nominal PoC voltage ``vn_kv``.

    ``|Z1| = c * vn_kv**2 / sk_mva`` at ``atan(x_over_r)``, c from
    :func:`voltage_factor`, 1 when the source has none; ``Z0`` is
    ``None`` for a source without zero-sequence data.
    """
    if not _finite(vn_kv) or vn_kv <= 0:
        raise ContractError(f"vn_kv={vn_kv!r} must be a finite number > 0")
    c = voltage_factor(grid, vn_kv)
    c = 1.0 if c is None else c
    z1 = cmath.rect(c * vn_kv**2 / grid.sk_mva, math.atan(grid.x_over_r))
    if not grid.has_zero_sequence:
        return z1, None
    return z1, cmath.rect(abs(z1) * grid.z0_over_z1, math.atan(grid.x0_over_r0))


def fault_impedance_ohm(case: Case, vn_kv: float) -> complex:
    """
    The fault impedance (ohms, at ``vn_kv``) every tool applies for a fault case.

    Chosen so the PoC voltage with the plant disconnected is exactly
    ``v_retained_pu`` (module docstring, "Fault definition").
    """
    if case.kind not in ("fault_3ph", "fault_1ph"):
        raise ContractError(f"case {case.case_id}: kind {case.kind} is not a fault")
    v = case.params["v_retained_pu"]
    z1, z0 = thevenin_impedances_ohm(case.grid, vn_kv)
    if case.kind == "fault_3ph":
        return z1 * v / (1.0 - v)
    return v * (2.0 * z1 + z0) / (3.0 * (1.0 - v))


def contract_channels(version) -> tuple:
    """The channel names of contract ``version``; an unknown version is refused."""
    if not isinstance(version, str) or version not in CONTRACT_CHANNELS:
        raise ContractError(
            f"battery contract_version {version!r} is not one of {list(CONTRACT_VERSIONS)}"
        )
    return CONTRACT_CHANNELS[version]


def validate_battery(cases, contract_version=None) -> tuple:
    """
    Return ``cases`` as a tuple after checking each is a Case and ids are unique.

    With ``contract_version``, also check every case against that version:
    each channel is in it, and under version 2 each case carries ``connected``.
    """
    names = None if contract_version is None else contract_channels(contract_version)
    cases = tuple(cases)
    if not cases:
        raise ContractError("test battery is empty")
    seen = set()
    for c in cases:
        if not isinstance(c, Case):
            raise ContractError(f"test battery holds a {type(c).__name__}, not a Case")
        if c.case_id in seen:
            raise ContractError(f"duplicate case id {c.case_id!r}")
        seen.add(c.case_id)
        if names is None:
            continue
        outside = [ch for ch in c.channels if ch not in names]
        if outside:
            raise ContractError(
                f"case {c.case_id}: channel(s) {outside} not in contract version {contract_version}"
            )
        if CONNECTED in names and CONNECTED not in c.channels:
            raise ContractError(
                f"case {c.case_id}: contract version {contract_version} needs the "
                f"{CONNECTED!r} channel on every case"
            )
    return cases


# Generic engineering defaults (source='assumed'): one-second pre-event run,
# ten-second window, 150 ms fault clearing, ±5 % voltage, ±20 % Q and P steps,
# ±0.5 Hz frequency step, ±0.5 Hz/s ramp for 2 s, ±20° phase jump.
_T_EVENT_S = 1.0
_T_END_S = 10.0
_FAULT_S = 0.15
_V_RETAINED = (0.0, 0.2, 0.5)
_BASE_CH = ("v_poc_pu", "p_poc_mw", "q_poc_mvar", "f_hz")
_CURRENT_CH = ("id_pu", "iq_pu", "i_poc_pu")
_TRGC = "04/05"


def _ordered(names) -> tuple:
    return tuple(c for c in CHANNELS if c in set(names))


#: The two short-circuit levels a per-corner zero sequence is keyed by.
_SK_LEVELS = ("skmin", "skmax")


def corner_level(label) -> str:
    """The Sk level (``"skmin"`` or ``"skmax"``) of a battery corner label such as ``skmin_xrmax``."""
    level = str(label).split("_")[0]
    if level not in _SK_LEVELS:
        raise ContractError(f"{label!r} is not a battery corner label")
    return level


def _z0_at(name, value, level):
    """``value`` for corner level ``level``: the number itself, or its entry in a per-level mapping."""
    if not isinstance(value, Mapping):
        return value
    if set(value) != set(_SK_LEVELS):
        raise ContractError(
            f"{name}: a per-corner zero sequence maps exactly {list(_SK_LEVELS)}, got {sorted(map(str, value))}"
        )
    return value[level]


def _z0_inputs(name, value):
    """``(name, value)`` pairs to check: one for a number, one per level for a mapping."""
    if not isinstance(value, Mapping):
        return ((name, value),)
    return tuple((f"{name}[{lv}]", value[lv]) for lv in _SK_LEVELS)


def build_battery(
    sk_min_mva,
    sk_max_mva,
    xr_min,
    xr_max,
    *,
    z0_over_z1,
    x0_over_r0,
    overrides=None,
    contract_version=CONTRACT_VERSION,
) -> tuple:
    """
    The default DMAT battery for a PoC with the given Sk and X/R range.

    ``z0_over_z1`` and ``x0_over_r0`` are the source's zero sequence, used by
    the single-phase faults; both are required (no default). Each is either
    one number for all four corners or a mapping ``{"skmin": v, "skmax": v}``
    giving the two Sk-min corners and the two Sk-max corners their own value
    (GC-06b): the zero sequence follows the short-circuit level, not X/R.
    Which cases run at which corner: module docstring, "Corners".

    ``overrides`` maps a case id to ``{name: value}`` for any of its event
    parameters, ``t_event_s`` or ``t_end_s``; an edited case is marked
    ``source='supplied'``. An unknown id or a name the case does not take is
    refused.

    ``contract_version`` picks the channel contract; under ``"2"`` every case
    also carries ``connected``. Pass it only from a pack whose script or
    schedule records every channel of that version.

    Each corner names its c per the bracket (module docstring, "Voltage
    factor c"); the number follows from the PoC kV the impedance is taken at.
    """
    c_by_level = {"skmin": "c_max", "skmax": "c_min"}
    status = (CONNECTED,) if CONNECTED in contract_channels(contract_version) else ()
    z0 = {
        level: (
            _z0_at("z0_over_z1", z0_over_z1, level),
            _z0_at("x0_over_r0", x0_over_r0, level),
        )
        for level in _SK_LEVELS
    }
    inputs = (
        ("sk_min_mva", sk_min_mva),
        ("sk_max_mva", sk_max_mva),
        ("xr_min", xr_min),
        ("xr_max", xr_max),
        *_z0_inputs("z0_over_z1", z0_over_z1),
        *_z0_inputs("x0_over_r0", x0_over_r0),
    )
    for name, v in inputs:
        if not _finite(v):
            raise ContractError(f"{name}={v!r} is not a finite number")
    if sk_min_mva > sk_max_mva:
        raise ContractError(f"sk_min_mva={sk_min_mva} exceeds sk_max_mva={sk_max_mva}")
    if xr_min > xr_max:
        raise ContractError(f"xr_min={xr_min} exceeds xr_max={xr_max}")
    grids = {
        label: Thevenin(
            label,
            sk,
            xr,
            *z0[corner_level(label)],
            c_kind=c_by_level[corner_level(label)],
        )
        for label, sk, xr in (
            ("skmin_xrmin", sk_min_mva, xr_min),
            ("skmin_xrmax", sk_min_mva, xr_max),
            ("skmax_xrmin", sk_max_mva, xr_min),
            ("skmax_xrmax", sk_max_mva, xr_max),
        )
    }
    weak, strong = grids["skmin_xrmin"], grids["skmax_xrmax"]
    specs = []  # (case_id, kind, grid, params, channels)
    for g in grids.values():
        specs.append((f"flat_{g.label}", "flat", g, {}, _BASE_CH))
    for kind in ("fault_3ph", "fault_1ph"):
        for g in grids.values():
            for v in _V_RETAINED:
                specs.append(
                    (
                        f"{kind}_{g.label}_v{round(v * 100):03d}",
                        kind,
                        g,
                        {"v_retained_pu": v, "duration_s": _FAULT_S},
                        _BASE_CH + _CURRENT_CH,
                    )
                )
    for kind, size, extra in (
        ("v_step", 0.05, ("iq_pu",)),
        ("q_step", 0.2, ("iq_pu",)),
        ("p_step", 0.2, ("id_pu",)),
    ):
        for g in grids.values():
            for tag, sign in (("up", 1), ("down", -1)):
                specs.append(
                    (
                        f"{kind}_{g.label}_{tag}",
                        kind,
                        g,
                        {"step_pu": sign * size},
                        _BASE_CH + extra,
                    )
                )
    for tag, sign in (("up", 1), ("down", -1)):
        specs.append(
            (
                f"f_step_{strong.label}_{tag}",
                "f_step",
                strong,
                {"step_hz": sign * 0.5},
                _BASE_CH,
            )
        )
        specs.append(
            (
                f"f_ramp_{strong.label}_{tag}",
                "f_ramp",
                strong,
                {"ramp_hz_per_s": sign * 0.5, "duration_s": 2.0},
                _BASE_CH,
            )
        )
        specs.append(
            (
                f"phase_jump_{weak.label}_{tag}",
                "phase_jump",
                weak,
                {"angle_deg": sign * 20.0},
                _BASE_CH + ("theta_poc_deg",) + _CURRENT_CH,
            )
        )

    overrides = dict(overrides or {})
    known = {s[0] for s in specs}
    unknown = sorted(set(overrides) - known)
    if unknown:
        raise ContractError(f"overrides name unknown case id(s) {unknown}")
    cases = []
    for cid, kind, g, params, chans in specs:
        times = {"t_event_s": _T_EVENT_S, "t_end_s": _T_END_S}
        source = "assumed"
        if cid in overrides:
            edit = dict(overrides[cid])
            bad = sorted(set(edit) - set(params) - set(times))
            if bad:
                raise ContractError(f"override of {cid}: case takes no {bad}")
            params = {**params, **{k: v for k, v in edit.items() if k in params}}
            times = {**times, **{k: v for k, v in edit.items() if k in times}}
            source = "supplied"
        cases.append(
            Case(
                cid,
                kind,
                _TRGC,
                g,
                times["t_event_s"],
                times["t_end_s"],
                _ordered(chans + status),
                params,
                source,
            )
        )
    return validate_battery(cases, contract_version)


_FRAME_HEAD = [
    "case_id",
    "kind",
    "trgc",
    "grid_label",
    "sk_mva",
    "x_over_r",
    "z0_over_z1",
    "x0_over_r0",
    "c_kind",
    "t_event_s",
    "t_end_s",
]
FRAME_COLUMNS = _FRAME_HEAD + list(PARAM_NAMES) + ["channels", "source"]


def _nan_if_none(v):
    return math.nan if v is None else v


def battery_frame(cases) -> pd.DataFrame:
    """One row per case; a parameter or zero sequence a case lacks is NaN; channels joined on ``|``."""
    rows = []
    for c in validate_battery(cases):
        row = {
            "case_id": c.case_id,
            "kind": c.kind,
            "trgc": c.trgc,
            "grid_label": c.grid.label,
            "sk_mva": c.grid.sk_mva,
            "x_over_r": c.grid.x_over_r,
            "z0_over_z1": _nan_if_none(c.grid.z0_over_z1),
            "x0_over_r0": _nan_if_none(c.grid.x0_over_r0),
            "c_kind": _nan_if_none(c.grid.c_kind),
            "t_event_s": c.t_event_s,
            "t_end_s": c.t_end_s,
            "channels": CHANNEL_SEP.join(c.channels),
            "source": c.source,
        }
        row.update({p: c.params.get(p, math.nan) for p in PARAM_NAMES})
        rows.append(row)
    return pd.DataFrame(rows, columns=FRAME_COLUMNS)


def _none_if_nan(v):
    return None if pd.isna(v) else float(v)


def cases_from_frame(frame: pd.DataFrame) -> tuple:
    """
    Inverse of :func:`battery_frame`. NaN means "not taken": a taken value is never NaN.
    A frame without the ``c_kind`` column predates it: its sources take ``c_kind=None``.
    """
    missing = [c for c in FRAME_COLUMNS if c not in frame.columns and c != "c_kind"]
    if missing:
        raise ContractError(f"battery frame lacks column(s) {missing}")
    cases = []
    for r in frame.to_dict("records"):
        params = {p: float(r[p]) for p in PARAM_NAMES if not pd.isna(r[p])}
        grid = Thevenin(
            r["grid_label"],
            float(r["sk_mva"]),
            float(r["x_over_r"]),
            _none_if_nan(r["z0_over_z1"]),
            _none_if_nan(r["x0_over_r0"]),
            None if pd.isna(r.get("c_kind", math.nan)) else r["c_kind"],
        )
        cases.append(
            Case(
                r["case_id"],
                r["kind"],
                r["trgc"],
                grid,
                float(r["t_event_s"]),
                float(r["t_end_s"]),
                tuple(str(r["channels"]).split(CHANNEL_SEP)),
                params,
                r["source"],
            )
        )
    return validate_battery(cases)


def _contract_dict(version) -> dict:
    return {name: vars(CHANNELS[name]) for name in contract_channels(version)}


def _grid_dict(g: Thevenin) -> dict:
    out = {
        "label": g.label,
        "sk_mva": g.sk_mva,
        "x_over_r": g.x_over_r,
        "z0_over_z1": g.z0_over_z1,
        "x0_over_r0": g.x0_over_r0,
    }
    if (
        g.c_kind is not None
    ):  # absent, not null: a battery without c re-serialises byte-equal
        out["c_kind"] = g.c_kind
    return out


def battery_json(cases, contract_version=CONTRACT_VERSION) -> str:
    """Deterministic manifest form at ``contract_version``: same cases give byte-equal text."""
    cases = validate_battery(cases, contract_version)
    doc = {
        "contract_version": contract_version,
        "channels": _contract_dict(contract_version),
        "cases": [
            {
                "case_id": c.case_id,
                "kind": c.kind,
                "trgc": c.trgc,
                "grid": _grid_dict(c.grid),
                "t_event_s": c.t_event_s,
                "t_end_s": c.t_end_s,
                "channels": list(c.channels),
                "params": dict(c.params),
                "source": c.source,
            }
            for c in cases
        ],
    }
    return json.dumps(doc, sort_keys=True, indent=1, allow_nan=False) + "\n"


def cases_from_json(text: str) -> tuple:
    """
    Inverse of :func:`battery_json`. Accepts each version in
    :data:`CONTRACT_VERSIONS` and checks the cases against it; refuses any
    other version, or a channel contract that differs from that version's.
    """
    try:
        doc = json.loads(text)
    except (
        ValueError,
        RecursionError,
    ) as exc:  # also a number too long, or nested too deep
        raise ContractError(f"battery JSON does not parse: {exc}") from exc
    if not isinstance(doc, dict):
        raise ContractError("battery JSON is not an object")
    version = doc.get("contract_version")
    if not isinstance(version, str):
        raise ContractError(f"battery contract_version {quoted(version)} is not a text")
    if doc.get("channels") != _contract_dict(version):
        raise ContractError("battery channel contract differs from this reader's")
    try:
        return validate_battery(
            (
                Case(
                    c["case_id"],
                    c["kind"],
                    c["trgc"],
                    Thevenin(
                        c["grid"]["label"],
                        c["grid"]["sk_mva"],
                        c["grid"]["x_over_r"],
                        c["grid"].get("z0_over_z1"),
                        c["grid"].get("x0_over_r0"),
                        c_kind=c["grid"].get("c_kind"),
                    ),
                    c["t_event_s"],
                    c["t_end_s"],
                    c["channels"],
                    c["params"],
                    c["source"],
                )
                for c in doc.get("cases", [])
            ),
            version,
        )
    except (KeyError, TypeError, AttributeError) as exc:
        raise ContractError(f"battery JSON case is malformed: {exc!r}") from exc


def file_sha256(data: bytes | str) -> str:
    """The SHA-256 a pack manifest gives one file (its bytes; text as UTF-8)."""
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def files_hash(files: Mapping) -> str:
    """
    A pack manifest's ``data_hash``: the SHA-256 of its ``{name: sha256}`` file
    list, one ``name:sha256`` line per file in name order. Both pack writers
    and the read-back call it, each file hashed from its bytes on disk
    (:func:`file_sha256`; GC-27).
    """
    return file_sha256("".join(f"{n}:{h}\n" for n, h in sorted(files.items())))


#: The pack file that holds the plant ratings (GC-13), hashed in the manifest.
RATINGS_JSON = "ratings.json"
#: The keys a pack's ratings carry, in ``ratings.json`` and in its manifest.
RATING_KEYS = ("rated_mw", "rated_mva", "rating_source", "campus_data_hash")
_HASH = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class PackRatings:
    """
    The plant ratings a pack's P and Q setpoints and channels are in pu of
    (GC-13): rated active (MW) and apparent (MVA) power, where they come from,
    and ``campus_data_hash``, the campus run the pack was built from
    (``schema.model_set.model_hash`` of its campus description, which is a
    frozen model set's ``model_hashes[variant]``). Refused: a rating that is
    not a finite number > 0, a blank source, a hash that is not 64 hex digits.
    """

    rated_mw: float
    rated_mva: float
    rating_source: str
    campus_data_hash: str

    def __post_init__(self):
        for name in ("rated_mw", "rated_mva"):
            v = getattr(self, name)
            if (
                isinstance(v, bool)
                or not isinstance(v, (int, float))
                or not math.isfinite(v)
                or v <= 0
            ):
                raise ContractError(
                    f"pack ratings: {name} must be a finite number > 0, got {v!r}"
                )
        if not isinstance(self.rating_source, str) or not self.rating_source.strip():
            raise ContractError("pack ratings: rating_source must be stated")
        if not isinstance(self.campus_data_hash, str) or not _HASH.fullmatch(
            self.campus_data_hash
        ):
            raise ContractError(
                f"pack ratings: campus_data_hash must be 64 hex digits, got {self.campus_data_hash!r}"
            )

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in RATING_KEYS}


def ratings_json(ratings: PackRatings) -> str:
    """Deterministic ``ratings.json`` text: the same ratings give byte-equal text."""
    if not isinstance(ratings, PackRatings):
        raise ContractError(
            f"pack ratings must be a PackRatings, got {type(ratings).__name__}"
        )
    return (
        json.dumps(ratings.as_dict(), indent=1, sort_keys=True, allow_nan=False) + "\n"
    )


def ratings_from_json(text: str) -> PackRatings:
    """Inverse of :func:`ratings_json`; refuses a malformed file or a key other than :data:`RATING_KEYS`."""
    try:
        doc = json.loads(text)
    except (
        ValueError,
        RecursionError,
    ) as exc:  # also a number too long, or nested too deep
        raise ContractError(f"{RATINGS_JSON} does not parse: {exc}") from exc
    if not isinstance(doc, dict) or set(doc) != set(RATING_KEYS):
        raise ContractError(f"{RATINGS_JSON} must hold exactly {list(RATING_KEYS)}")
    return PackRatings(**doc)


class PlantRatingsMismatch(ContractError):
    """Pack ratings that are not the campus's declared plant ratings (GC-28)."""


def _plant_rating(campus, field_name) -> tuple[float, str]:
    """The declared plant unit's ``field_name`` and its source (GC-28)."""
    unit = campus.plant.unit_id
    value = float(campus.units.at[unit, field_name])
    p = campus.params
    src = p.loc[(p["element"] == unit) & (p["param"] == field_name), "source"]
    return value, str(
        src.iloc[0]
    )  # ingest records a source with every tagged unit value


def plant_ratings(campus, campus_data_hash: str) -> PackRatings | None:
    """
    The pack ratings a campus states for its declared plant (GC-28):
    ``pcc.plant.unit``'s ``p_mw`` and ``s_mva`` (GC-04e), each with its
    source, bound to ``campus_data_hash``. None when the campus declares no
    plant: its ratings are then the caller's to state.
    """
    refuse_built(campus)
    if getattr(campus, "plant", None) is None:
        return None
    (mw, mw_src), (mva, mva_src) = (_plant_rating(campus, f) for f in ("p_mw", "s_mva"))
    return PackRatings(
        rated_mw=mw,
        rated_mva=mva,
        rating_source=f"campus plant {campus.plant.unit_id}: p_mw {mw_src}; s_mva {mva_src}",
        campus_data_hash=campus_data_hash,
    )


def check_plant_ratings(ratings: PackRatings, campus) -> str | None:
    """
    Refuse pack ratings that are not the campus's declared plant ratings
    (GC-28), naming both. Returns the plant's unit when they match, None
    when the campus declares no plant (nothing to check against). Equality
    is exact: both sides copy the same tagged campus value (JSON keeps a
    float's bits), so 15 and 15.0 match and 15.001 does not.
    """
    if not isinstance(ratings, PackRatings):
        raise ContractError(
            f"pack ratings must be a PackRatings, got {type(ratings).__name__}"
        )
    plant = plant_ratings(campus, ratings.campus_data_hash)
    if plant is None:
        return None
    if (ratings.rated_mw, ratings.rated_mva) != (plant.rated_mw, plant.rated_mva):
        raise PlantRatingsMismatch(
            f"The pack states {ratings.rated_mw} MW and {ratings.rated_mva} MVA "
            f"(from {ratings.rating_source}), but this campus's plant is rated "
            f"{plant.rated_mw} MW and {plant.rated_mva} MVA ({plant.rating_source}). "
            "Write the pack with the plant's ratings, or correct the campus."
        )
    return campus.plant.unit_id
