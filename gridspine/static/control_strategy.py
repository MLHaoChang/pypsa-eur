"""
The grid-connected control strategy screen (DC 12, slice 12a; owner decision DC12-CONTROL-1).

For each converter of a campus this proposes grid-forming (GFM) or
grid-following (GFL) control, the reactive-power (Q) mode and droop, a GFM
P-f droop and inertia range, and the GFM current headroom. The proposal is
read off the converter bus's worst-case grid strength (the DC 11 study), the
services the profile requires and the island plan:

    band       = SCR_BANDS on the worst-case ESCR, with the weaker band within 10 % of an edge (R1)
    GFM        = island-forming units (R7), then one unit for a required service (R6), then
                 BESS largest first until every GFL bus has ESCR_eff >= 3.3 (3 clear of
                 the near-edge band), also with any single GFM unit out (R5)
    ESCR_eff   = (S_k''_rerun - Q_c) / P_GFL

``S_k''_rerun`` comes from the caller's ``rerun``: a worst-case short-circuit
rerun with each proposed GFM unit at its own bus as a current source at its
guaranteed minimum fault current ``k_gfm_min`` (GK A ruling on R5: the
worst case credits the guaranteed minimum; ``i_max`` stays the proposed
setting) (``strength_rerun`` builds one from ``strength_outages``). A GFM
unit far from a GFL bus credits less than one on the same bus. With no
rerun, only same-bus GFM units are credited, and each such row says so.

``propose`` is pure: it reads no network. Every row carries ``LABEL``.
"""

from __future__ import annotations

import dataclasses
import math
import numbers
from collections.abc import Callable, Collection, Mapping, Sequence

import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.static.gfm_tuning import GFM_BOUNDS, GFM_MODELS
from gridspine.static.strength import BAND_NAMES, SCR_BANDS, _worst, escr
from gridspine.static.voltage_control import MODES as Q_MODES

LABEL = "screening; confirm in EMT/RMS"

#: Converter kinds (as ``ssti_uif.CONVERTER_KINDS``). Generating and storage kinds carry P_GFL.
SOURCE_KINDS = ("bess", "pv", "wind", "fuel_cell")
LOAD_KINDS = ("ups", "load")
#: The kinds proposed as GFM automatically (R2): storage behind the converter.
AUTO_GFM_KINDS = ("bess",)
#: The profile's frequency services (as the app's grid_readiness._FREQUENCY_SERVICES).
SERVICES = (
    "grid_forming",
    "synthetic_inertia",
    "frequency_containment",
    "fast_frequency_response",
)
GFM_SERVICES = ("grid_forming", "synthetic_inertia")
FREQUENCY_SERVICES = ("frequency_containment", "fast_frequency_response")

NEAR_EDGE = 0.10
WEAK_BANDS = BAND_NAMES[:2]
#: R5's target: the 3 edge, cleared by the near-edge margin (GK A A12-4).
ESCR_TARGET = SCR_BANDS[1] * (1 + NEAR_EDGE)
#: The credited fault current of a GFM unit with no k_gfm_min (as producers/campus.py's default).
K_GFM_MIN_DEFAULT = 1.0
I_MAX_DEFAULT = 1.2
I_MAX_RANGE = (1.1, min(1.5, GFM_BOUNDS.i_max_pu_max))
Q_DROOP_DEFAULT_PCT = 4.0
Q_DROOP_BAND_PCT = (2.0, 7.0)
F_DROOP_BAND_PCT = (2.0, 12.0)

COLUMNS = (
    "unit",
    "bus",
    "escr_worst",
    "band",
    "near_edge",
    "mode",
    "q_mode",
    "q_droop_pct",
    "gfm_droop_pct_range",
    "h_s_range",
    "i_max_pu",
    "rules",
    "sources",
    "note",
)

SRC_BANDS = (
    "IEEE Std 1204-1997 (2/3 edges); CIGRE TB 671; NERC 2017 low-strength guideline"
)
SRC_BAND_5 = "repo convention strength.SCR_BANDS (5 edge)"
SRC_GFM_KIND = "NERC 2023 GFM BESS white paper (stored energy behind the converter)"
SRC_PLL = "NERC 2017 low-strength guideline (PLL and controller interactions)"
SRC_TOPUP = "CIGRE TB 671; NERC 2023 GFM BESS white paper; ENTSO-E 2020 GFM report"
SRC_Q = "EU 2016/631 RfG Art. 21(3)(d) 2-7 % slope (generic reference band)"
SRC_F = "EU 2016/631 RfG Art. 13(2)/15(2)(d) 2-12 % LFSM droop; gfm_tuning.GFM_BOUNDS"
SRC_IMAX = "NERC 2023 GFM BESS white paper; UNIFI 2024 GFM specification"

