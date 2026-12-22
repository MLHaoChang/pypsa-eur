"""
PSS/E system-event cases and their psspy run scripts (DC study chain, issue 47).

The test battery (:mod:`gridspine.handoff.test_battery`) checks the plant at the
point of connection against a Thevenin source. A data-centre microgrid also
needs **system events** run on the campus network itself, each starting from
its own **dispatch point** (a RAW written at that operating point):

- ``unit_trip`` / ``bess_trip``: one machine (a synchronous unit or a battery
  converter) is tripped (``dist_machine_trip``);
- ``load_step``: one load's constant-MVA part PL steps by ``step_mw``;
- ``load_playback``: one load's constant-MVA part PL follows a sub-second
  series (the smoothed load of the chain's issues 06/07), read from a pack CSV;
- ``islanding``: the connection branch is opened (``dist_branch_trip``);
- ``bus_fault``: a bolted three-phase fault at an internal bus, cleared after
  ``duration_s``, optionally with a branch tripped at clearing. The bypass of
  each series capacitor our fault levels short is closed for the fault, as in
  the battery's fault scripts.

**Targets are RAW numbers.** A target is a bus number, a ``(bus, machine id)``,
a ``(bus, load id)`` or a branch ``(I, J, CKT)`` in the numbering of the RAW
the case runs on, never a name. :class:`RawIds` holds a RAW's id sets and
:func:`check_targets` refuses a case whose target or channel element is not in
them, or not of the right type (a speed channel on a battery converter).

**Channels.** Each channel is a quantity on one element, recorded by PSS/E and
written to the CSV as recorded: :data:`QUANTITIES` gives its element type,
psspy call and unit. Powers and field voltage are written in pu with their
base marked unverified: no public PSS/E document was cited for the base of
PELEC, QELEC or PMECH, and a wrong base scales a result silently by
MBASE/SBASE (DC 47 plan GO, D1), so no MW column is derived. Bus frequency is
the recorded deviation in pu of the base frequency, for the same reason.

**Loads.** Every script converts the loads with the battery's split (P 100 %
constant current, Q 100 % constant admittance, :data:`CONL_SPLIT`), so after
``conl`` the constant-MVA part PL of every load is 0. A load step or a playback
sample sets PL to the step or the series value: a change of that many MW in
constant MVA on top of the converted load (D3).

**Grid.** Every script sets the source impedance of each in-service grid
machine to its dispatch point's short-circuit data at the case's own
``grid_corner`` (:data:`GRID_CORNERS`), with the battery's formula. Every kind
runs at both corners, but one (:data:`ONE_CORNER`); a case without a twin at the
other corner says why (``other_corner_not_run``).

**Playback** is a zero-order hold: at each sample time ``T_EVENT + t`` the
script sets PL to the sample's value, then runs to the next sample (the last
holds to ``T_END``). Samples are relative to the dispatch point's load. The
series is one window of a stored run, named by its :class:`PlaybackSource`: its
load is the target, its hour the dispatch point's. The first sample's own jump
against the dispatch point is a step of the case and is in the manifest. The
script reads the series from its pack CSV (``open(..., 'r')`` on a declared
input only, :func:`psspy_scripts.check_script`), checks the row count, and
refuses to run (``SystemExit``) when two samples are closer than the run's time
step DELT. Up front a series is refused when samples are closer than
:data:`MIN_PLAYBACK_DT_S` or more than :data:`MAX_PLAYBACK_SAMPLES` (D4).

The psspy calls were written without a PSS/E licence (:data:`PENDING`):
:data:`SYSTEM_EVENT_CALLS` and :data:`SYSTEM_CHANNEL_CALLS` state per kind and
quantity which calls are used and what is unverified. They sit beside the
battery's ``EVENT_CALLS`` / ``CHANNEL_CALLS``, which stay one row per battery
kind and channel.

**Dispatch points in the pack** (:mod:`gridspine.handoff.psse_pack`): each is
one RAW, ``dp_<label>.raw``, with its ids from :func:`dispatch_ids`. A dispatch
point the RAW cannot hold is refused whole: an open line or transformer switch,
or a closed bus-bus switch, is not in the RAW, so every case on it would start
from other flows than the dispatch point's.
"""

import itertools
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from gridspine.handoff.dyr_writer import machine_records
from gridspine.handoff.psspy_scripts import (
    FNSL_OPTIONS,
    MAKEDIRS,
    PENDING,
    RESULTS_DIR,
    _bypass_lines,
    _is_positive_int,
    _pack_local,
    _run_call,
    check_script,
)
from gridspine.handoff.raw_writer import ZX_PU, fault_bypasses, raw_elements
from gridspine.handoff.test_battery import (
    Thevenin,
    thevenin_impedances_ohm,
    voltage_factor,
)
from gridspine.schema.contracts import ContractError, quoted
from gridspine.static import series_caps as SC

#: kind -> (psspy calls used, note)
SYSTEM_EVENT_CALLS = {
    "unit_trip": (
        ("dist_machine_trip",),
        "trips the synchronous machine (bus, id); signature (ibus, id) unverified",
    ),
    "bess_trip": (
        ("dist_machine_trip",),
        "trips the battery converter machine (bus, id); signature unverified",
    ),
    "load_step": (
        ("load_chng_5",),
        "sets the constant-MVA part PL (realar[0]) to step_mw; PL is 0 after conl "
        "with CONL_SPLIT [PI, PY, QI, QY] = [100, 0, 0, 100] %, so the step is "
        "step_mw in constant MVA; intgar and realar layouts unverified",
    ),
    "load_playback": (
        ("load_chng_5", "dsrval", "run"),
        "zero-order hold: PL (0 after conl with CONL_SPLIT) set to each sample, "
        "then run to the next; intgar and realar layouts unverified",
    ),
    "islanding": (
        ("dist_branch_trip",),
        "opens the connection branch (I, J, CKT); signature unverified",
    ),
    "bus_fault": (
        (
            "dist_bus_fault",
            "dist_clear_fault",
            "dist_branch_trip",
            "dist_branch_close",
        ),
        "bolted three-phase fault, units=1 with the default [0, -2e11] MVA as the "
        "battery's fault_3ph row; base kV argument, clearing branch trip and the "
        "close and trip of a series capacitor's bypass unverified",
    ),
}

#: kind -> required parameters (no other is accepted)
SYSTEM_KIND_PARAMS = {
    "unit_trip": (),
    "bess_trip": (),
    "load_step": ("step_mw",),
    "load_playback": (),
    "islanding": (),
    "bus_fault": ("duration_s", "base_kv"),
}

