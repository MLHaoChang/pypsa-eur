"""PSS/E RAW v33 writer — the handoff contract's network half.

Impedances on 100 MVA system base (CZ=1); bus numbers deterministic from bus
table order; canonical names in the NAME field (<=12 chars, enforced by
schema). Offline units written STAT=0, not omitted: the .dyr and the
dynamic study need the unit to exist.

Frequency: ``write_raw`` takes ``f_hz`` (default 50.0 — this pipeline's
target grids are 50 Hz European). It is used consistently for BOTH the
header's BASFRQ field and the line-charging susceptance B = 2*pi*f*C*Zbase.
Case39 is nominally a 60 Hz US system; callers exporting it as-built should
pass ``f_hz=60.0``. The default stays 50.0 because the handoff target is
the European study grid.

v33 layout decisions that differ from a naive single-line dump:
- 2-winding transformers are FOUR-line records (control words CW=CZ=CM=1:
  WINDV in p.u. of bus base voltage, R/X in p.u. on system SBASE, MAG in
  p.u. admittance on system base at the winding-1 bus base voltage; see
  ``trafo_magnetising``). Line 3 carries all 17 fields through
  CNXA1.
- Off-nominal turns ratios are NOT dropped: WINDV on the tapped side is
  (vn_winding / vn_bus) * (1 + (tap_pos - tap_neutral) * tap_step_percent
  / 100).
- (I, ID) must be unique per bus for machines/loads and (I, J, CKT) unique
  per branch pair — per-bus / per-pair counters assign IDs.

sgen (RES / IBR machine) decisions:
- Each ``net.sgen`` row is a GENERATOR record (same 20-field layout), written
  after gen/ext_grid so the shared per-bus ID counter keeps (I, ID) unique on
  buses carrying both. A bus whose only machine is an sgen classifies IDE=2.
- LEDGER ASSUMPTION: MBASE falls back to installed ``p_mw`` treated as MVA
  when ``sn_mva`` is absent — the RES ledger records capacity in MW only.
  ``sn_mva`` wins when finite (it IS the machine MVA base); a non-positive
  fallback degrades to system SBASE rather than an invalid 0 MBASE. The
  fallback means "installed" only on a net no snapshot has touched: applying
  an hour overwrites ``p_mw`` with that hour's output, so a net that will be
  snapshotted must carry ``sn_mva`` (``load_case39_res`` does).
- Q limits: an sgen is a PQ injection with no voltage-control duty. The v33
  convention for fixed-Q machines is QT == QB (== QG) — PSS/E and
  PowerFactory both hold such a machine at its Q value instead of letting it
  regulate VS. Wide-open +/-9999 limits (inc-1 gens) would wrongly hand the
  IBR voltage control on import. Explicit ``min_q_mvar``/``max_q_mvar``
  columns engage as real capability limits ONLY when BOTH are finite —
  a one-sided bound collapses to fixed-Q, since backfilling the missing
  side from QG can yield QT < QB, a malformed v33 record. Explicit limits
  are deliberately NOT multiplied by ``scaling``: they are physical
  capability, ``scaling`` is dispatch. VS is written 1.0 and is inert for a machine pinned at
  its Q limits.
- v33 wind-machine trailing optionals WMOD/WPF are OMITTED (importer
  defaults: WMOD=0 "not a wind machine", WPF=1.0). Q behaviour is already
  fully specified by QT/QB above, and WMOD=2/3 would make PowerFactory
  re-derive Q limits from WPF, fighting the explicit fields. Tech
  classification (wind/solar) travels in the unit registry, not the RAW.

Fixed shunts: each ``net.shunt`` row is a FIXED SHUNT record (:func:`raw_shunts`), on or off, in every version.

RAW v35 / v36 (``version=35`` or ``36``; v33 stays the default and its output
is unchanged). The layouts follow files PSS/E 35.3, 35.6, 36.0 and 36.1 wrote
themselves, whose ``@!`` header lines carry the manual's field names (the
PSS/E Program Operation Manual itself is licensed). What differs from v33:
- line 1 carries REV 35 / 36; a SYSTEM-WIDE section (GENERAL, GAUSS, NEWTON,
  ADJUST, TYSL, SOLVER and the 12 RATING names; v36 adds the 12 SWDRATNAM
  names) sits between the titles and the buses, with PSS/E 35.6's defaults;
- generator: NREG (0, the regulated node) right after IREG, BASLOD (0) right
  after PB;
- branch: 'NAME' (the line's canonical name) at field 7, then RATE1..RATE12
  (the v33 rating in 1-3, 0 in 4-12);
- transformer: line 1 NAME up to 40 characters (the same TR_<i>_<j> name);
  line 3 RATE1-1..RATE1-12 then COD1, CONT1, NOD1 (0), RMA1, ...;
- sections: SYSTEM SWITCHING DEVICE between branch and transformer and
  SUBSTATION last (v35); v36 adds VOLTAGE DROOP CONTROL, SWITCHING DEVICE
  RATING SET, LOAD TYPE, INTERFACE and INTERFACE ELEMENT. All are written
  empty.
Trailing optional fields new in v35/v36 (load DGENP/DGENQ/DGENF/LOAD TYPE,
the v36 NAME / DROOPNAME fields, transformer ZCOD, which PSS/E itself leaves
off two-winding records) are omitted, so the importer's defaults apply.
"""
import math
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from gridspine.schema.contracts import ContractError
from gridspine.static import series_caps as SC