NOTE_PLL = "PLL and current-loop tuning must be stable at this ESCR; vendor to confirm"
NOTE_LOADS = "converter loads not screened; their PLL/current-loop stability at this ESCR is for the vendor and EMT study"
NOTE_EMT = "EMT study required before any GFL connection"
NOTE_UNREACHABLE = (
    "not reachable with storage alone: synchronous condenser, GFM PV/wind with headroom, "
    "or a stronger connection; EMT study decides"
)
NOTE_GFM_POSSIBLE = "GFM possible with headroom/vendor option"
NOTE_LOAD = "load converter, not a grid-forming source; not screened"
NOTE_SCR = "ESCR not run; SCR used, filters' Q_c not deducted"
NOTE_NO_RERUN = "remote GFM not credited (no rerun); same-bus GFM credited at k_gfm_min"
NOTE_NO_BESS = (
    "required service needs a GFM unit and there is no BESS: an EMT study decides"
)

LEDGER = (
    f"bands on the worst-case ESCR (minimum IEC 60909 case, worst N-1), edges {SCR_BANDS}: "
    f"{SRC_BANDS}; the 5 edge is the repo's reporting convention",
    f"a value within {NEAR_EDGE:.0%} of an edge (below edge x {1 + NEAR_EDGE:g}, strictly) is shown near "
    "edge and takes the weaker band (assumed)",
    "GFM is proposed automatically for BESS only; PV, wind and fuel cells are listed as possible",
    f"GFM top-up until ESCR_eff >= {ESCR_TARGET:g} (the 3 edge cleared by the near-edge margin) at every "
    "GFL bus, holding with any single GFM unit out (the worst loss, not the largest: the credit is "
    "location-aware; GK A ruling on A2); "
    "ESCR_eff = (S_k''_rerun - Q_c) / P_GFL, P_GFL the installed MVA of the bus's GFL generating and "
    "storage units",
    "the rerun credits each GFM unit as a current source at its own bus at its guaranteed minimum "
    f"k_gfm_min (assumed {K_GFM_MIN_DEFAULT:g} pu when the unit has none); IEC 60909's minimum case "
    "neglects converter infeed, so this credit is added deliberately (spec R5, GK A ruling)",
    "the credit is IEC 60909's Type-A current-source term, solved on a max-case probe given the "
    "minimum case's grid impedance (S_sc scaled by c_max / c_min); its branches keep the max "
    "case's impedances (lines at 20 degC), so a remote GFM unit's transfer is slightly optimistic "
    "(assumed)",
    f"Q droop {Q_DROOP_DEFAULT_PCT:g} % when the profile is silent, inside {SRC_Q}",
    f"GFM P-f droop range: the profile's range, else {F_DROOP_BAND_PCT[0]:g}-{F_DROOP_BAND_PCT[1]:g} % "
    f"({SRC_F}), intersected with GFM_BOUNDS {GFM_BOUNDS.droop_pct}; H {GFM_BOUNDS.h_s} s",
    f"GFM current headroom {I_MAX_DEFAULT:g} pu default, {I_MAX_RANGE[0]:g}-{I_MAX_RANGE[1]:g} pu range ({SRC_IMAX})",
    "a static screen, not a stability study: " + LABEL,
)


@dataclasses.dataclass(frozen=True)
class Unit:
    """
    A converter of the campus: ``kind`` one of SOURCE_KINDS + LOAD_KINDS, installed ``mva``,
    ``k_gfm_min`` its guaranteed fault current as a GFM unit (None: K_GFM_MIN_DEFAULT, assumed).
    """

    id: str
    kind: str
    bus: str
    mva: float
    k_gfm_min: float | None = None


@dataclasses.dataclass(frozen=True)
class BusStrength:
    """
    A bus's worst-case S_k'' (min case, worst N-1, judged plant out) and its filters' Q_c.
    ``q_c_mvar`` None means ESCR was not run: plain SCR is used.
    """

    sk_mva: float
    q_c_mvar: float | None = None


@dataclasses.dataclass(frozen=True)
class IslandUnit:
    """A unit that forms the island, with its tuned settings (``gfm_applied.json``)."""

    mode: str
    droop_pct: float
    h_s: float | None = None
    i_max_pu: float | None = None