#: target type per kind
_TARGET = {
    "unit_trip": "machine",
    "bess_trip": "bess",
    "load_step": "load",
    "load_playback": "load",
    "islanding": "branch",
    "bus_fault": "bus",
}


@dataclass(frozen=True)
class Quantity:
    element: str  # "machine", "bess" or "bus"
    code: int | None  # machine_array_channel code; None for a bus channel
    unit: str
    meaning: str


#: channel quantity -> what it records; written as recorded (module docstring)
QUANTITIES = {
    "angle_deg": Quantity("machine", 1, "deg", "rotor angle"),
    "speed_pu": Quantity("machine", 7, "pu", "speed deviation; base unverified"),
    "pelec_pu": Quantity("machine", 2, "pu", "electrical power; base unverified"),
    "pmech_pu": Quantity("machine", 6, "pu", "mechanical power; base unverified"),
    "efd_pu": Quantity("machine", 5, "pu", "field voltage"),
    "bess_p_pu": Quantity("bess", 2, "pu", "active power; base unverified"),
    "bess_q_pu": Quantity("bess", 3, "pu", "reactive power; base unverified"),
    "fdev_pu": Quantity("bus", None, "pu", "frequency deviation; base unverified"),
}

#: quantity -> (psspy call, note)
SYSTEM_CHANNEL_CALLS = {
    q: (
        "bus_frequency_channel" if d.code is None else "machine_array_channel",
        d.meaning
        if d.code is None
        else f"code {d.code} ({d.meaning}); code unverified",
    )
    for q, d in QUANTITIES.items()
}

#: the load conversion every system script uses: [PI, PY, QI, QY] percentages
CONL_SPLIT = (100.0, 0.0, 0.0, 100.0)
#: the finest playback sample spacing accepted up front (s); the script also
#: refuses one finer than its time step DELT
MIN_PLAYBACK_DT_S = 0.001
#: the most playback samples one case may carry (each is a run stop)
MAX_PLAYBACK_SAMPLES = 20000
#: one pack's caps, over all its cases (Security (15) S2)
MAX_CASES = 24
MAX_DISPATCH_POINTS = 6
MAX_PACK_SAMPLES = 100_000
#: the shortest fault accepted up front (s); the script also refuses one
#: shorter than its time step DELT
MIN_FAULT_S = 0.001
#: the longest ``other_corner_not_run`` (characters)
MAX_REASON = 200
#: relative tolerance of a bus_fault's base_kv against the RAW's BASKV
BASE_KV_RTOL = 1e-9
#: a load may end this far below 0 MW: half the RAW's last PL digit
_LOAD_TOL_MW = 5e-4
PLAYBACK_HEADER = "t_rel [s],delta_mw [MW]"
_ID = re.compile(r"[a-z0-9_]{1,64}")
_MID = re.compile(r"[A-Za-z0-9]{1,2}")
#: the time tolerance (s) of the spacing checks, so a grid k*dt passes
_TIME_EPS = 1e-9


def _number(v) -> bool:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return math.isfinite(float(v))
    except OverflowError:  # an int too large for a float
        return False


def _fail(cid, msg):
    raise ContractError(f"system case {cid}: {msg}")


def capped(items, cap, what) -> tuple:
    """``items`` as a tuple, refused when it holds more than ``cap``; at most
    ``cap + 1`` are read, so an endless iterator refuses at once."""
    out = tuple(itertools.islice(items, cap + 1))
    if len(out) > cap:
        raise ContractError(f"{what}: more than {cap}")
    return out


def check_caps(cases, points, what, caps=None) -> tuple:
    """
    ``cases`` as a tuple of :class:`SystemCase`, refused when they or the
    dispatch ``points`` hold more than ``caps`` (cases, dispatch points,
    playback samples; default one pack's), or when one is no system case.
    """
    n_cases, n_points, n_samples = caps or (
        MAX_CASES,
        MAX_DISPATCH_POINTS,
        MAX_PACK_SAMPLES,
    )
    cases = capped(cases, n_cases, f"{what}: system cases")
    for c in cases:
        if not isinstance(c, SystemCase):
            raise ContractError(f"{quoted(c)} is not a SystemCase")
    if len(points) > n_points:
        raise ContractError(
            f"{what}: {len(points)} dispatch points, more than {n_points}"
        )
    total = sum(len(c.playback) for c in cases)
    if total > n_samples:
        raise ContractError(f"{what}: {total} playback samples, more than {n_samples}")
    return cases