SBASE_MVA = 100.0
VERSIONS = (33, 35, 36)

_EMPTY_TAIL = [
    "AREA", "TWO-TERMINAL DC", "VSC DC LINE", "IMPEDANCE CORRECTION",
    "MULTI-TERMINAL DC", "MULTI-SECTION LINE", "ZONE", "INTER-AREA TRANSFER",
    "OWNER", "FACTS DEVICE", "SWITCHED SHUNT", "GNE", "INDUCTION MACHINE",
]

#: Section order per RAW version; the file writes ``0 / END OF <a> DATA,
#: BEGIN <b> DATA`` between neighbours, ``0 / END OF <last> DATA`` and ``Q``.
SECTIONS = {
    33: ["BUS", "LOAD", "FIXED SHUNT", "GENERATOR", "BRANCH", "TRANSFORMER", *_EMPTY_TAIL],
    35: ["SYSTEM-WIDE", "BUS", "LOAD", "FIXED SHUNT", "GENERATOR", "BRANCH", "SYSTEM SWITCHING DEVICE",
         "TRANSFORMER", *_EMPTY_TAIL, "SUBSTATION"],
    36: ["SYSTEM-WIDE", "BUS", "LOAD", "FIXED SHUNT", "VOLTAGE DROOP CONTROL", "GENERATOR",
         "SWITCHING DEVICE RATING SET", "BRANCH", "SYSTEM SWITCHING DEVICE", "TRANSFORMER", *_EMPTY_TAIL,
         "LOAD TYPE", "INTERFACE", "INTERFACE ELEMENT", "SUBSTATION"],
}

#: The v35/v36 system-wide block, solution defaults as PSS/E 35.6 writes them.
_SYSTEM_WIDE = [
    "GENERAL, THRSHZ=0.0001, PQBRAK=0.7, BLOWUP=5.0, MaxIsolLvls=4, CAMaxReptSln=20, ChkDupCntLbl=0",
    "GAUSS, ITMX=100, ACCP=1.6, ACCQ=1.6, ACCM=1.0, TOL=0.0001",
    "NEWTON, ITMXN=20, ACCN=1.0, TOLN=0.1, VCTOLQ=0.1, VCTOLV=0.00001, DVLIM=0.99, NDVFCT=0.99",
    "ADJUST, ADJTHR=0.005, ACCTAP=1.0, TAPLIM=0.05, SWVBND=100.0, MXTPSS=99, MXSWIM=10",
    "TYSL, ITMXTY=20, ACCTY=1.0, TOLTY=0.00001",
    "SOLVER, FNSL, ACTAPS=0, AREAIN=0, PHSHFT=0, DCTAPS=0, SWSHNT=0, FLATST=0, VARLIM=99, NONDIV=0",
    *[f'RATING, {n:2d}, "{"RATE" + str(n):<6s}", "{"RATING SET " + str(n):<32s}"' for n in range(1, 13)],
]
_SWD_RATING_NAMES = [f'SWDRATNAM, {n:2d}, "{"RATE" + str(n):<6s}", 0, "MVA", "{"SWD RATING SET " + str(n):<32s}"'
                     for n in range(1, 13)]
_N_RATES = 12  # v35/v36 rating sets on branches and transformer windings


def _bus_numbers(net):
    return {net.bus.at[i, "name"]: k + 1 for k, i in enumerate(net.bus.index)}


def _tap_ratio(tr):
    """Off-nominal ratio from pandapower tap columns; 1.0 when no tap set.

    pandapower (probed via net._ppc) applies tap_pos only when
    tap_changer_type == "Ratio"; otherwise the tap is inert and the ratio
    is 1.0. The writer mirrors that. (Other changer types — e.g. "Ideal"
    phase shifters via tap_step_degree — are not modelled here.)
    """
    if "tap_changer_type" in tr.index:
        tct = tr["tap_changer_type"]
        if not (isinstance(tct, str) and tct == "Ratio"):
            return 1.0
    pos = tr.get("tap_pos", np.nan)
    neutral = tr.get("tap_neutral", np.nan)
    step = tr.get("tap_step_percent", np.nan)
    if not (np.isfinite(pos) and np.isfinite(neutral) and np.isfinite(step)):
        return 1.0
    return 1.0 + (float(pos) - float(neutral)) * float(step) / 100.0


def sgen_mbase(s) -> float:
    """An sgen row's MBASE: ``sn_mva`` when finite, else installed ``p_mw`` as
    MVA, else the system base (see the module docstring). The .dyr writer
    calls this too, so the base its records declare cannot drift from the
    one the RAW record states."""
    sn = s.get("sn_mva", np.nan)
    if sn is not None and np.isfinite(sn):
        return float(sn)
    p_inst = float(s["p_mw"])
    return p_inst if p_inst > 0 else SBASE_MVA