@dataclasses.dataclass(frozen=True)
class Profile:
    """
    The profile's control clauses. ``clauses`` maps 'q', 'f_droop' and 'services' to the
    clause cited as the source; a missing value takes the generic band.
    """

    q_mode: str | None = None
    q_droop_pct: float | None = None
    f_droop_pct: tuple[float, float] | None = None
    clauses: Mapping[str, str] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Proposal:
    rows: pd.DataFrame
    poc: dict
    escr_eff: dict
    reachable: bool
    ledger: tuple = LEDGER


#: worst-case S_k'' per bus given the GFM units in service, {unit id: credited k pu}
Rerun = Callable[[Mapping[str, float]], Mapping[str, float]]


def band(value: float) -> tuple[str, bool]:
    """(band, near_edge): the SCR_BANDS band, the weaker one within NEAR_EDGE of an edge (R1)."""
    # strict above the edge: a value at exactly edge x 1.1 (ESCR_TARGET for the 3 edge) is clear of it
    near = any(e * (1 - NEAR_EDGE) <= value < e * (1 + NEAR_EDGE) for e in SCR_BANDS)
    for i, edge in enumerate(SCR_BANDS):
        if value < edge * (1 + NEAR_EDGE):
            return BAND_NAMES[i], near
    return BAND_NAMES[-1], near


def _finite(x, what):
    if isinstance(x, bool) or not isinstance(x, numbers.Real) or not math.isfinite(x):
        raise ContractError(f"{what} must be a finite number, got {x!r}")
    return float(x)


def _check(units, strength, services, island, profile, poc, i_max_pu):
    ids = [u.id for u in units]
    if len(set(ids)) != len(ids):
        raise ContractError("duplicate unit id")
    for u in units:
        if u.kind not in SOURCE_KINDS + LOAD_KINDS:
            raise ContractError(
                f"unit {u.id}: kind must be one of {SOURCE_KINDS + LOAD_KINDS}, got {u.kind!r}"
            )
        if _finite(u.mva, f"unit {u.id} mva") <= 0:
            raise ContractError(f"unit {u.id}: mva must be > 0")
        if (
            u.k_gfm_min is not None
            and _finite(u.k_gfm_min, f"unit {u.id} k_gfm_min") < 0
        ):
            raise ContractError(f"unit {u.id}: k_gfm_min must be >= 0")
        if u.kind in SOURCE_KINDS and u.bus not in strength:
            raise ContractError(f"unit {u.id}: no strength for bus {u.bus!r}")
    for bus, s in strength.items():
        if _finite(s.sk_mva, f"bus {bus} sk_mva") <= 0:
            raise ContractError(f"bus {bus}: sk_mva must be > 0")
        if s.q_c_mvar is not None and _finite(s.q_c_mvar, f"bus {bus} q_c_mvar") < 0:
            raise ContractError(f"bus {bus}: q_c_mvar must be >= 0")
    if poc not in strength:
        raise ContractError(f"no strength for the PoC bus {poc!r}")
    bad = set(services) - set(SERVICES)
    if bad:
        raise ContractError(f"unknown services {sorted(bad)}; known {SERVICES}")
    by_id = {u.id: u for u in units}
    for uid, iu in island.items():
        if uid not in by_id or by_id[uid].kind not in SOURCE_KINDS:
            raise ContractError(
                f"island unit {uid!r} is not a generating or storage unit"
            )
        if iu.mode not in GFM_MODELS:
            raise ContractError(
                f"island unit {uid}: mode must be one of {GFM_MODELS}, got {iu.mode!r}"
            )
        _finite(iu.droop_pct, f"island unit {uid} droop_pct")
        # a tuned island i_max is kept as tuned (R7); only the proposed setting is held to Q3's range
        if (
            iu.i_max_pu is not None
            and _finite(iu.i_max_pu, f"island unit {uid} i_max_pu") < 1
        ):
            raise ContractError(
                f"island unit {uid}: i_max_pu must be at least 1, got {iu.i_max_pu!r}"
            )
    _i_max(i_max_pu)
    if profile.q_mode is not None and profile.q_mode not in Q_MODES:
        raise ContractError(
            f"profile q_mode must be one of {Q_MODES}, got {profile.q_mode!r}"
        )
    if (
        profile.q_droop_pct is not None
        and _finite(profile.q_droop_pct, "profile q_droop_pct") <= 0
    ):
        raise ContractError("profile q_droop_pct must be > 0")
    if profile.f_droop_pct is not None:
        lo, hi = (_finite(v, "profile f_droop_pct") for v in profile.f_droop_pct)
        if not 0 < lo <= hi:
            raise ContractError(
                f"profile f_droop_pct must be 0 < low <= high, got {profile.f_droop_pct}"
            )


