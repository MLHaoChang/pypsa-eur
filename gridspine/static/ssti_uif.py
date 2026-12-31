"""
The SSTI unit-interaction-factor screen (grid-compliance issue GC-08, TRGC 19).

Sub-synchronous torsional interaction (SSTI) between a converter plant and a
nearby synchronous machine's shaft is screened with the EPRI unit interaction
factor:

    UIF_i = (S_plant / S_i) * (1 - SC_i / SC_tot)^2

* ``S_plant``: the converter plant's rating (MVA) at the evaluation bus;
* ``S_i``: machine i's rating (MVA);
* ``SC_tot``: the three-phase fault level (MVA) at the evaluation bus with
  every machine in;
* ``SC_i``: the same fault level with machine i out.

A machine whose fault infeed at the bus is nil (SC_i = SC_tot) has UIF 0. A
UIF above the threshold (the grid-code profile's ``ssti_uif_threshold``;
without it ``DEFAULT_THRESHOLD``, marked ``assumed``) flags the machine for an
EMT SSTI study; a UIF equal to the threshold clears.

**Campus.** The machines are the campus's ``genset`` units. The evaluation
buses are every bus where converter-interfaced units (BESS, PV, wind, fuel
cell, UPS) or the rectifier-fed load connect, each with its own ``S_plant``:
at the PCC the grid's infeed dominates SC_tot, which would understate UIF.
The PCC row is kept for information and does not set the verdict. Fault
levels come from ``campus_sc.campus_fault_levels`` (IEC 60909 through
pandapower) with the machines alone energised, in its max and min cases (a
converter's current-source infeed would raise SC_tot and understate UIF); the verdict is the worst over buses,
cases and machines, since a weak grid raises a machine's share.

**Island (GC-08b).** A campus whose PCC tie is normally open
(``tie_normally_open``), or that declares island requirements
(``campus.island["requirements"]``, GC-08e), is also screened with the grid out (``islands``), in the cases
``ISLAND_CASES``: SC_i and SC_tot then come from the
machines alone, so a lone genset has SC_i = 0 and UIF = S_plant / S_i. Counting
the grid's infeed there would understate the islanded UIF many times over. The
island rows carry their own case label, IEC 60909's c for that case and the role
``ROLE_ISLAND``. The PCC information row is left out of the island cases: with no
grid there is no infeed to dominate it, and the PCC is screened, if at all, as a
converter bus. A
bus no machine feeds islanded (SC_tot 0) reads "not evaluated", never clear.
``UifStudy.island_verdict`` is the worst over the island rows (any "not
evaluated" row keeps it from clearing); ``verdict`` and ``worst_uif`` stay the
grid cases' alone. The scorecard and the pack judge the island rows from both
(GC-08e).

Screening only: the binding answer is the EMT study.
"""

from __future__ import annotations

import dataclasses
import functools
import math

import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import refuse_built

LABEL = "screening; binding answer is the EMT study"
DEFAULT_THRESHOLD = 0.1
#: SC_i above SC_tot by at most this fraction of SC_tot is rounding: clamped and noted; beyond it, refused.
SC_TOLERANCE = 1e-6
PROFILE_KEY = "ssti_uif_threshold"
CASES = ("max", "min")
#: The island cases (grid out): their label and the IEC 60909 case they run.
ISLAND_CASES = {"island max": "max", "island min": "min"}
#: Unit kinds that connect through a converter (the load is rectifier-fed).
CONVERTER_KINDS = ("bess", "pv", "wind", "fuel_cell", "ups", "load")
MACHINE_KIND = "genset"
ROLE_CONVERTER = "converter bus"
ROLE_PCC = "PCC (information)"
#: An island-case row at a converter bus, judged by the scorecard and the pack (GC-08e). GC-08b wrote it as
#: "island converter bus (not judged)"; the readers accept both (``grid_readiness.UIF_ROLES_ISLAND``).
ROLE_ISLAND = "island converter bus"
NO_ISLAND_SOURCE = (
    "no synchronous machine feeds this bus with the grid out: SC_tot is 0, so no UIF"
)
PLANT_NOTE = (
    "S_plant is the sum at the bus of each converter-interfaced unit's s_mva and the rectifier-fed load's "
    "p_mw / pf (conservative)"
)
NO_THRESHOLD = f"the grid code sets no UIF threshold: {DEFAULT_THRESHOLD:g} is an assumed screening value"
NO_MACHINES = "no synchronous machine (genset) in the campus: no SSTI screen"
NO_CONVERTERS = "no converter-interfaced unit or load in the campus: no SSTI screen"
CLAMPED = "SC_i above SC_tot within the rounding tolerance: taken as SC_tot"
COLUMNS = (
    "bus",
    "role",
    "case",
    "c",
    "machine",
    "s_plant_mva",
    "s_machine_mva",
    "sc_without_mva",
    "sc_tot_mva",
    "uif",
    "threshold",
    "verdict",
    "assumed",
    "note",
    "label",
)