def sgen_q(s) -> tuple:
    """An sgen row's ``(QG, QT, QB)`` as the RAW writes them. Without both limits
    finite the machine is fixed-Q: QT = QB = QG."""
    qg = float(s.get("q_mvar", 0.0)) * float(s.get("scaling", 1.0))
    qt_raw = s.get("max_q_mvar", np.nan)
    qb_raw = s.get("min_q_mvar", np.nan)
    if np.isfinite(qt_raw) and np.isfinite(qb_raw):
        return qg, float(qt_raw), float(qb_raw)
    # A lone bound is not a capability box; backfilling the
    # missing side from QG can invert the pair (QT < QB —
    # malformed v33 record). Collapse to fixed-Q instead.
    return qg, qg, qg


#: ZX (pu on MBASE) of a machine ``write_raw`` gets no X''d for, with ZR = 0: assumed, not machine data
ZX_PU = 0.15


class _IdCounter:
    """Sequential 2-char IDs per key — (I, ID) / (I, J, CKT) uniqueness."""

    def __init__(self):
        self._seen = {}

    def next(self, key):
        n = self._seen.get(key, 0) + 1
        self._seen[key] = n
        return str(n)


class RawShunt(NamedTuple):
    """A shunt of the network as its FIXED SHUNT record: GL (MW) and BL (Mvar, positive for a capacitor)
    at 1.0 pu of the bus's nominal voltage, of the steps switched in. One with no step in is written off
    (``on`` False), with all its steps."""

    name: str
    bus: str
    id: str
    on: bool
    steps: int
    max_steps: int
    gl_mw: float
    bl_mvar: float

    @property
    def comment(self) -> str:
        """The name, on the record's one line."""
        return " ".join("".join(c if c.isprintable() else " " for c in self.name).split())


def raw_shunts(net) -> list[RawShunt]:
    """The network's own shunts (capacitor banks, reactors) as ``write_raw`` writes them. pandapower holds
    P and Q per step, in the load convention, at the shunt's own ``vn_kv``. The IDs are
    numbers; a harmonic filter's starts with F."""
    ids, out = _IdCounter(), []
    for i, sh in net.shunt.iterrows():
        bus, kv = net.bus.at[sh["bus"], "name"], float(net.bus.at[sh["bus"], "vn_kv"])
        steps, most = int(sh["step"]), int(sh["max_step"])
        on = bool(sh["in_service"]) and steps > 0
        k = (steps if on else most) * (kv / float(sh["vn_kv"])) ** 2
        name = sh["name"]
        out.append(RawShunt(f"shunt_{i}" if name is None or name != name else str(name), bus, ids.next(bus), on,
                            steps, most, float(sh["p_mw"]) * k, -float(sh["q_mvar"]) * k))
    return out


#: What the manifest and the README say of the network's own shunts.
SHUNTS_BASIS = ("one FIXED SHUNT record each, with GL (MW) and BL (Mvar, positive for a capacitor) at 1.0 pu voltage, "
                "for the steps that are in at this hour; one with no step in has status 0 and holds all its steps")
SHUNTS_DISPATCH = ("the .raw is the hour before any reactive correction: the steps are those of the campus's own load "
                   "flow of the hour, and the converters give 0 Mvar")
SHUNTS_DGS = "PowerFactory: the .dgs file does not hold the active power of a capacitor bank or reactor"


def shunts_manifest(net) -> dict:
    """The manifest's ``shunts``, or nothing for a network without one."""
    shunts = [s._asdict() for s in raw_shunts(net)]
    return {"shunts": {"records": shunts, "basis": SHUNTS_BASIS, "dispatch": SHUNTS_DISPATCH, "dgs": SHUNTS_DGS}
            } if shunts else {}


def shunts_readme(manifest) -> list[str]:
    """The README's section on them: every shunt by name."""
    if "shunts" not in manifest:
        return []
    m = manifest["shunts"]
    return ["## Capacitor banks and reactors", "",
            *(f"- {s['name']}: bus {s['bus']}, ID '{s['id']}', {'on' if s['on'] else 'off (status 0)'}, "
              f"{s['steps']} of {s['max_steps']} steps in, GL {s['gl_mw']:g} MW, BL {s['bl_mvar']:g} Mvar"
              for s in m["records"]), "",
            *(f"{m[k][0].upper()}{m[k][1:]}." for k in ("basis", "dispatch", "dgs")), ""]