def _i_max(v):
    v = _finite(v, "i_max_pu")
    if not I_MAX_RANGE[0] <= v <= I_MAX_RANGE[1]:
        raise ContractError(
            f"i_max_pu must be within {I_MAX_RANGE[0]:g}-{I_MAX_RANGE[1]:g} pu, got {v:g}"
        )
    return v


def _largest_first(units):
    return sorted(units, key=lambda u: (-u.mva, u.id))


def propose(
    units: Sequence[Unit],
    strength: Mapping[str, BusStrength],
    *,
    poc: str,
    services: Collection[str] = (),
    island: Mapping[str, IslandUnit] | None = None,
    profile: Profile | None = None,
    rerun: Rerun | None = None,
    i_max_pu: float = I_MAX_DEFAULT,
) -> Proposal:
    """
    One row per converter (``COLUMNS``) proposing its control (rules R1-R10 of the DC 12 spec).
    ``strength`` is per bus, the PoC included; ``rerun`` credits proposed GFM units by a
    worst-case short-circuit rerun (None: same-bus credit only).
    """
    island = dict(island or {})
    profile = profile or Profile()
    services = set(services)
    _check(units, strength, services, island, profile, poc, i_max_pu)
    sources = [u for u in units if u.kind in SOURCE_KINDS]
    by_id = {u.id: u for u in units}

    def credit(uid):
        k = by_id[uid].k_gfm_min
        return float(K_GFM_MIN_DEFAULT if k is None else k)

    def i_max_of(uid):
        iu = island.get(uid)
        return (
            float(iu.i_max_pu)
            if iu is not None and iu.i_max_pu is not None
            else float(i_max_pu)
        )

    # R1: the band of each bus on its worst-case ESCR before any GFM (all its converters as installed)
    installed = {}
    for u in sources:
        installed[u.bus] = installed.get(u.bus, 0.0) + u.mva

    def escr_at(bus, sk_mva, p_mva):
        return escr(sk_mva, strength[bus].q_c_mvar or 0.0, p_mva)

    escr0 = {bus: escr_at(bus, strength[bus].sk_mva, p) for bus, p in installed.items()}
    bands = {bus: band(v) for bus, v in escr0.items()}

    # R7, then R6: GFM units before the strength top-up
    gfm: dict[str, str] = {uid: island[uid].mode for uid in island}
    why: dict[str, list[str]] = {uid: ["R7"] for uid in island}
    inertia = "synthetic_inertia" in services
    auto_mode = "gfm_vsm" if inertia else "gfm_droop"
    bess = [u for u in _largest_first(sources) if u.kind in AUTO_GFM_KINDS]
    no_bess_for_service = False
    # R6: a required service needs a GFM unit, a VSM one when inertia is required
    met = "gfm_vsm" in gfm.values() if inertia else bool(gfm)
    if services & set(GFM_SERVICES) and not met:
        spare = [u for u in bess if u.id not in gfm]
        if spare:
            gfm[spare[0].id] = auto_mode
            why[spare[0].id] = ["R6"]
        else:
            no_bess_for_service = True

    cache: dict[frozenset, Mapping[str, float]] = {}

    def sk(on: frozenset) -> Mapping[str, float]:
        if on not in cache:
            if rerun is not None:
                got = rerun({uid: credit(uid) for uid in sorted(on)})
                missing = sorted(b for b in [*installed, poc] if b not in got)
                if missing:
                    raise ContractError(f"the rerun gave no S_k'' at {missing}")
                cache[on] = {
                    b: _finite(got[b], f"rerun S_k'' at {b}") for b in [*installed, poc]
                }
            else:  # fallback: a same-bus GFM unit credits k * S_n, a remote one nothing
                out = {b: s.sk_mva for b, s in strength.items()}
                for uid in on:
                    out[by_id[uid].bus] += credit(uid) * by_id[uid].mva
                cache[on] = out
        return cache[on]

    def p_gfl(bus, on):
        return sum(u.mva for u in sources if u.bus == bus and u.id not in on)

    def eff(on: frozenset, out: frozenset = frozenset()) -> dict:
        """ESCR_eff per GFL bus with ``on`` proposed GFM and ``out`` of them out of service."""
        s = sk(on - out)
        res = {}
        for bus in installed:
            p = p_gfl(bus, on)
            if p > 0:
                res[bus] = escr_at(bus, s[bus], p)
        return res

    def worst(on: frozenset) -> dict:
        """ESCR_eff per GFL bus, the minimum over all ``on`` in service and each single GFM unit out (A2)."""
        res = eff(on)
        for uid in sorted(on):
            for bus, v in eff(on, frozenset({uid})).items():
                res[bus] = min(res[bus], v)
        return res

    def holds(on: frozenset) -> bool:
        return all(v >= ESCR_TARGET for v in worst(on).values())

    # R5: weak and very weak buses top up BESS GFM, largest first
    weak = {b for b, (name, _) in bands.items() if name in WEAK_BANDS}
    if weak:
        on = frozenset(gfm)
        for u in bess:
            if holds(on):
                break
            if u.id in on:
                continue
            on = on | {u.id}
            gfm[u.id] = auto_mode
            why[u.id] = ["R5"]
    on = frozenset(gfm)
    final = eff(on)
    failing = {b for b, v in worst(on).items() if v < ESCR_TARGET}

    # the PoC summary: before (no GFM) and after (the proposal)
    total = sum(u.mva for u in sources)
    gfl_after = sum(u.mva for u in sources if u.id not in on)
    poc_row = {
        "bus": poc,
        "escr_eff_before": escr_at(poc, sk(frozenset())[poc], total)
        if total
        else math.inf,
        "escr_eff_after": escr_at(poc, sk(on)[poc], gfl_after)
        if gfl_after
        else math.inf,
        "gfm_units": sorted(on),
        "note": LABEL if rerun is not None else f"{NOTE_NO_RERUN}; {LABEL}",
    }

    rows = [
        _row(
            u,
            by_id,
            bands,
            escr0,
            strength,
            gfm,
            why,
            island,
            profile,
            services,
            i_max_of,
            failing,
            rerun is None,
            no_bess_for_service,
        )
        for u in units
    ]
    return Proposal(
        rows=pd.DataFrame(rows, columns=list(COLUMNS)),
        poc=poc_row,
        escr_eff=final,
        reachable=not failing,
    )


