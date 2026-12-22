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
  ``duration_s``, optionally with a branch tripped at clearing.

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

**Playback** is a zero-order hold: at each sample time ``T_EVENT + t`` the
script sets PL to the sample's value, then runs to the next sample (the last
holds to ``T_END``). Samples are relative to the dispatch point's load. The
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
"""

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from gridspine.handoff.psspy_scripts import (
    FNSL_OPTIONS,
    MAKEDIRS,
    PENDING,
    RESULTS_DIR,
    _is_positive_int,
    _pack_local,
    _run_call,
    check_script,
)
from gridspine.schema.contracts import ContractError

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
        ("dist_bus_fault", "dist_clear_fault", "dist_branch_trip"),
        "bolted three-phase fault, units=1 with the default [0, -2e11] MVA as the "
        "battery's fault_3ph row; base kV argument and clearing branch trip "
        "unverified",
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
    params: Mapping = field(default_factory=dict)
    clear_branch: tuple | None = None
    playback: tuple = ()

    def __post_init__(self):
        cid = self.case_id
        if not isinstance(cid, str) or not _ID.fullmatch(cid):
            raise ContractError(f"system case id {cid!r}: not a lower-case id")
        if self.kind not in SYSTEM_KIND_PARAMS:
            _fail(cid, f"kind: unknown {self.kind!r}; known {list(SYSTEM_KIND_PARAMS)}")
        if not isinstance(self.dispatch_point, str) or not _ID.fullmatch(
            self.dispatch_point
        ):
            _fail(
                cid, f"dispatch_point: {self.dispatch_point!r} is not a lower-case id"
            )
        _pack_local(f"system case {cid}: raw", self.raw)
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
        extra = sorted(set(params) - set(need))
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
            if d <= 0:
                _fail(cid, f"params.duration_s: {d} must be > 0")
            if self.t_event_s + d >= self.t_end_s:
                _fail(
                    cid,
                    f"params.duration_s: the fault clears at {self.t_event_s + d} s, "
                    f"not before t_end_s={self.t_end_s}",
                )
        object.__setattr__(
            self, "params", MappingProxyType(dict(sorted(params.items())))
        )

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
            return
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
        object.__setattr__(self, "playback", tuple(out))

    def _check_channels(self):
        cid = self.case_id
        if not isinstance(self.channels, (tuple, list)) or not self.channels:
            _fail(cid, "channels: names no output channels")
        out = []
        for k, ch in enumerate(self.channels):
            if not isinstance(ch, SysChannel):
                _fail(cid, f"channels[{k}]: {ch!r} is not a SysChannel")
            q = QUANTITIES.get(ch.quantity)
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
class RawIds:
    """The id sets of one RAW, in its own numbering (raw_writer's)."""

    buses: frozenset
    machines: frozenset  # synchronous machines (bus, id)
    bess: frozenset  # battery converter machines (bus, id)
    loads: frozenset  # (bus, id)
    branches: frozenset  # (I, J, CKT), either orientation accepted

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
    """Refuse a case whose target or channel element is not of its type in ``ids``."""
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
            _fail(cid, f"{label}: {kind} {el!r} is not in RAW {case.raw}")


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


def _event_lines(case):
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


def _script(case, files, csv):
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
        f"CHANNELS = {names!r}",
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
        "_i, _f = psspy.getdefaultint(), psspy.getdefaultreal()",
        _run_call(False, "T_EVENT"),
        *_event_lines(case),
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


def write_system_scripts(cases, pack_dir, *, dyr, ids) -> dict:
    """
    Write ``run_<case_id>.py`` (and a load_playback case's series CSV) into
    ``pack_dir`` for each system case; return ``{case_id: [files written]}``.

    Each case runs on its own ``case.raw`` (its dispatch point) with the pack's
    ``dyr``. ``ids`` maps each RAW file name to its :class:`RawIds`: every
    case's targets and channel elements are checked against its RAW
    (:func:`check_targets`, so a speed channel on a load refuses), and every
    script is built and checked before any file is written.
    """
    cases = tuple(cases)
    if not cases:
        raise ContractError("no system cases to write scripts for")
    _pack_local("dyr", dyr)
    if not isinstance(ids, Mapping):
        raise ContractError(f"ids must map each RAW to its RawIds, got {ids!r}")
    seen, staged = set(), {}
    for c in cases:
        if not isinstance(c, SystemCase):
            raise ContractError(f"{c!r} is not a SystemCase")
        if c.case_id in seen:
            raise ContractError(f"system case id {c.case_id!r} repeats")
        seen.add(c.case_id)
        if not isinstance(ids.get(c.raw), RawIds):
            raise ContractError(f"system case {c.case_id}: raw {c.raw!r} has no RawIds")
        check_targets(c, ids[c.raw])
    for c in cases:
        files = {"RAW": c.raw, "DYR": dyr, "OUT": f"{RESULTS_DIR}/{c.case_id}.out"}
        csv = f"{RESULTS_DIR}/{c.case_id}.csv"
        text = _script(c, files, csv)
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