def trafo_impedance(net, tr):
    """``(r_pu, x_pu, windv1, windv2)`` of a two-winding transformer row as the
    RAW writes it: R/X in pu on system SBASE at the winding's bus voltage base
    (CZ=1), the windings' off-nominal ratios in pu of the bus voltage (CW=1).

    pandapower vk/vkr are on (sn_mva, vn_lv) base. Probed against net._ppc:
    with tap_side=="lv" pandapower uses the TAP-ADJUSTED lv nominal voltage as
    the impedance base (r/x scale by tap**2); with tap_side=="hv" it does not.

    R/X are written at that winding voltage, not referred to the LV bus base.
    With CW=1 and CZ=1 the series impedance sits between the two ideal windings
    (generic two-winding transformer model; PowerModels.jl ``src/io/psse.jl``,
    ``_psse2pm_transformer!``, converts a RAW record this way), so the branch
    seen from bus J is Z * WINDV2**2 with ratio WINDV1/WINDV2 at bus I.
    Referring Z to the bus base here as well applied WINDV2**2 twice (GC-04 PR6).
    """
    sn = tr["sn_mva"]
    par = int(tr.get("parallel", 1))
    bus_vn_hv = net.bus.at[tr["hv_bus"], "vn_kv"]
    bus_vn_lv = net.bus.at[tr["lv_bus"], "vn_kv"]
    tap = _tap_ratio(tr)
    vn_hv_eff, vn_lv_eff = tr["vn_hv_kv"], tr["vn_lv_kv"]
    if str(tr.get("tap_side", "hv")) == "lv":
        vn_lv_eff *= tap
    else:
        vn_hv_eff *= tap
    conv = (SBASE_MVA / sn) / par
    r_pu = (tr["vkr_percent"] / 100.0) * conv
    z_pu = (tr["vk_percent"] / 100.0) * conv
    x_pu = np.sqrt(max(z_pu ** 2 - r_pu ** 2, 1e-12))
    return r_pu, x_pu, vn_hv_eff / bus_vn_hv, vn_lv_eff / bus_vn_lv


def trafo_magnetising(net, tr):
    """``(mag1, mag2)`` of a two-winding transformer row as the RAW writes it
    (CM=1): the magnetising conductance and susceptance in pu on system SBASE
    at the winding-1 (HV) bus base voltage. PSS/E connects this admittance to
    ground at bus I, outside the WINDV1 ratio (PSS/E POM transformer data;
    PowSyBl's PSS/E import reads it the same way). PowerModels.jl's psse.jl
    instead puts MAG inside the tap (``g_fr``); this writer follows PSS/E.

    The admittance on the rating is pandapower's
    (``build_branch._calc_y_from_dataframe``): G = pfe, |Y| = i0 * sn,
    B = -sqrt(|Y|**2 - G**2) clipped at 0, times ``parallel``. Like the series
    impedance it is at the rated winding voltage, tap-adjusted on the tapped
    side (see ``trafo_impedance``). pandapower holds it on the branch (bus-J)
    base as Y / WINDV2**2; a bus-I shunt reads MAG * (WINDV1 / WINDV2)**2 there,
    so MAG = Y / WINDV1**2. Zero pfe_kw and i0_percent (case39) give 0, 0.
    """
    sn = tr["sn_mva"]
    par = int(tr.get("parallel", 1))
    pfe_kw, i0 = float(tr.get("pfe_kw", 0.0)), float(tr.get("i0_percent", 0.0))
    if not (np.isfinite(pfe_kw) and np.isfinite(i0)):
        raise ContractError(
            f"transformer {tr.get('name')!r}: pfe_kw={pfe_kw!r}, i0_percent={i0!r} "
            "must be finite to write its magnetising branch"
        )
    pfe_mw = pfe_kw / 1000.0
    ym_mva = i0 / 100.0 * sn
    b_mva = -np.sqrt(max(ym_mva ** 2 - pfe_mw ** 2, 0.0))
    _r, _x, windv1, _windv2 = trafo_impedance(net, tr)
    conv = par / SBASE_MVA / windv1 ** 2
    return pfe_mw * conv, b_mva * conv


def _mag_field(v):
    """A MAG field: case39's zero as it always was, else ten decimals (a 1 MVA
    unit's G is about 2e-5 pu on SBASE)."""
    return " 0.00000" if v == 0 else f"{v:13.10f}"


def branch_ids(net):
    """``(lines, trafos)``: per row, in table order, the RAW's ``(I, J, CKT)``
    for each line (from, to) and ``(I, J, CKT)`` for each transformer (hv, lv).
    CKT comes from a per-pair counter over each table, as ``write_raw`` stamps it.
    """
    nums = _bus_numbers(net)
    name_of = net.bus["name"]
    out = []
    for table, a, b in ((net.line, "from_bus", "to_bus"), (net.trafo, "hv_bus", "lv_bus")):
        ckts = _IdCounter()
        ids = []
        for _, row in table.iterrows():
            i, j = nums[name_of.at[row[a]]], nums[name_of.at[row[b]]]
            ids.append((i, j, ckts.next((min(i, j), max(i, j)))))
        out.append(ids)
    return tuple(out)


class RawMachine(NamedTuple):
    """One GENERATOR record. ``kind``: the ``swing``'s P and Q and a ``controlled``
    machine's Q (QT > QB) are solved; a ``fixed`` machine's Q (QT = QB) is an input."""

    name: str
    on: bool  # STAT
    kind: str
    qg: float  # Mvar


@dataclass(frozen=True)
class RawElements:
    """What ``write_raw`` writes for a network, by the RAW's own ids
    (``raw_elements``). ``True`` is the record's own status (IDE 4 is ``False``)."""

    buses: dict  # number -> (in service, BASKV)
    loads: dict  # (I, ID) -> (STAT, PL MW)
    machines: dict  # (I, ID) -> RawMachine
    branches: dict  # (I, J, CKT) -> STAT; lines, series capacitors, bypasses, transformers