def _q_droop(profile):
    if profile.q_droop_pct is not None:
        return float(
            profile.q_droop_pct
        ), f"profile: {profile.clauses.get('q', 'Q-V droop clause')}"
    return Q_DROOP_DEFAULT_PCT, SRC_Q


def _f_range(profile):
    lo_b, hi_b = GFM_BOUNDS.droop_pct
    if profile.f_droop_pct is not None:
        lo, hi = profile.f_droop_pct
        src = f"profile: {profile.clauses.get('f_droop', 'frequency droop clause')}; gfm_tuning.GFM_BOUNDS"
    else:
        (lo, hi), src = F_DROOP_BAND_PCT, SRC_F
    lo, hi = max(lo, lo_b), min(hi, hi_b)
    if lo > hi:
        raise ContractError(
            f"profile f_droop_pct {profile.f_droop_pct} does not meet GFM_BOUNDS {GFM_BOUNDS.droop_pct}"
        )
    return (lo, hi), src


def _row(
    u,
    by_id,
    bands,
    escr0,
    strength,
    gfm,
    why,
    island,
    profile,
    services,
    i_max_of,
    failing,
    no_rerun,
    no_bess_for_service,
):
    row = dict.fromkeys(COLUMNS)
    row.update(unit=u.id, bus=u.bus)
    if u.kind in LOAD_KINDS:
        notes = [NOTE_LOAD]
        row.update(
            mode="load", rules=("R2", "R10"), sources=(SRC_GFM_KIND,), near_edge=False
        )
        if u.bus in bands:
            row.update(
                escr_worst=escr0[u.bus], band=bands[u.bus][0], near_edge=bands[u.bus][1]
            )
            if bands[u.bus][0] in WEAK_BANDS:
                notes.append(NOTE_LOADS)
        if no_rerun:
            notes.append(NOTE_NO_RERUN)
        row["note"] = "; ".join(notes + [LABEL])
        return row
    name, near = bands[u.bus]
    rules, srcs, notes = (
        ["R1"],
        [SRC_BANDS] + ([SRC_BAND_5] if name in ("moderate", "strong") else []),
        [],
    )
    row.update(escr_worst=escr0[u.bus], band=name, near_edge=near)
    if strength[u.bus].q_c_mvar is None:
        notes.append(NOTE_SCR)
    weak = name in WEAK_BANDS
    droop, q_src = _q_droop(profile)
    if u.id in gfm:
        rules += why[u.id] + ["R8", "R9"]
        mode = gfm[u.id]
        if why[u.id] == ["R6"]:
            srcs.append(
                f"profile: {profile.clauses.get('services', 'required services clause')}"
            )
        if why[u.id] == ["R5"]:
            srcs.append(SRC_TOPUP)
        if u.id in island:
            iu = island[u.id]
            d_range = (float(iu.droop_pct), float(iu.droop_pct))
            h_range = (
                (float(iu.h_s), float(iu.h_s)) if iu.h_s is not None else GFM_BOUNDS.h_s
            )
            srcs.append("island plan: gfm_applied.json")
        else:
            d_range, f_src = _f_range(profile)
            h_range = GFM_BOUNDS.h_s
            srcs.append(f_src)
        srcs += [q_src, SRC_IMAX]
        row.update(
            mode=mode,
            q_mode="inherent_qv",
            q_droop_pct=droop,
            gfm_droop_pct_range=d_range,
            h_s_range=tuple(h_range),
            i_max_pu=i_max_of(u.id),
        )
    else:
        rules.append("R2")
        if u.kind not in AUTO_GFM_KINDS:
            notes.append(NOTE_GFM_POSSIBLE)
        srcs.append(SRC_GFM_KIND)
        frequency = bool(services & set(FREQUENCY_SERVICES))
        mode = "gfl_fw" if frequency else "gfl_qu"
        if frequency:
            rules.append("R6")
        rules.append({"strong": "R3", "moderate": "R4"}.get(name, "R5"))
        if name != "strong":
            notes.append(NOTE_PLL)
            srcs.append(SRC_PLL)
        if weak:
            rules.append("R8")
            row.update(q_mode="q_of_v", q_droop_pct=droop)
            srcs.append(q_src)
        else:
            row.update(q_mode=profile.q_mode, q_droop_pct=profile.q_droop_pct)
            if profile.q_mode is not None:
                rules.append("R8")
                srcs.append(f"profile: {profile.clauses.get('q', 'Q mode clause')}")
        row["mode"] = mode
    if weak:
        rules.append("R5")  # deduplicated below
        notes.append(NOTE_LOADS)
        if u.bus in failing:
            notes.append(NOTE_UNREACHABLE)
    if no_rerun:
        notes.append(NOTE_NO_RERUN)
    if name == "very_weak":
        notes.append(NOTE_EMT)
    if no_bess_for_service:
        notes.append(NOTE_NO_BESS)
    rules.append("R10")
    notes.append(LABEL)
    row.update(
        rules=tuple(dict.fromkeys(rules)),
        sources=tuple(dict.fromkeys(srcs)),
        note="; ".join(notes),
    )
    return row