@dataclasses.dataclass
class UifStudy:
    rows: pd.DataFrame
    verdict: str  # "flag", "clear" or "not evaluated": the grid cases (GC-08) alone
    worst_uif: float
    notes: list
    #: The island cases' own verdict and worst UIF (GC-08b); "not evaluated" for a campus that does not
    #: ``islands``. Kept apart from ``verdict``: the scorecard and the pack judge them from both (GC-08e).
    island_verdict: str = "not evaluated"
    island_worst_uif: float = math.nan


def _finite(name: str, v) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ContractError(f"UIF screen: {name} must be a number, got {v!r}") from None
    if not math.isfinite(x):
        raise ContractError(f"UIF screen: {name} must be finite, got {v!r}")
    return x


def uif(
    s_plant_mva,
    s_machine_mva,
    sc_without_mva,
    sc_tot_mva,
    tolerance: float = SC_TOLERANCE,
) -> tuple[float, bool]:
    """
    ``(UIF, clamped)`` for one machine. ``clamped`` when SC_i stood above SC_tot within ``tolerance``
    (a fraction of SC_tot) and was taken as SC_tot; further above is refused.
    """
    s_plant = _finite("S_plant", s_plant_mva)
    s_i = _finite("S_i", s_machine_mva)
    sc_i = _finite("SC_i", sc_without_mva)
    sc_tot = _finite("SC_tot", sc_tot_mva)
    if s_plant <= 0:
        raise ContractError(f"UIF screen: S_plant must be > 0, got {s_plant}")
    if s_i <= 0:
        raise ContractError(f"UIF screen: S_i must be > 0, got {s_i}")
    if sc_tot <= 0:
        raise ContractError(f"UIF screen: SC_tot must be > 0, got {sc_tot}")
    if sc_i < 0:
        raise ContractError(f"UIF screen: SC_i must be >= 0, got {sc_i}")
    clamped = False
    if sc_i > sc_tot:
        if sc_i > sc_tot * (1.0 + tolerance):
            raise ContractError(
                f"UIF screen: SC_i {sc_i} above SC_tot {sc_tot}: a machine out cannot raise the "
                f"fault level"
            )
        sc_i, clamped = sc_tot, True
    return s_plant / s_i * (1.0 - sc_i / sc_tot) ** 2, clamped


def judge(value: float, threshold: float) -> str:
    """``flag`` when UIF is above ``threshold``; equal clears."""
    return "flag" if value > threshold else "clear"


def threshold_from_profile(profile: dict | None) -> tuple[float | None, list]:
    """
    The profile's ``ssti_uif_threshold`` and where it comes from: ``(value or None, [{"key", "clause",
    "source"}])``.
    """
    lim = (profile or {}).get(PROFILE_KEY)
    if not isinstance(lim, dict):
        return None, []
    return _finite(PROFILE_KEY, lim["value"]), [
        {"key": PROFILE_KEY, "clause": lim.get("clause"), "source": lim.get("source")}
    ]


# --- torsional bands for load-side sizing (DC study-chain 08) ------------------------------------------------