def raw_elements(net) -> RawElements:
    """The ids, statuses and stated values of every record ``write_raw`` writes
    for ``net``, from its own numbering. Two branches with the same buses and
    circuit id (a line beside a transformer) are refused: one id must name one
    record."""
    nums = _bus_numbers(net)
    num_at = {i: nums[net.bus.at[i, "name"]] for i in net.bus.index}
    buses = {num_at[i]: (bool(net.bus.at[i, "in_service"]), round(float(net.bus.at[i, "vn_kv"]), 4))
             for i in net.bus.index}
    ids, loads = _IdCounter(), {}
    for _, ld in net.load.iterrows():
        num = num_at[ld["bus"]]
        pl = round(float(ld["p_mw"]) * float(ld.get("scaling", 1.0)), 3)
        loads[(num, ids.next(num))] = (bool(ld["in_service"]), pl)
    ids, machines = _IdCounter(), {}

    def add(row, kind, qg):
        num = num_at[row["bus"]]
        machines[(num, ids.next(num))] = RawMachine(row["name"], bool(row["in_service"]), kind, qg)

    for _, g in net.gen.iterrows():
        add(g, "controlled", 0.0)
    for _, e in net.ext_grid.iterrows():
        add(e, "swing", 0.0)
    for _, s in net.sgen.iterrows():
        qg, qt, qb = sgen_q(s)
        add(s, "controlled" if qt > qb else "fixed", qg)
    lines, trafos = branch_ids(net)
    rows = list(zip(lines, net.line["in_service"]))
    caps, joined = cap_ids(net), SC._switched(net)
    for k, (i, j, ckt, bypass) in caps.items():
        sc = net.impedance.loc[k]
        rows.append(((i, j, ckt), sc["in_service"]))
        rows.append(((i, j, bypass), frozenset((int(sc["from_bus"]), int(sc["to_bus"]))) in joined))
    rows += zip(trafos, net.trafo["in_service"])
    branches, seen = {}, set()
    for (i, j, ckt), stat in rows:
        key = (min(i, j), max(i, j), ckt)
        if key in seen:
            raise ContractError(f"PSS/E RAW: two branches are {i}-{j} circuit {ckt!r}; the id names no one record")
        seen.add(key)
        branches[(i, j, ckt)] = bool(stat)
    return RawElements(buses, loads, machines, branches)


#: X (pu on SBASE) of a series capacitor's bypass breaker, written as a
#: BRANCH with R = 0 beside the capacitor. Below THRSHZ (0.0001 pu: the
#: v35/v36 GENERAL record sets it, v33 takes PSS/E's default of the same
#: value), so PSS/E solves it as a zero-impedance line, a
#: bus tie (PSS/E Program Operation Manual, "Zero Impedance Lines"); PSS/E
#: wants X nonzero on a non-transformer branch, so it is never 0. A reader
#: that solves it as a reactance errs by about P x 1e-8 rad. It sits in
#: parallel with its capacitor: normally open (ST = 0), so the base case has
#: no tie; closed, PSS/E fuses I and J and the capacitor between them carries
#: nothing, which is what a bypass is.
BYPASS_X_PU = 1e-8
#: The widest CKT a RAW record holds.
_CKT_WIDTH = 2
#: Shunt fields a pandapower impedance may carry and a BRANCH record cannot.
_CAP_SHUNTS = ("gf_pu", "bf_pu", "gt_pu", "bt_pu")


def cap_ids(net, what: str = "PSS/E RAW writer") -> dict:
    """
    ``{impedance index: (I, J, cap CKT, bypass CKT)}`` for every series
    capacitor (GC-01f), dead and bypassed ones included, as ``write_raw``
    writes it: the capacitor is a BRANCH drawing its CKT from the line counter
    after every line, in impedance order (``loadflow.branch_keys``), and its
    bypass breaker is a BRANCH on the same pair drawing the next CKT after
    every capacitor. Refused by name: a capacitor on a pair a transformer
    also joins (PSS/E keeps one circuit-id space per pair), a CKT wider than
    two characters, and a CKT that differs from ``branch_keys``'; ``what``
    names the writer refusing it.
    """
    from gridspine.static.loadflow import branch_keys

    caps = SC.series_caps(net, live_only=False)
    if caps.empty:
        return {}
    nums = _bus_numbers(net)
    name_of = net.bus["name"]

    def pair(a, b):
        i, j = nums[name_of.at[a]], nums[name_of.at[b]]
        return i, j, (min(i, j), max(i, j))

    ckts = _IdCounter()
    for a, b in zip(net.line["from_bus"], net.line["to_bus"]):
        ckts.next(pair(a, b)[2])
    trafo_pairs = {pair(a, b)[2] for a, b in zip(net.trafo["hv_bus"], net.trafo["lv_bus"])}
    out = {}
    for k, sc in caps.iterrows():
        i, j, key = pair(sc["from_bus"], sc["to_bus"])
        if key in trafo_pairs:
            raise ContractError(
                f"{what}: series capacitor {sc['name']} shares buses {i}-{j} with a "
                f"transformer, whose circuit ids it would collide with"
            )
        out[k] = [i, j, ckts.next(key), None]
    for k, sc in caps.iterrows():
        out[k][3] = ckts.next(pair(sc["from_bus"], sc["to_bus"])[2])
    keys = branch_keys(net)
    keyed = keys[keys["element_type"] == "series_cap"].set_index("element_index")["ckt"]
    for k, (i, j, ckt, byp) in out.items():
        name = caps.at[k, "name"]
        if max(len(ckt), len(byp)) > _CKT_WIDTH:
            raise ContractError(
                f"{what}: series capacitor {name} needs circuit id {ckt!r} / bypass "
                f"{byp!r}, wider than {_CKT_WIDTH} characters"
            )
        if ckt != keyed.get(k):
            raise ContractError(
                f"{what}: series capacitor {name} is circuit {ckt!r} here but "
                f"{keyed.get(k)!r} in branch_keys"
            )
    return {k: tuple(v) for k, v in out.items()}