def strength_rerun(
    net,
    dispatch,
    loads,
    hour,
    registry,
    templates,
    units: Sequence[Unit],
    buses: Sequence[str],
    *,
    cap: int,
    n2: bool = False,
) -> Rerun:
    """
    A ``Rerun`` on ``strength_outages.outage_fault_levels``: at ``buses`` (the GFL buses and the
    PoC), the GFL generating and storage units there are judged (out of service), the proposed GFM
    units stay in service, wherever they are, and are credited as current sources at their k. The
    worst case is the smallest finite S_k'' over intact and every outage (strength._worst's rule:
    an outage that islands a bus is not its worst case).
    """
    from gridspine.static.strength_outages import outage_fault_levels

    at = set(buses)

    def rerun(gfm: Mapping[str, float]) -> dict:
        judged = [
            u.id
            for u in units
            if u.kind in SOURCE_KINDS and u.bus in at and u.id not in gfm
        ]
        got = outage_fault_levels(
            net,
            dispatch,
            loads,
            hour,
            registry,
            templates,
            buses,
            cap=cap,
            n2=n2,
            judged=judged,
            current_sources=dict(gfm),
        )
        table = pd.concat([got.intact.to_frame("intact").T, got.outages])
        worst = {b: _worst(table[b])[1] for b in buses}
        empty = sorted(b for b, v in worst.items() if v is None)
        if empty:
            raise ContractError(f"no finite fault level at {empty} in any case")
        return worst

    return rerun