#: The profile key for the shaft-pulsation share eps (pu of the machine rating) a forced power oscillation may
#: impose on a machine at a torsional mode.
PULSATION_KEY = "ssti_torsional_pulsation_pu"
#: eps when the profile sets none: generic engineering, "assumed" (SAGC-1).
DEFAULT_PULSATION_PU = 0.01
#: The rows a band limit is read from: the converter buses, grid and island cases (both island role spellings,
#: ``grid_readiness.UIF_ROLES_ISLAND``). The PCC information row never binds, as it never sets the verdict.
BAND_ROLES = (ROLE_CONVERTER, ROLE_ISLAND, "island converter bus (not judged)")
#: The sub-synchronous scan's series rows (``subsync_scan.SERIES``), named here to keep this module numpy-free.
SERIES_KIND = "series resonance"
EMT_NEEDED = "EMT study needed: a sub-synchronous series resonance lies within the clearance of this mode"
NO_SHARE = (
    "the machine takes no share of the plant's oscillation here (UIF 0): no limit"
)
NO_ROW = "the UIF screen has no evaluated row for this machine: no limit can be read"
#: A series row with no finite complement that is not one the engine writes for "no resonance here"
#: (``resonance_free``): whether a resonance lies near the mode cannot be read, so the band is not judged
#: (GK A (64) T8, (66)).
RESONANCE_UNREAD = "a sub-synchronous series resonance has no readable complement frequency: its distance to the mode is not known"


def pulsation_from_profile(profile: dict | None) -> tuple[float | None, list]:
    """The profile's ``ssti_torsional_pulsation_pu`` and where it comes from, as ``threshold_from_profile``."""
    lim = (profile or {}).get(PULSATION_KEY)
    if not isinstance(lim, dict):
        return None, []
    value = _finite(PULSATION_KEY, lim["value"])
    if value <= 0:
        raise ContractError(f"UIF screen: {PULSATION_KEY} must be > 0, got {value}")
    return value, [
        {"key": PULSATION_KEY, "clause": lim.get("clause"), "source": lim.get("source")}
    ]


def _no_resonance_shown(series: pd.DataFrame) -> pd.Series:
    """
    Per row: empty ``f_er_hz`` and ``margin_hz`` and a note that says why. Empty means empty: text that is not a
    number is not. A table without those columns shows it on no row (fail closed).
    """
    if not {"verdict", "f_er_hz", "margin_hz", "note"} <= set(series.columns):
        return pd.Series(False, index=series.index)
    named = series["note"].map(lambda v: isinstance(v, str) and bool(v.strip()))
    return series["f_er_hz"].isna() & series["margin_hz"].isna() & named.astype(bool)


def band_clear(series: pd.DataFrame) -> pd.Series:
    """
    Per row: a far-side band row the engine wrote for a scan with no crossing (``ssti_screens_campus``:
    verdict ``clear``, an empty f_er and margin, a note naming the band).
    """
    shown = _no_resonance_shown(series)
    return shown & (series["verdict"] == "clear") if shown.any() else shown


def resonance_free(series: pd.DataFrame) -> pd.Series:
    """
    Per row: one the engine writes when the model has no series resonance to place: ``band_clear``, the same
    row held at ``check`` by a mode outside the scan band, or ``not evaluated`` because the model has no series
    capacitor. The last two are read by the engine's own reason in the note (``subsync_scan.OUT_OF_BAND``,
    ``NO_SERIES_CAP``): for any other reason the row is not one.
    """
    from gridspine.static.subsync_scan import NO_SERIES_CAP, OUT_OF_BAND

    shown = _no_resonance_shown(series)
    if not shown.any():
        return shown
    no_cap = series["note"].map(
        lambda v: isinstance(v, str) and NO_SERIES_CAP in v.split("; ")
    )
    out_of_band = OUT_OF_BAND.partition("{modes}")[2].partition("{band}")[0]
    outside = series["note"].map(lambda v: isinstance(v, str) and out_of_band in v)
    verdict = series["verdict"]
    return band_clear(series) | (
        shown
        & (((verdict == "check") & outside) | ((verdict == "not evaluated") & no_cap))
    )