#: A bypass breaker's "R,X" fields (the RAW BRANCH and the .seq zero-sequence record).
BYPASS_RX = f"0.0,{BYPASS_X_PU:.4E}"


def cap_pu(net, k, what: str = "PSS/E RAW writer") -> tuple:
    """
    ``(R, X)`` of series capacitor ``net.impedance`` row ``k``: R + jX on its
    own ``sn_mva`` rebased to SBASE (X < 0). Refused by name: a row
    ``SC.checked_pu`` refuses and one with shunt fields a BRANCH record cannot
    carry, ``what`` naming the writer refusing it.
    """
    sc = net.impedance.loc[k]
    where = f"{what}: series capacitor {sc['name']}"
    r, x = SC.checked_pu(sc, net.bus["vn_kv"], where)
    shunts = {c: float(sc[c]) for c in _CAP_SHUNTS if c in sc.index and float(sc[c]) != 0}
    if shunts:
        raise ContractError(f"{where} has shunt field(s) a BRANCH record cannot carry: {shunts}")
    scale = SBASE_MVA / float(sc["sn_mva"])
    return r * scale, x * scale


def cap_rx(net, k, what: str = "PSS/E RAW writer") -> str:
    """
    The ``"R,X"`` fields of series capacitor ``net.impedance`` row ``k``
    as its BRANCH record writes them: ``cap_pu``, ten decimals.
    """
    r, x = cap_pu(net, k, what)
    return f"{r:.10f},{x:.10f}"


def fault_shorted(net) -> list:
    """
    The ``net.impedance`` indices, in impedance order, of every series
    capacitor our fault levels short but the writers write in, its bypass
    open (the steady-state case): in service, ``protection`` not ``none``
    (``SC.bypass_for_faults``'s rule), and no closed bus-bus switch already
    joining its buses (``SC.fault_branches``).
    """
    joined = SC._switched(net)
    return [
        k
        for k, sc in SC.series_caps(net, live_only=False).iterrows()
        if bool(sc["in_service"])
        and sc[SC.PROTECTION] != "none"
        and frozenset((int(sc["from_bus"]), int(sc["to_bus"]))) not in joined
    ]


def fault_bypasses(net) -> list:
    """
    ``[(name, I, J, bypass CKT)]``, in ``cap_ids`` order, of every
    ``fault_shorted`` series capacitor. A PSS/E fault run closes these bypass
    branches to match.
    """
    ids = cap_ids(net)
    return [
        (str(net.impedance.at[k, "name"]), ids[k][0], ids[k][1], ids[k][3])
        for k in fault_shorted(net)
    ]


def _cap_records(net, version) -> list:
    """The BRANCH records of every series capacitor, then of every bypass
    breaker (``cap_ids``): the capacitor R + jX on its own ``sn_mva`` rebased
    to SBASE, unrated, ST from ``in_service``; the bypass R = 0, X =
    ``BYPASS_X_PU``, closed (ST = 1) only when a closed bus-bus switch already
    joins the capacitor's buses. Any closed bus-bus switch on that pair counts
    as the bypass, whether ``SC.bypass`` made it or the source net had it."""
    ids = cap_ids(net)
    if not ids:
        return []
    joined = SC._switched(net)
    caps, bypasses = [], []
    for k, (i, j, ckt, byp) in ids.items():
        sc = net.impedance.loc[k]
        name = str(sc["name"]).replace("'", "")[:40 - len("~bypass")]  # the bypass keeps its suffix
        closed = frozenset((int(sc["from_bus"]), int(sc["to_bus"]))) in joined
        for out, c, rx, st, nm, rate in (
            (caps, ckt, cap_rx(net, k), 1 if sc["in_service"] else 0, name, 0.0),
            (bypasses, byp, BYPASS_RX, 1 if closed else 0, f"{name}~bypass", 0.0),
        ):
            if version >= 35:
                ratings = f"'{nm[:40]:<40s}'," + _rates(rate)
            else:
                ratings = f"{rate:8.2f},{rate:8.2f},{rate:8.2f},"
            out.append(
                f"{i},{j},'{c:<2s}',{rx},   0.00000,{ratings}"
                f" 0.000, 0.000, 0.000, 0.000,{st},1, 0.00, 1,1.0000"
            )
    return caps + bypasses


def _rates(rate):
    """RATE1..RATE12 for v35/v36: the one known rating in sets 1-3 (v33's A, B, C), 0 elsewhere."""
    return "".join(f"{rate if k < 3 else 0.0:8.2f}," for k in range(_N_RATES))