#: A case's grid corner -> the ext_grid columns of its Sk'' and R/X, and the
#: battery's Sk level and c for it (``default_battery``'s corners). c at the
#: maximum corner is c_min, not IEC 60909's c_max for a maximum fault current: a
#: time-domain run starts near 1.0 pu, not at c x Un, so with c = 1.0 (above
#: 1 kV) the source gives the entered Sk''max current; c_max gives about 9 % less.
GRID_CORNERS = {
    "minimum": ("s_sc_min_mva", "rx_min", "skmin", "c_max"),
    "maximum": ("s_sc_max_mva", "rx_max", "skmax", "c_min"),
}
#: The kinds that run at one corner only, and why. The grid machine is the
#: power flow's swing and holds its own bus voltage, so both corners start from
#: one campus state, and an opened connection leaves its impedance out.
ONE_CORNER = {
    "islanding": ("minimum", "the grid's strength does not affect this case"),
}
#: What a playback series was read from (``PlaybackSource.kind``).
SOURCE_KINDS = ("hires_window", "smoothing_run")
_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class PlaybackSource:
    """
    Where a load_playback series comes from: one window of a stored run. The
    window is hour ``hour`` of ``period`` of the solve ``network_sha256``;
    ``load`` is the campus load it belongs to, and each sample is that load's
    MW minus ``dispatch_load_mw``, its MW at the dispatch point.
    """

    kind: str  # one of SOURCE_KINDS
    digest: str  # the stored run's own digest
    network_sha256: str  # the solve it was made from
    period: int
    hour: int
    start_s: float  # of the window, in the hour
    length_s: float
    load: str  # the campus load's unit id
    dispatch_load_mw: float

    def __post_init__(self):
        def no(name, why):
            raise ContractError(
                f"playback source: {name}: {quoted(getattr(self, name))} {why}"
            )

        if not isinstance(self.kind, str) or self.kind not in SOURCE_KINDS:
            no("kind", f"is not one of {list(SOURCE_KINDS)}")
        for name in ("digest", "network_sha256"):
            v = getattr(self, name)
            if not isinstance(v, str) or not _DIGEST.fullmatch(v):
                no(name, "is not 64 lower-case hex digits")
        for name in ("period", "hour"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                no(name, "is not a whole number of 0 or more")
        for name in ("start_s", "length_s", "dispatch_load_mw"):
            if not (_number(getattr(self, name)) and getattr(self, name) >= 0):
                no(name, "is not a finite number of 0 or more")
        if self.length_s <= 0:
            no("length_s", "is not above 0")
        if self.start_s + self.length_s > 3600 + _TIME_EPS:
            no("length_s", f"runs past the end of the hour from start_s={self.start_s}")
        if not isinstance(self.load, str) or not self.load:
            no("load", "is not a load's unit id")


@dataclass(frozen=True)
class SysChannel:
    """One recorded channel: ``quantity`` on bus ``bus`` (and machine ``mid``)."""

    quantity: str
    bus: int
    mid: str | None = None

    @property
    def name(self) -> str:
        tail = str(self.bus) if self.mid is None else f"{self.bus}_{self.mid}"
        return f"{self.quantity}__{tail}"

    @property
    def unit(self) -> str:
        return QUANTITIES[self.quantity].unit

    @property
    def element(self) -> tuple:
        """The element id: ``(bus,)`` for a bus channel, else ``(bus, mid)``."""
        bus_channel = QUANTITIES[self.quantity].element == "bus"
        return (self.bus,) if bus_channel else (self.bus, self.mid)


@dataclass(frozen=True)
class SystemCase:
    case_id: str
    kind: str
    dispatch_point: str
    raw: str
    t_event_s: float
    t_end_s: float
    target: tuple
    channels: tuple
    grid_corner: str  # a GRID_CORNERS key; required, so every case states its own
    params: Mapping = field(default_factory=dict)
    clear_branch: tuple | None = None
    playback: tuple = ()
    source: PlaybackSource | None = None  # a load_playback case's, required
    #: why the case is not run at the other grid corner; "" when a case is there
    other_corner_not_run: str = ""

    def __post_init__(self):
        cid = self.case_id
        if not isinstance(cid, str) or not _ID.fullmatch(cid):
            raise ContractError(f"system case id {cid!r}: not a lower-case id")
        if not isinstance(self.kind, str) or self.kind not in SYSTEM_KIND_PARAMS:
            _fail(cid, f"kind: unknown {self.kind!r}; known {list(SYSTEM_KIND_PARAMS)}")
        if not isinstance(self.dispatch_point, str) or not _ID.fullmatch(
            self.dispatch_point
        ):
            _fail(
                cid, f"dispatch_point: {self.dispatch_point!r} is not a lower-case id"
            )
        _pack_local(f"system case {cid}: raw", self.raw)
        if (
            not isinstance(self.grid_corner, str)
            or self.grid_corner not in GRID_CORNERS
        ):
            _fail(
                cid,
                f"grid_corner: unknown {self.grid_corner!r}; known {list(GRID_CORNERS)}",
            )
        self._check_corners()
        for name in ("t_event_s", "t_end_s"):
            v = getattr(self, name)
            if not _number(v):
                _fail(cid, f"{name}: {v!r} is not a finite number")
            object.__setattr__(self, name, float(v))
        if self.t_event_s <= 0:
            _fail(cid, f"t_event_s: {self.t_event_s} must be > 0")
        if self.t_event_s >= self.t_end_s:
            _fail(
                cid, f"t_event_s: {self.t_event_s} is not before t_end_s={self.t_end_s}"
            )
        object.__setattr__(
            self, "target", _element(cid, "target", _TARGET[self.kind], self.target)
        )
        self._check_params()
        self._check_clear_branch()
        self._check_playback()
        self._check_channels()

    def _check_params(self):
        cid = self.case_id
        if not isinstance(self.params, Mapping):
            _fail(cid, f"params: must be a mapping, got {type(self.params).__name__}")
        params, need = dict(self.params), SYSTEM_KIND_PARAMS[self.kind]
        missing = [p for p in need if p not in params]
        if missing:
            _fail(cid, f"params: kind {self.kind} needs {missing}")
        extra = sorted(set(params) - set(need), key=str)
        if extra:
            _fail(cid, f"params: kind {self.kind} takes no {extra}")
        for p, v in params.items():
            if not _number(v):
                _fail(cid, f"params.{p}: {v!r} is not a finite number")
            params[p] = float(v)
        if "step_mw" in params and params["step_mw"] == 0:
            _fail(cid, "params.step_mw: must be nonzero")
        if "base_kv" in params and params["base_kv"] <= 0:
            _fail(cid, f"params.base_kv: {params['base_kv']} must be > 0")
        if "duration_s" in params:
            d = params["duration_s"]
            if d < MIN_FAULT_S:
                _fail(cid, f"params.duration_s: {d} is below {MIN_FAULT_S} s")
            if self.t_event_s + d >= self.t_end_s:
                _fail(
                    cid,
                    f"params.duration_s: the fault clears at {self.t_event_s + d} s, "
                    f"not before t_end_s={self.t_end_s}",
                )
        object.__setattr__(
            self, "params", MappingProxyType(dict(sorted(params.items())))
        )

    def _check_corners(self):
        cid, why = self.case_id, self.other_corner_not_run
        if (
            not isinstance(why, str)
            or len(why) > MAX_REASON
            or why != " ".join(why.split())
            or not why.isprintable()
        ):
            _fail(
                cid,
                f"other_corner_not_run: {quoted(why)} is not one line of at most "
                f"{MAX_REASON} characters",
            )
        if self.kind in ONE_CORNER:
            corner, reason = ONE_CORNER[self.kind]
            if self.grid_corner != corner:
                _fail(cid, f"grid_corner: {self.kind} runs at the {corner} corner only: {reason}")
            if why:
                _fail(cid, f"other_corner_not_run: {self.kind} has one corner: {reason}")

    def _check_clear_branch(self):
        cid = self.case_id
        if self.clear_branch is None:
            return
        if self.kind != "bus_fault":
            _fail(cid, f"clear_branch: kind {self.kind} clears no fault")
        object.__setattr__(
            self,
            "clear_branch",
            _element(cid, "clear_branch", "branch", self.clear_branch),
        )

    def _check_playback(self):
        cid = self.case_id
        rows = self.playback
        if self.kind != "load_playback":
            if rows:
                _fail(cid, f"playback: kind {self.kind} takes no playback series")
            if self.source is not None:
                _fail(cid, f"source: kind {self.kind} takes no playback series")
            return
        if not isinstance(self.source, PlaybackSource):
            _fail(cid, "source: a load_playback case needs its PlaybackSource")
        if not isinstance(rows, (tuple, list)) or not rows:
            _fail(cid, "playback: a load_playback case needs a non-empty series")
        if len(rows) > MAX_PLAYBACK_SAMPLES:
            _fail(
                cid,
                f"playback: {len(rows)} samples, more than {MAX_PLAYBACK_SAMPLES}",
            )
        out = []
        for k, row in enumerate(rows):
            if not isinstance(row, (tuple, list)) or len(row) != 2:
                _fail(cid, f"playback[{k}]: {row!r} is not a (t_rel_s, delta_mw) pair")
            t, d = row
            if not _number(t) or not _number(d):
                _fail(cid, f"playback[{k}]: {row!r} is not two finite numbers")
            out.append((float(t), float(d)))
        if out[0][0] != 0.0:
            _fail(cid, f"playback[0]: t_rel_s={out[0][0]} must be 0 (the event time)")
        for k in range(1, len(out)):
            dt = out[k][0] - out[k - 1][0]
            if not dt >= MIN_PLAYBACK_DT_S - _TIME_EPS:
                _fail(
                    cid,
                    f"playback[{k}]: spacing {dt} s is below {MIN_PLAYBACK_DT_S} s "
                    "or not increasing",
                )
        if self.t_event_s + out[-1][0] >= self.t_end_s:
            _fail(
                cid,
                f"playback[{len(out) - 1}]: last sample at "
                f"{self.t_event_s + out[-1][0]} s is not before t_end_s={self.t_end_s}",
            )
        if out[-1][0] >= self.source.length_s + _TIME_EPS:
            _fail(
                cid,
                f"playback[{len(out) - 1}]: the last sample at {out[-1][0]} s is past "
                f"the source's window of {self.source.length_s} s",
            )
        object.__setattr__(self, "playback", tuple(out))

    def _check_channels(self):
        cid = self.case_id
        if not isinstance(self.channels, (tuple, list)) or not self.channels:
            _fail(cid, "channels: names no output channels")
        out = []
        for k, ch in enumerate(self.channels):
            if not isinstance(ch, SysChannel):
                _fail(cid, f"channels[{k}]: {ch!r} is not a SysChannel")
            q = QUANTITIES.get(ch.quantity) if isinstance(ch.quantity, str) else None
            if q is None:
                _fail(cid, f"channels[{k}]: unknown quantity {ch.quantity!r}")
            if q.element == "bus" and ch.mid is not None:
                _fail(
                    cid, f"channels[{k}]: {ch.quantity} is a bus channel, no machine id"
                )
            _element(cid, f"channels[{k}]", q.element, ch.element)
            out.append(ch)
        names = [c.name for c in out]
        if len(set(names)) != len(names):
            _fail(cid, f"channels: repeats a channel in {names}")
        object.__setattr__(self, "channels", tuple(out))

    @property
    def playback_file(self) -> str | None:
        return f"{self.case_id}.playback.csv" if self.kind == "load_playback" else None


def _element(cid, label, kind, value):
    """``value`` checked as a ``kind`` element id: bus, (bus, id) or (I, J, CKT)."""
    t = tuple(value) if isinstance(value, (tuple, list)) else None
    if kind == "bus":
        if t is None or len(t) != 1 or not _is_positive_int(t[0]):
            _fail(cid, f"{label}: {value!r} is not a (positive int bus,) tuple")
        return t
    if kind == "branch":
        ok = (
            t is not None
            and len(t) == 3
            and _is_positive_int(t[0])
            and _is_positive_int(t[1])
            and t[0] != t[1]
            and isinstance(t[2], str)
            and _MID.fullmatch(t[2])
        )
        if not ok:
            _fail(cid, f"{label}: {value!r} is not an (I, J, CKT) branch")
        return t
    if (
        t is None
        or len(t) != 2
        or not _is_positive_int(t[0])
        or not (isinstance(t[1], str) and _MID.fullmatch(t[1]))
    ):
        _fail(cid, f"{label}: {value!r} is not a (bus, 1-2 character id) {kind}")
    return t


@dataclass(frozen=True)
class GridMachine:
    """One in-service grid machine of a RAW, with its short-circuit data."""

    where: str  # the dispatch point and grid source, for a refusal
    bus: int
    mid: str
    mbase_mva: float
    kv: float
    data: Mapping  # each GRID_CORNERS column -> the network's value, unchecked


@dataclass(frozen=True)
class GridSource:
    """
    One grid machine and the source impedance a script sets on it: its dispatch
    point's short-circuit data at the case's corner (:func:`grid_source`).
    """

    bus: int
    mid: str
    mbase_mva: float
    sk_mva: float
    r_over_x: float
    c: float
    z1_pu: tuple  # (R, X) on ``mbase_mva``


def grid_source(machine: GridMachine, corner: str) -> GridSource:
    """
    ``machine`` at a :data:`GRID_CORNERS` corner, by the battery's Thevenin
    formula, or a ContractError when that corner's Sk'' or R/X is missing, not
    finite or not > 0.
    """
    sk_col, rx_col, label, c_kind = GRID_CORNERS[corner]
    sk_mva, r_over_x = (machine.data.get(col) for col in (sk_col, rx_col))
    for name, v in ((sk_col, sk_mva), (rx_col, r_over_x)):
        if not (_number(v) and v > 0):
            raise ContractError(
                f"{machine.where}: {name} {v!r} is not a finite number > 0"
            )
    grid = Thevenin(label, float(sk_mva), 1.0 / float(r_over_x), c_kind=c_kind)
    kv, mbase = machine.kv, machine.mbase_mva
    z = thevenin_impedances_ohm(grid, kv)[0] * mbase / kv**2
    if not (math.isfinite(z.real) and math.isfinite(z.imag) and z.real > 0 and z.imag > 0):
        raise ContractError(
            f"{machine.where}: {sk_col} {sk_mva!r} and {rx_col} {r_over_x!r} give a source "
            f"impedance of {z.real!r} + j{z.imag!r} pu, not two finite numbers > 0"
        )
    return GridSource(
        machine.bus,
        machine.mid,
        mbase,
        float(sk_mva),
        float(r_over_x),
        voltage_factor(grid, kv),
        (z.real, z.imag),
    )


def case_grids(case: SystemCase, ids) -> tuple:
    """The :class:`GridSource` of every grid machine ``case``'s script sets."""
    try:
        return tuple(grid_source(g, case.grid_corner) for g in ids.grids)
    except ContractError as e:
        _fail(case.case_id, f"grid_corner {case.grid_corner}: {e}")


def _grid_machines(net, label, raw) -> tuple:
    """Every in-service grid source of a dispatch point, from its own network."""
    mbase = {(num, mid.strip()): mva for _, num, mid, mva, _ in machine_records(net)}
    swings = [k for k, m in raw.machines.items() if m.kind == "swing"]
    return tuple(
        GridMachine(
            f"dispatch point {label}: grid source {e['name']!r}",
            *k,
            mbase[k],
            float(net.bus.at[e["bus"], "vn_kv"]),
            {
                col: e.get(col)
                for sk, rx, *_ in GRID_CORNERS.values()
                for col in (sk, rx)
            },
        )
        for k, (_, e) in zip(swings, net.ext_grid.iterrows(), strict=True)
        if raw.machines[k].on and raw.buses[k[0]][0]
    )


@dataclass(frozen=True)
class RawIds:
    """
    What one RAW holds, in its own numbering (raw_writer's). The id sets carry
    every record; ``off`` names those out of service as ``(kind, element)``, a
    branch as in ``branches``.
    """

    buses: frozenset
    machines: frozenset  # synchronous machines (bus, id)
    bess: frozenset  # battery converter machines (bus, id)
    loads: frozenset  # (bus, id)
    branches: frozenset  # (I, J, CKT), either orientation accepted
    off: frozenset  # (kind, element) out of service, by its STAT or its bus
    bus_kv: Mapping  # bus -> BASKV
    load_mw: Mapping  # (bus, id) -> PL, the dispatch point's load
    grids: tuple  # the GridMachine of every grid machine in service
    #: (bus, id) -> the campus load's unit id, for a playback's source
    load_units: Mapping = field(default_factory=dict)
    #: the (I, J, CKT) bypass branches a fault closes (``raw_writer.fault_bypasses``)
    fault_bypasses: tuple = ()

    def is_off(self, kind, element) -> bool:
        if kind == "branch":
            i, j, c = element
            return bool({(kind, (i, j, c)), (kind, (j, i, c))} & self.off)
        return (kind, tuple(element)) in self.off

    def has(self, kind, element) -> bool:
        if kind == "bus":
            return element[0] in self.buses
        if kind == "branch":
            i, j, c = element
            return (i, j, c) in self.branches or (j, i, c) in self.branches
        return (
            tuple(element)
            in {
                "machine": self.machines,
                "bess": self.bess,
                "load": self.loads,
            }[kind]
        )


def check_targets(case: SystemCase, ids: RawIds) -> None:
    """
    Refuse a case whose target or channel element is not of its type in ``ids``
    or is out of service there, a bus fault whose ``base_kv`` is not the RAW's
    BASKV, a load change that takes the load below 0 MW, and a playback whose
    source is another load's, or relative to another MW than the target's.
    """
    cid = case.case_id
    checks = [("target", _TARGET[case.kind], case.target)]
    if case.clear_branch is not None:
        checks.append(("clear_branch", "branch", case.clear_branch))
    for ch in case.channels:
        checks.append(
            (f"channel {ch.name}", QUANTITIES[ch.quantity].element, ch.element)
        )
    for label, kind, el in checks:
        if not ids.has(kind, el):
            what = {"machine": " as a genset", "bess": " as a battery converter"}
            _fail(
                cid,
                f"{label}: {kind} {el!r} is not in RAW {case.raw}{what.get(kind, '')}",
            )
        if ids.is_off(kind, el):
            _fail(
                cid,
                f"{label}: {kind} {el!r} is out of service at dispatch point "
                f"{case.dispatch_point}",
            )
    if case.kind == "bus_fault":
        kv, raw_kv = case.params["base_kv"], ids.bus_kv[case.target[0]]
        if not math.isclose(kv, raw_kv, rel_tol=BASE_KV_RTOL):
            _fail(
                cid,
                f"params.base_kv: {kv} kV is not the BASKV {raw_kv} kV of bus "
                f"{case.target[0]} in RAW {case.raw}",
            )
    if _TARGET[case.kind] == "load":
        load = ids.load_mw[case.target]
        if case.kind == "load_step":
            label, change = "params.step_mw", case.params["step_mw"]
        else:
            label, change = "playback", min(d for _, d in case.playback)
        if load + change < -_LOAD_TOL_MW:
            _fail(
                cid,
                f"{label}: {change} MW on the dispatch point's {load} MW takes load "
                f"{case.target!r} below 0 MW; a load only draws",
            )
    if case.source is not None:
        load, own = ids.load_mw[case.target], ids.load_units.get(case.target)
        if case.source.load != own:
            _fail(
                cid,
                f"source.load: the series is load {quoted(case.source.load)}'s, and the "
                f"target {case.target!r} is {quoted(own)}",
            )
        if abs(case.source.dispatch_load_mw - load) > _LOAD_TOL_MW:
            _fail(
                cid,
                f"source.dispatch_load_mw: the series is relative to "
                f"{case.source.dispatch_load_mw} MW, and dispatch point "
                f"{case.dispatch_point} has {load} MW there",
            )


def _refuse_switches(net, label):
    """Refuse a dispatch point with a switch state ``write_raw`` does not write."""
    caps = SC.series_caps(net, live_only=False)
    bypassed = {
        frozenset((int(a), int(b))) for a, b in zip(caps["from_bus"], caps["to_bus"])
    }
    branch = {"l": ("line", net.line), "t": ("transformer", net.trafo)}
    for k, sw in net.switch.iterrows():
        closed, bus, el = bool(sw["closed"]), int(sw["bus"]), int(sw["element"])
        if sw["et"] == "b":
            if closed and frozenset((bus, el)) not in bypassed:
                raise ContractError(
                    f"dispatch point {label}: closed switch {k} joins buses "
                    f"{net.bus.at[bus, 'name']!r} and {net.bus.at[el, 'name']!r}; the "
                    "RAW does not join them"
                )
        elif not closed:
            what, table = branch.get(sw["et"], (f"element ({sw['et']})", None))
            if table is not None and not table.at[el, "in_service"]:
                continue  # the RAW writes it out of service
            name = el if table is None else table.at[el, "name"]
            raise ContractError(
                f"dispatch point {label}: switch {k} opens {what} {name!r}; the RAW "
                "would write it closed"
            )


def _refuse_not_finite(net, label):
    """Refuse a dispatch point whose power or setpoint the RAW would write as nan."""
    for table, cols in (
        ("load", ("p_mw", "q_mvar", "scaling")),
        ("sgen", ("p_mw", "q_mvar", "scaling")),
        ("gen", ("p_mw", "vm_pu", "scaling")),
        ("ext_grid", ("vm_pu",)),
    ):
        for _, row in net[table].iterrows():
            for col in cols:
                if not math.isfinite(row[col]):
                    raise ContractError(
                        f"dispatch point {label}: {table} {row['name']!r}: {col} "
                        f"{row[col]!r} is not a finite number"
                    )


def dispatch_ids(campus, label) -> RawIds:
    """
    The :class:`RawIds` of the RAW ``write_raw`` writes for ``campus`` (the
    dispatch point's hour campus). Synchronous machines are its gensets and BESS
    its batteries; the grid equivalent and every other machine is neither.
    Refused: a switch state the RAW does not hold, a power or setpoint that is
    not finite, and an in-service bus with no in-service grid source.
    """
    from pandapower.topology import unsupplied_buses

    net = campus.net
    _refuse_switches(net, label)
    _refuse_not_finite(net, label)
    dead = sorted(
        str(net.bus.at[b, "name"])
        for b in unsupplied_buses(net)
        if net.bus.at[b, "in_service"]
    )
    if dead:
        raise ContractError(
            f"dispatch point {label}: no in-service grid source supplies bus(es) "
            f"{dead}; the RAW has no swing bus there"
        )
    raw = raw_elements(net)
    kinds = campus.units["kind"].to_dict()
    of_kind = {
        element: frozenset(
            k for k, m in raw.machines.items() if kinds.get(m.name) == kind
        )
        for element, kind in (("machine", "genset"), ("bess", "bess"))
    }
    live = {num for num, (on, _kv) in raw.buses.items() if on}
    off = {("bus", (num,)) for num in raw.buses if num not in live}
    off |= {
        ("load", k) for k, (on, _pl) in raw.loads.items() if not on or k[0] not in live
    }
    off |= {
        (element, k)
        for element, keys in of_kind.items()
        for k in keys
        if not raw.machines[k].on or k[0] not in live
    }
    off |= {
        ("branch", k)
        for k, on in raw.branches.items()
        if not on or not {k[0], k[1]} <= live
    }
    return RawIds(
        buses=frozenset(raw.buses),
        machines=of_kind["machine"],
        bess=of_kind["bess"],
        loads=frozenset(raw.loads),
        branches=frozenset(raw.branches),
        off=frozenset(off),
        bus_kv={num: kv for num, (_on, kv) in raw.buses.items()},
        load_mw={k: pl for k, (_on, pl) in raw.loads.items()},
        load_units=dict(zip(raw.loads, net.load["name"].astype(str), strict=True)),
        grids=_grid_machines(net, label, raw),
        fault_bypasses=tuple((i, j, ckt) for _, i, j, ckt in fault_bypasses(net)),
    )


@dataclass(frozen=True)
class Genset:
    """One genset of a dispatch point as its hour runs it (issue 89: the RAW
    models every built unit as one machine)."""

    unit: str
    p_mw: float
    running: int  # units that carry ``p_mw``, at the fewest
    built: int
    unit_mw: float | None  # None when the campus states no unit size


@dataclass(frozen=True)
class DispatchPoint:
    """
    One hour of a solve as a system case's starting point: ``campus`` is that
    hour's RAW campus and ``network_sha256`` the solve's network file.
    """

    period: int
    hour: int
    network_sha256: str
    campus: object
    gensets: tuple  # a Genset per genset with a stated unit size

    def __post_init__(self):
        for name in ("period", "hour"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise ContractError(
                    f"dispatch point: {name}: {quoted(v)} is not a whole number of 0 or more"
                )
        sha = self.network_sha256
        if not isinstance(sha, str) or not _DIGEST.fullmatch(sha):
            raise ContractError(
                f"dispatch point: network_sha256: {quoted(sha)} is not 64 lower-case hex digits"
            )


#: ``not_held`` handling: what PSS/E does with a value the RAW must fill
SOLVED = "starting value, solved"
ASSUMED = "assumed"
SET = "replaced by each script"


def _source_impedance(campus, name, mbase, xdpp) -> tuple:
    """
    The assumed part of a machine's source impedance, as ``(field, reason)``;
    ``xdpp`` is the X''d the RAW has as its ZX, or None.
    """
    if xdpp is None:
        return (
            "ZR, ZX",
            f"assumed 0 and {ZX_PU:g} pu on {mbase:g} MVA: it has no X''d in the .dyr",
        )
    p = campus.params
    rx = p[(p["element"] == name) & (p["param"] == "rx_sc")]["value"].iloc[0]
    return (
        "ZR",
        f"assumed 0; the pack's .seq has R = rx_sc X''d = {float(rx) * xdpp:g} pu for "
        "this machine",
    )


def whole_gensets(point: DispatchPoint) -> list:
    """:func:`not_held` rows of the running gensets that stand for several units."""
    return [
        {
            "element": g.unit,
            "field": "MBASE, H",
            "handling": ASSUMED,
            "reason": f"one machine stands for all {g.built} built units of {g.unit_mw:g} MW, "
            f"and {g.running} of them carry this hour's {g.p_mw:g} MW: its rating and "
            f"inertia are those of all {g.built}, and a unit_trip loses the whole genset",
        }
        for g in point.gensets
        if g.running and g.built > 1
    ]


def not_held(campus, xdpp) -> list:
    """
    The values ``write_raw`` fills that the dispatch point does not hold, as
    ``[{element, field, handling, reason}]``: those the power flow solves are
    starting values, the others are inputs every case runs on. Machines out of
    service are left out: they act on nothing. ``xdpp`` is ``write_raw``'s, the
    X''d it writes as ZX.
    """
    net = campus.net
    raw = raw_elements(net)
    mbase = {(num, mid.strip()): mva for _, num, mid, mva, _ in machine_records(net)}
    out = [
        {
            "element": "every bus",
            "field": "VM, VA",
            "handling": SOLVED,
            "reason": "flat start; the power flow solves them",
        }
    ]
    sgens = set(net.sgen["name"])
    for (bus, mid), (name, on, kind, qg) in raw.machines.items():
        if not on or not raw.buses[bus][0]:
            continue
        element = f"{name} (bus {bus}, id '{mid}')"
        if kind == "swing":
            z = ("ZR, ZX", f"0 and {ZX_PU:g} pu; see the grid of each case")
        else:
            z = _source_impedance(campus, name, mbase[bus, mid], xdpp.get((bus, mid)))
        out.append(
            {
                "element": element,
                "field": z[0],
                "handling": SET if kind == "swing" else ASSUMED,
                "reason": z[1],
            }
        )
        if kind == "fixed":
            out.append(
                {
                    "element": element,
                    "field": "QG",
                    "handling": ASSUMED,
                    "reason": f"assumed {qg:g} Mvar: the dispatch point does not hold Q; "
                    "the cases run without its reactive support",
                }
            )
            continue
        out.append(
            {
                "element": element,
                "field": "PG, QG" if kind == "swing" else "QG",
                "handling": SOLVED,
                "reason": "the power flow solves it"
                + ("" if kind == "swing" else " within QB to QT"),
            }
        )
        if name in sgens:
            out.append(
                {
                    "element": element,
                    "field": "VS",
                    "handling": ASSUMED,
                    "reason": "assumed 1 pu: the dispatch point does not hold the "
                    "voltage it regulates to",
                }
            )
    return out


def playback_csv(case: SystemCase) -> str:
    """The pack CSV of a load_playback case's series (the script reads it)."""
    rows = [PLAYBACK_HEADER] + [f"{t!r},{d!r}" for t, d in case.playback]
    return "\n".join(rows) + "\n"


def _channel_lines(case):
    out = []
    for ch in case.channels:
        q = QUANTITIES[ch.quantity]
        if q.code is None:
            out.append(f"psspy.bus_frequency_channel([-1, {ch.bus!r}], {ch.name!r})")
        else:
            out.append(
                f"psspy.machine_array_channel([-1, {q.code!r}, {ch.bus!r}], "
                f"{ch.mid!r}, {ch.name!r})"
            )
    return out


def _load_pl(bus, lid, value):
    return f"psspy.load_chng_5({bus!r}, {lid!r}, [_i] * 6, [{value}] + [_f] * 7)"


def _event_lines(case, bypasses=()):
    if bypasses:  # as the battery's fault scripts: the IEC 60909-0 short
        return [
            "# close each bypassed series capacitor's bypass for the fault",
            *_bypass_lines("dist_branch_close"),
            *_event_lines(case),
            "# and reopen it once the fault is cleared",
            *_bypass_lines("dist_branch_trip"),
        ]
    p, kind, tg = case.params, case.kind, case.target
    if kind in ("unit_trip", "bess_trip"):
        return [f"psspy.dist_machine_trip({tg[0]!r}, {tg[1]!r})"]
    if kind == "islanding":
        return [f"psspy.dist_branch_trip({tg[0]!r}, {tg[1]!r}, {tg[2]!r})"]
    if kind == "load_step":
        return [
            f"# constant-MVA PL (0 after conl) set to the step: {p['step_mw']!r} MW",
            _load_pl(tg[0], tg[1], repr(p["step_mw"])),
        ]
    if kind == "bus_fault":
        out = [
            f"psspy.dist_bus_fault({tg[0]!r}, 1, {p['base_kv']!r}, [0.0, -2.0e11])",
            _run_call(False, f"T_EVENT + {p['duration_s']!r}"),
            "psspy.dist_clear_fault(1)",
        ]
        if case.clear_branch is not None:
            b = case.clear_branch
            out.append(f"psspy.dist_branch_trip({b[0]!r}, {b[1]!r}, {b[2]!r})")
        return out
    # load_playback: zero-order hold over the series read from the pack CSV
    return [
        "for k, (t_rel, delta) in enumerate(SERIES):",
        "    " + _load_pl(tg[0], tg[1], "delta"),
        "    t_next = T_EVENT + SERIES[k + 1][0] if k + 1 < len(SERIES) else T_END",
        "    if t_next < T_END:",
        "        " + _run_call(False, "t_next"),
    ]


def _playback_helpers(case):
    return [
        f"N_SAMPLES = {len(case.playback)!r}",
        "",
        "",
        "def _series(lines):",
        "    # the pack CSV: header, then t_rel [s], delta_mw [MW] per row",
        f"    if not lines or lines[0] != {PLAYBACK_HEADER!r}:",
        "        raise SystemExit('playback CSV header differs from the pack')",
        "    rows = [tuple(float(x) for x in ln.split(',')) for ln in lines[1:]]",
        "    if len(rows) != N_SAMPLES or any(len(r) != 2 for r in rows):",
        "        raise SystemExit('playback CSV rows differ from the pack')",
        "    return rows",
        "",
        "",
        "def _check_spacing(times, delt):",
        "    # zero-order hold: each sample must be at least one time step apart",
        "    for a, b in zip(times, times[1:]):",
        f"        if b - a < delt - {_TIME_EPS!r}:",
        "            raise SystemExit('playback samples closer than the time step DELT')",
        "",
        "",
    ]


def _script(case, files, csv, grids, bypasses=()):
    cid = case.case_id
    params = ", ".join(f"{k}={v!r}" for k, v in case.params.items()) or "none"
    names = [c.name for c in case.channels]
    header = ["time [s]", *(f"{c.name} [{c.unit}]" for c in case.channels)]
    playback = case.kind == "load_playback"
    lines = [
        '"""',
        f"PSS/E run for system case {cid}.",
        "",
        f"Case {cid}; kind {case.kind}; dispatch point {case.dispatch_point}; "
        f"target {case.target!r}; parameters: {params}.",
        f"Loads converted with conl split [PI, PY, QI, QY] = {list(CONL_SPLIT)!r} %, "
        "so the constant-MVA part PL is 0 before the event.",
        *(
            [
                "Load playback: zero-order hold, PL set to each sample of the pack "
                "CSV, then run to the next."
            ]
            if playback
            else []
        ),
        "",
        PENDING + ".",
        '"""',
        "import os",
        "",
        "import dyntools",
        "import psspy",
        "",
        "HERE = os.path.dirname(os.path.abspath(__file__))",
    ]
    for var, name in files.items():
        lines.append(f"{var} = os.path.join(HERE, {name!r})")
    lines += [
        MAKEDIRS,
        f"T_EVENT, T_END = {case.t_event_s!r}, {case.t_end_s!r}",
        f"# bus, id, MBASE [MVA] and Z1 (R, X) on it at the {case.grid_corner} grid corner",
        f"GRIDS = {[(g.bus, g.mid, g.mbase_mva, g.z1_pu) for g in grids]!r}",
        f"CHANNELS = {names!r}",
        *([f"FAULT_BYPASSES = {list(bypasses)!r}"] if bypasses else []),
        f"HEADER = {header!r}",
        "",
        "",
        *(_playback_helpers(case) if playback else []),
        "def _csv_text(data, columns, header):",
        "    rows = [header, *zip(*[data[c] for c in columns])]",
        "    return ''.join(','.join(repr(float(x)) if not isinstance(x, str) else x "
        "for x in row) + '\\n' for row in rows)",
        "",
        "",
        "psspy.psseinit()",
        "psspy.read(0, RAW)",
        "_i, _f = psspy.getdefaultint(), psspy.getdefaultreal()",
        "for g_bus, g_id, g_mbase, z1_pu in GRIDS:",
        "    ierr, mbase = psspy.macdat(g_bus, g_id, 'MBASE')",
        "    if ierr or abs(mbase - g_mbase) > 1e-6:",
        "        raise SystemExit('grid machine MBASE differs from the generated base')",
        "    psspy.machine_chng_2(g_bus, g_id, [_i] * 6, "
        "[_f] * 7 + list(z1_pu) + [_f] * 8)",
        f"psspy.fnsl({list(FNSL_OPTIONS)!r})",
        "if psspy.solved() != 0:",
        "    raise SystemExit('power flow did not converge; dynamics not started')",
        "psspy.cong(0)",
        "for k in (1, 2, 3):",
        f"    psspy.conl(0, 1, k, [0, 0], {list(CONL_SPLIT)!r})",
        "psspy.ordr(0)",
        "psspy.fact()",
        "psspy.tysl(0)",
        "psspy.dyre_new([1, 1, 1, 1], DYR, '', '', '')",
        *_channel_lines(case),
        "psspy.strt(0, OUT)",
        *(
            [
                "ierr, DELT = psspy.dsrval('DELT')",
                "if ierr or not DELT > 0:",
                "    raise SystemExit('time step DELT not read: playback spacing unchecked')",
                f"with open(os.path.join(HERE, {case.playback_file!r}), 'r') as fh:",
                "    lines = fh.read().splitlines()",
                "SERIES = _series(lines)",
                "_check_spacing([t for t, _ in SERIES], DELT)",
            ]
            if playback
            else []
        ),
        *(
            [
                "ierr, DELT = psspy.dsrval('DELT')",
                "if ierr or not DELT > 0:",
                "    raise SystemExit('time step DELT not read: fault duration unchecked')",
                f"if {case.params['duration_s']!r} < DELT - {_TIME_EPS!r}:",
                "    raise SystemExit('fault duration shorter than the time step DELT')",
            ]
            if case.kind == "bus_fault"
            else []
        ),
        _run_call(False, "T_EVENT"),
        *_event_lines(case, bypasses),
        _run_call(False, "T_END"),
        "_title, idents, values = dyntools.CHNF(OUT).get_data()",
        "data = {'time': values['time']}",
        "for k in idents:",
        "    if k != 'time':",
        "        data[idents[k]] = values[k]",
        f"with open(os.path.join(HERE, {csv!r}), 'w') as fh:",
        "    fh.write(_csv_text(data, ['time', *CHANNELS], HEADER))",
        "",
    ]
    return "\n".join(lines)


def _file_names(case) -> list:
    return [
        f"run_{case.case_id}.py",
        *([case.playback_file] if case.playback_file else []),
    ]


def case_outputs(case) -> list:
    """The files the case's script writes, relative to the pack."""
    return [f"{RESULTS_DIR}/{case.case_id}.{ext}" for ext in ("out", "csv")]


def check_cases(cases, *, dyr, ids) -> tuple:
    """
    ``cases`` as a tuple, or a ContractError: none given, a repeated id, a case
    whose RAW has no :class:`RawIds` or fails :func:`check_targets` or
    :func:`case_grids`, and a RAW or ``dyr`` with the name of a file the cases write (names compare without
    case, as on Windows).
    """
    cases = tuple(cases)
    if not cases:
        raise ContractError("no system cases to write scripts for")
    _pack_local("dyr", dyr)
    if not isinstance(ids, Mapping):
        raise ContractError(f"ids must map each RAW to its RawIds, got {ids!r}")
    seen = set()
    for c in cases:
        if not isinstance(c, SystemCase):
            raise ContractError(f"{c!r} is not a SystemCase")
        if c.case_id in seen:
            raise ContractError(f"system case id {c.case_id!r} repeats")
        seen.add(c.case_id)
        if not isinstance(ids.get(c.raw), RawIds):
            raise ContractError(f"system case {c.case_id}: raw {c.raw!r} has no RawIds")
        check_targets(c, ids[c.raw])
        case_grids(c, ids[c.raw])
    written = {name.casefold(): c.case_id for c in cases for name in _file_names(c)}
    for c in cases:
        for label, name in (("raw", c.raw), ("dyr", dyr)):
            if name.casefold() in written:
                _fail(
                    c.case_id,
                    f"{label}: {name!r} is the name of a file system case "
                    f"{written[name.casefold()]} writes",
                )
    return cases


def write_system_scripts(cases, pack_dir, *, dyr, ids) -> dict:
    """
    Write ``run_<case_id>.py`` (and a load_playback case's series CSV) into
    ``pack_dir`` for each system case; return ``{case_id: [files written]}``.

    Each case runs on its own ``case.raw`` (its dispatch point) with the pack's
    ``dyr``. ``ids`` maps each RAW file name to its :class:`RawIds`: every
    case's targets and channel elements are checked against its RAW
    (:func:`check_cases`, so a speed channel on a load refuses), and every
    script is built and checked before any file is written.
    """
    cases, staged = check_cases(cases, dyr=dyr, ids=ids), {}
    for c in cases:
        out, csv = case_outputs(c)
        files = {"RAW": c.raw, "DYR": dyr, "OUT": out}
        bypasses = ids[c.raw].fault_bypasses if c.kind == "bus_fault" else ()
        text = _script(c, files, csv, case_grids(c, ids[c.raw]), bypasses)
        inputs = {c.playback_file} if c.playback_file else set()
        check_script(
            text, {*files.values(), csv}, [ch.name for ch in c.channels], inputs
        )
        staged[c.case_id] = {f"run_{c.case_id}.py": text}
        if c.playback_file:
            staged[c.case_id][c.playback_file] = playback_csv(c)
    os.makedirs(pack_dir, exist_ok=True)
    for texts in staged.values():
        for name, text in texts.items():
            with open(
                os.path.join(pack_dir, name), "w", encoding="utf-8", newline="\n"
            ) as fh:
                fh.write(text)
    return {cid: list(texts) for cid, texts in staged.items()}