def band_limits(
    uif_rows: pd.DataFrame,
    modes: dict,
    clearance_hz: float,
    *,
    clearance_assumed: bool,
    eps_pu: float | None = None,
    eps_assumed: bool = False,
    resonance: pd.DataFrame | None = None,
) -> list[dict]:
    """
    One band per torsional mode of ``modes`` (``{machine: [Hz, ...]}``), [mode - c, mode + c] with c the
    torsional clearance (``subsync_scan.clearance_from_profile``; its lower edge is floored at 0 Hz), and the
    largest power-oscillation amplitude (MW, peak) the plant may put on its bus in that band:

        dP_lim = eps x S_plant / UIF_i = eps x S_i / (1 - SC_i / SC_tot)^2

    with UIF_i = (S_plant / S_i)(1 - SC_i / SC_tot)^2 computed by ``uif`` itself, term for term. A plant swing
    dP shares (1 - SC_i / SC_tot)^2 of itself onto machine i; held to eps x S_i (pu shaft pulsation, eps
    ``eps_pu``, ``DEFAULT_PULSATION_PU`` assumed without one), dP_lim follows. The band's limit is the smallest
    over the machine's evaluated rows at the converter buses (``BAND_ROLES``, grid and island cases); its
    ``basis`` is ``uif``, ``no_share`` (every row UIF 0: no limit) or ``no_row`` (no evaluated row: no limit can
    be read). A series row of ``resonance`` whose complement lies less than c from the mode marks the band
    ``emt`` (``EMT_NEEDED``): the plant's damping there is the EMT study's answer. ``assumed`` lists the assumed
    inputs (``eps``, ``clearance``). A series row with no finite complement that is not ``resonance_free`` marks
    every band not ``emt`` ``resonance_unread`` (``RESONANCE_UNREAD``): never judged clear. Screening only: the
    binding answer is the EMT study.
    """
    c = _finite("clearance_hz", clearance_hz)
    if c <= 0:
        raise ContractError(f"UIF screen: clearance_hz must be > 0, got {c}")
    eps = DEFAULT_PULSATION_PU if eps_pu is None else _finite("eps_pu", eps_pu)
    if eps <= 0:
        raise ContractError(f"UIF screen: eps_pu must be > 0, got {eps}")
    assumed = [
        *(["eps"] if eps_pu is None or eps_assumed else []),
        *(["clearance"] if clearance_assumed else []),
    ]
    rows = uif_rows[
        uif_rows["role"].isin(BAND_ROLES) & (uif_rows["verdict"] != "not evaluated")
    ]
    series = (
        resonance[resonance["kind"] == SERIES_KIND]
        if resonance is not None and len(resonance)
        else pd.DataFrame(columns=["f_comp_hz"])
    )
    comp = pd.to_numeric(series["f_comp_hz"], errors="coerce").astype(float)
    comps = [float(f) for f in comp if math.isfinite(f)]
    unread = bool(
        (~comp.map(math.isfinite).astype(bool) & ~resonance_free(series)).any()
    )
    out = []
    for machine in sorted(modes, key=str):
        mine = rows[rows["machine"].astype(str) == str(machine)]
        best = None
        for r in mine.itertuples(index=False):
            value, _ = uif(
                r.s_plant_mva, r.s_machine_mva, r.sc_without_mva, r.sc_tot_mva
            )
            if value > 0:
                lim = eps * float(r.s_plant_mva) / value
                if best is None or lim < best[0]:
                    best = (lim, r, value)
        basis = "uif" if best is not None else "no_share" if len(mine) else "no_row"
        for mode in sorted(
            _finite(f"torsional mode of {machine}", f) for f in modes[machine]
        ):
            emt = any(abs(f - mode) < c for f in comps)
            note = [
                *([EMT_NEEDED] if emt else []),
                *([RESONANCE_UNREAD] if unread and not emt else []),
                *([NO_SHARE] if basis == "no_share" else []),
                *([NO_ROW] if basis == "no_row" else []),
            ]
            out.append(
                {
                    "machine": str(machine),
                    "mode_hz": mode,
                    "f_lo_hz": max(mode - c, 0.0),
                    "f_hi_hz": mode + c,
                    "clearance_hz": c,
                    "eps_pu": eps,
                    "limit_mw": None if best is None else best[0],
                    "basis": basis,
                    "bus": None if best is None else str(best[1].bus),
                    "case": None if best is None else str(best[1].case),
                    "uif": None if best is None else best[2],
                    "s_machine_mva": None
                    if best is None
                    else float(best[1].s_machine_mva),
                    "s_plant_mva": None if best is None else float(best[1].s_plant_mva),
                    "emt": emt,
                    "resonance_unread": unread and not emt,
                    "assumed": list(assumed),
                    "note": "; ".join(note),
                    "label": LABEL,
                }
            )
    return out