def write_raw(net, path, title="gridspine export", f_hz=50.0, version=33, fixed_shunts=(), xdpp=None):
    """``fixed_shunts``: ``(bus name, ID, STATUS, GL MW, BL Mvar, comment)`` records written to FIXED SHUNT
    (``handoff.harmonic_filter_export.raw_fixed_shunts`` gives the field basis), after the network's own
    shunts (:func:`raw_shunts`). A bus not in ``net``, a value that is not finite or an ID that is not one
    or two characters is refused.

    ``xdpp`` maps ``(bus number, machine ID)`` to the X''d (pu on MBASE) of the machine's record in the .dyr
    written beside this RAW (``dyr_writer.source_reactances``): its ZX. PSS/E requires the two to match (SPP Model
    Development Procedure Manual v9.0, XSOURCE Table). A key that is no machine here, or a value that does not
    print as a number > 0, is refused; every other machine gets ``ZX_PU``."""
    xdpp = dict(xdpp or {})
    for (num, mid), x in xdpp.items():
        number = isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
        if not (number and float(f"{x:7.5f}") > 0):
            raise ContractError(f"RAW: machine at bus {num}, id {mid!r}: X''d {x!r} prints as no number > 0")
    if version not in VERSIONS:
        raise ContractError(f"RAW version {version!r} not in {VERSIONS}")
    nums = _bus_numbers(net)
    name_of = net.bus["name"]
    slack_buses = set(net.ext_grid["bus"])
    sgen = getattr(net, "sgen", None)
    sgen_buses = set(sgen["bus"]) if sgen is not None else set()
    gen_buses = set(net.gen["bus"]) | slack_buses | sgen_buses
    lines = [
        f" 0, {SBASE_MVA:.2f}, {version}, 0, 0, {f_hz:.2f}",
        str(title)[:60],
        f"gridspine v{version} export",
    ]
    order = SECTIONS[version]
    n_done = 0

    def begin(name):
        """Close every open section before ``name`` (empty ones included); ``None`` closes all."""
        nonlocal n_done
        stop = len(order) if name is None else order.index(name)
        for k in range(n_done, stop):
            nxt = f", BEGIN {order[k + 1]} DATA" if k + 1 < len(order) else ""
            lines.append(f"0 / END OF {order[k]} DATA{nxt}")
        n_done = stop

    if version >= 35:
        lines.extend(_SYSTEM_WIDE)
        if version >= 36:
            lines.extend(_SWD_RATING_NAMES)
    begin("BUS")

    for i in net.bus.index:
        if not net.bus.at[i, "in_service"]:
            ide = 4
        else:
            ide = 3 if i in slack_buses else (2 if i in gen_buses else 1)
        lines.append(
            f"{nums[name_of.at[i]]},'{name_of.at[i][:12]:<12s}',{net.bus.at[i, 'vn_kv']:9.4f},"
            f"{ide}, 1, 1, 1,1.00000, 0.00000,1.10000,0.90000,1.10000,0.90000"
        )
    begin("LOAD")

    load_ids = _IdCounter()
    for _, ld in net.load.iterrows():
        num = nums[name_of.at[ld["bus"]]]
        stat = 1 if ld["in_service"] else 0
        scal = float(ld.get("scaling", 1.0))
        lines.append(
            f"{num},'{load_ids.next(num):<2s}',{stat}, 1, 1,"
            f"{ld['p_mw'] * scal:10.3f},{ld['q_mvar'] * scal:10.3f},"
            f" 0.000, 0.000, 0.000, 0.000, 1,1,0"
        )
    begin("FIXED SHUNT")

    own = raw_shunts(net)
    for bus, sid, status, gl, bl, comment in [
        *((s.bus, s.id, s.on, s.gl_mw, s.bl_mvar, s.comment) for s in own), *fixed_shunts]:
        if bus not in nums:
            raise ContractError(f"RAW: fixed shunt {sid!r} at bus {bus!r}, which the network does not have")
        if not (math.isfinite(gl) and math.isfinite(bl)):
            raise ContractError(f"RAW: fixed shunt {sid!r} GL/BL not finite ({gl}, {bl})")
        if not 1 <= len(str(sid)) <= 2 or "'" in str(sid):
            # PSS/E's shunt ID is one or two characters; a cut ID would name another shunt (GK A (61) P4)
            raise ContractError(f"RAW: fixed shunt ID {sid!r} at bus {bus!r} is not one or two characters")
        lines.append(f"{nums[bus]},'{str(sid):<2s}',{int(status)},{gl:10.4f},{bl:10.4f} / {comment}")
    begin("GENERATOR")

    mach_ids = _IdCounter()
    # v35: NREG right after IREG, BASLOD right after PB (both 0)
    nreg, baslod = (" 0,", " 0,") if version >= 35 else ("", "")

    def gen_record(bus_idx, p_mw, vm_pu, mbase, stat,
                   qg=0.0, qt=9999.0, qb=-9999.0):
        num = nums[name_of.at[bus_idx]]
        mid = mach_ids.next(num)
        zx = xdpp.pop((num, mid), ZX_PU)
        return (
            f"{num},'{mid:<2s}',{p_mw:10.3f},{qg:8.3f},"
            f"{qt:8.3f},{qb:9.3f},"
            f"{vm_pu:7.5f}, 0,{nreg}{mbase:9.3f}, 0.00000,{zx:7.5f}, 0.00000, 0.00000,1.00000,"
            f"{stat},100.0,{mbase:9.3f},   0.000,{baslod} 1,1.0000"
        )

    for _, g in net.gen.iterrows():
        sn = g.get("sn_mva", np.nan)
        mbase = float(sn) if np.isfinite(sn) else SBASE_MVA
        scal = float(g.get("scaling", 1.0))
        lines.append(gen_record(g["bus"], g["p_mw"] * scal, g.get("vm_pu", 1.0),
                                mbase, 1 if g["in_service"] else 0))
    for _, e in net.ext_grid.iterrows():
        lines.append(gen_record(e["bus"], 0.0, e.get("vm_pu", 1.0), SBASE_MVA,
                                1 if e["in_service"] else 0))
    if sgen is not None:
        for _, s in sgen.iterrows():
            scal = float(s.get("scaling", 1.0))
            p_inst = float(s["p_mw"])
            mbase = sgen_mbase(s)
            qg, qt, qb = sgen_q(s)
            lines.append(gen_record(s["bus"], p_inst * scal, 1.0, mbase,
                                    1 if s["in_service"] else 0,
                                    qg=qg, qt=qt, qb=qb))
    if xdpp:
        raise ContractError(f"RAW: X''d given for {sorted(xdpp)}, which are not machines of this RAW")
    begin("BRANCH")

    branch_ckts = _IdCounter()
    for _, ln in net.line.iterrows():
        vn = net.bus.at[ln["from_bus"], "vn_kv"]
        z_base = vn ** 2 / SBASE_MVA
        r_pu = ln["r_ohm_per_km"] * ln["length_km"] / ln["parallel"] / z_base
        x_pu = ln["x_ohm_per_km"] * ln["length_km"] / ln["parallel"] / z_base
        b_pu = (2 * np.pi * f_hz * ln["c_nf_per_km"] * 1e-9 * ln["length_km"]
                * ln["parallel"]) * z_base
        rate = np.sqrt(3) * vn * ln["max_i_ka"] * ln["parallel"]
        i, j = nums[name_of.at[ln["from_bus"]]], nums[name_of.at[ln["to_bus"]]]
        ckt = branch_ckts.next((min(i, j), max(i, j)))
        if version >= 35:
            # 'NAME' at field 7, then RATE1..RATE12
            name = ln.get("name")
            name = "" if name is None or name != name else str(name).replace("'", "")[:40]
            ratings = f"'{name:<40s}'," + _rates(rate)
        else:
            ratings = f"{rate:8.2f},{rate:8.2f},{rate:8.2f},"
        lines.append(
            f"{i},{j},'{ckt:<2s}',"
            f"{r_pu:10.5f},{x_pu:10.5f},{b_pu:10.5f},{ratings}"
            f" 0.000, 0.000, 0.000, 0.000,{1 if ln['in_service'] else 0},1, 0.00, 1,1.0000"
        )
    lines += _cap_records(net, version)  # GC-01f: after every line, on the line counter
    begin("TRANSFORMER")

    trafo_ckts = _IdCounter()
    for _, tr in net.trafo.iterrows():
        sn = tr["sn_mva"]
        par = int(tr.get("parallel", 1))
        hv_bus, lv_bus = tr["hv_bus"], tr["lv_bus"]
        r_pu, x_pu, windv1, windv2 = trafo_impedance(net, tr)
        shift = float(tr.get("shift_degree", 0.0) or 0.0)
        hv, lv = nums[name_of.at[hv_bus]], nums[name_of.at[lv_bus]]
        ckt = trafo_ckts.next((min(hv, lv), max(hv, lv)))
        stat = 1 if tr["in_service"] else 0
        rate = sn * par
        xname = f"TR_{hv}_{lv}"[:12]
        mag1, mag2 = trafo_magnetising(net, tr)
        lines.append(
            f"{hv},{lv},0,'{ckt:<2s}',1,1,1,{_mag_field(mag1)},{_mag_field(mag2)},"
            f"2,'{xname:<12s}',{stat},1,1.0000"
        )
        lines.append(f"{r_pu:10.5f},{x_pu:10.5f},{sn:8.2f}")
        if version >= 35:
            # RATE1-1..RATE1-12, COD1, CONT1, NOD1 (0)
            ratings = _rates(rate) + "0, 0, 0,"
        else:
            ratings = f"{rate:8.2f},{rate:8.2f},{rate:8.2f},0, 0,"
        lines.append(
            f"{windv1:7.5f},{tr['vn_hv_kv']:9.4f},{shift:7.3f},"
            f"{ratings}"
            f"1.10000,0.90000,1.10000,0.90000,33,0, 0.00000, 0.00000, 0.000"
        )
        lines.append(f"{windv2:7.5f},{tr['vn_lv_kv']:9.4f}")
    begin(None)
    lines.append("Q")

    with open(path, "w", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return nums