def screen(
    s_plant_mva,
    machines: dict,
    sc_tot_mva,
    threshold: float | None = None,
    *,
    assumed: bool = False,
    bus: str = "",
    role: str = ROLE_CONVERTER,
    case: str = "",
    c: float = math.nan,
    notes=(),
) -> pd.DataFrame:
    """
    One row per machine at one evaluation bus. ``machines`` is ``{name: (S_i MVA, SC_i MVA)}``.
    ``threshold`` None takes ``DEFAULT_THRESHOLD`` and marks every row ``assumed``, as does ``assumed``
    (a threshold that is not the code's).
    """
    limit = DEFAULT_THRESHOLD if threshold is None else _finite("threshold", threshold)
    if limit <= 0:
        raise ContractError(f"UIF screen: threshold must be > 0, got {limit}")
    rows = []
    for name, (s_i, sc_i) in machines.items():
        value, clamped = uif(s_plant_mva, s_i, sc_i, sc_tot_mva)
        note = [
            *notes,
            *([NO_THRESHOLD] if threshold is None else []),
            *([CLAMPED] if clamped else []),
        ]
        rows.append(
            {
                "bus": bus,
                "role": role,
                "case": case,
                "c": c,
                "machine": name,
                "s_plant_mva": float(s_plant_mva),
                "s_machine_mva": float(s_i),
                "sc_without_mva": min(float(sc_i), float(sc_tot_mva)),
                "sc_tot_mva": float(sc_tot_mva),
                "uif": value,
                "threshold": limit,
                "verdict": judge(value, limit),
                "assumed": threshold is None or assumed,
                "note": "; ".join(note),
                "label": LABEL,
            }
        )
    return pd.DataFrame(rows, columns=list(COLUMNS))


def plant_mva_by_bus(units: pd.DataFrame) -> dict:
    """``{bus: S_plant MVA}`` over the converter-interfaced units and loads (``PLANT_NOTE``)."""
    out: dict = {}
    for uid, u in units[units["kind"].isin(CONVERTER_KINDS)].iterrows():
        if u["kind"] == "load":
            pf = _finite(f"pf of {uid}", u["pf"])
            if not 0 < pf <= 1:
                raise ContractError(
                    f"UIF screen: pf of {uid} must be in (0, 1], got {pf}"
                )
            s = _finite(f"p_mw of {uid}", u["p_mw"]) / pf
        else:
            s = _finite(f"s_mva of {uid}", u["s_mva"])
        if s < 0:
            raise ContractError(
                f"UIF screen: the rating of {uid} must be >= 0, got {s}"
            )
        out[str(u["bus"])] = out.get(str(u["bus"]), 0.0) + s
    return out


def _s_mva(levels: pd.DataFrame, bus: str, case: str) -> float:
    row = levels[levels["bus"] == bus].iloc[0]
    return math.sqrt(3.0) * float(row["vn_kv"]) * float(row[f"ikss_{case}_ka"])


def islands(campus) -> bool:
    """
    Whether the campus is screened islanded: its PCC tie is normally open, or it declares island
    requirements (``campus.island["requirements"]``), so it can run with the grid out (GC-08e).
    """
    refuse_built(campus, all_periods=True)
    island = getattr(campus, "island", None) or {}
    return bool(campus.tie_normally_open) or island.get("requirements") is not None


def campus_uif(
    campus, threshold: float | None = None, *, assumed: bool = False, fault_levels=None
) -> UifStudy:
    """
    The UIF screen of a built campus (module docstring). ``fault_levels(campus, installed, island=False)``
    defaults to ``campus_sc.campus_fault_levels``; it is called with ``island=True`` only for a campus that
    ``islands``. Two gensets on one bus each take their own K_G there (GC-08f,
    ``island_sc.fold_k_g_on_shared_buses``), so SC_tot is the IEC 60909 sum of their admittances.
    """
    refuse_built(campus)
    from gridspine.static.harmonic_scan import grid_c

    if fault_levels is None:
        from gridspine.static.campus_sc import campus_fault_levels

        fault_levels = functools.partial(campus_fault_levels, motors=False)
    units = campus.units
    machines = units[units["kind"] == MACHINE_KIND]
    plants = plant_mva_by_bus(units)
    if machines.empty or not plants:
        note = NO_MACHINES if machines.empty else NO_CONVERTERS
        return UifStudy(
            rows=pd.DataFrame(columns=list(COLUMNS)),
            verdict="not evaluated",
            worst_uif=math.nan,
            notes=[note],
        )
    pcc = str(campus.net.bus.at[int(campus.net.ext_grid.iloc[0]["bus"]), "name"])
    every = set(
        machines.index
    )  # the machines alone: a converter's or a motor's infeed would understate UIF
    evaluate = [(b, s, ROLE_CONVERTER) for b, s in sorted(plants.items())] + [
        (pcc, sum(plants.values()), ROLE_PCC)
    ]
    full = fault_levels(campus, every)
    out = {uid: fault_levels(campus, every - {uid}) for uid in machines.index}
    states = [(full, out, {case: case for case in CASES}, evaluate)]
    if islands(campus):
        full_i = fault_levels(campus, every, island=True)
        # with the grid out and no other machine, nothing feeds the fault
        out_i = {
            uid: fault_levels(campus, every - {uid}, island=True)
            if every - {uid}
            else None
            for uid in machines.index
        }
        # islanded there is no grid to dominate the PCC: its information row is left out
        states.append(
            (
                full_i,
                out_i,
                ISLAND_CASES,
                [(b, s, ROLE_ISLAND) for b, s, _ in evaluate[:-1]],
            )
        )
    frames = []
    for levels, without, cases, buses in states:
        for label, case in cases.items():
            for bus, s_plant, role in buses:
                vn = float(levels.loc[levels["bus"] == bus, "vn_kv"].iloc[0])
                sc_tot = _s_mva(levels, bus, case)
                if role == ROLE_ISLAND and not (math.isfinite(sc_tot) and sc_tot > 0):
                    frames.append(
                        _unevaluated(
                            s_plant,
                            machines,
                            threshold,
                            assumed,
                            bus,
                            label,
                            grid_c(vn, case),
                        )
                    )
                    continue
                ms = {
                    uid: (
                        float(machines.at[uid, "s_mva"]),
                        0.0
                        if without[uid] is None
                        else _s_mva(without[uid], bus, case),
                    )
                    for uid in machines.index
                }
                frames.append(
                    screen(
                        s_plant,
                        ms,
                        sc_tot,
                        threshold,
                        assumed=assumed,
                        bus=bus,
                        role=role,
                        case=label,
                        c=grid_c(vn, case),
                        notes=[PLANT_NOTE],
                    )
                )
    rows = pd.concat(frames, ignore_index=True)
    judged = rows[rows["role"] == ROLE_CONVERTER]
    worst = float(judged["uif"].max())
    verdict = "flag" if (judged["verdict"] == "flag").any() else "clear"
    island = rows[rows["role"] == ROLE_ISLAND]
    island_verdict, island_worst = "not evaluated", math.nan
    if not island.empty:
        island_worst = float(
            island["uif"].max()
        )  # NaN rows (not evaluated) are skipped
        if (island["verdict"] == "flag").any():
            island_verdict = "flag"
        elif (island["verdict"] == "clear").all():
            island_verdict = "clear"
    return UifStudy(
        rows=rows,
        verdict=verdict,
        worst_uif=worst,
        notes=[PLANT_NOTE],
        island_verdict=island_verdict,
        island_worst_uif=island_worst,
    )


def _unevaluated(s_plant, machines, threshold, assumed, bus, case, c) -> pd.DataFrame:
    """The rows of an island bus that no machine feeds (``NO_ISLAND_SOURCE``): no UIF, not evaluated."""
    limit = DEFAULT_THRESHOLD if threshold is None else _finite("threshold", threshold)
    note = "; ".join(
        [PLANT_NOTE, NO_ISLAND_SOURCE, *([NO_THRESHOLD] if threshold is None else [])]
    )
    return pd.DataFrame(
        [
            {
                "bus": bus,
                "role": ROLE_ISLAND,
                "case": case,
                "c": c,
                "machine": uid,
                "s_plant_mva": float(s_plant),
                "s_machine_mva": float(machines.at[uid, "s_mva"]),
                "sc_without_mva": 0.0,
                "sc_tot_mva": 0.0,
                "uif": math.nan,
                "threshold": limit,
                "verdict": "not evaluated",
                "assumed": threshold is None or assumed,
                "note": note,
                "label": LABEL,
            }
            for uid in machines.index
        ],
        columns=list(COLUMNS),
    )
