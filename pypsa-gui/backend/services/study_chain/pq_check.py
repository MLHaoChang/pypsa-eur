# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 46: the data-centre load's power-quality emissions, checked at the
point of connection.

The emission set is one row per emitting stage of the DC load: the UPS
rectifiers that carry the IT power supplies, the cooling drives and the
auxiliary load, each with a rated MVA, a drive topology or a supplied current
spectrum, and the source of every default. ``check`` runs the existing static
screens on it at one point of connection:

- harmonic voltage (``gridspine.static.harmonics``): THD and the worst order;
- current distortion (``gridspine.static.current_tdd``): TDD and the worst
  order against IEEE 519-2014;
- flicker (``gridspine.static.flicker``): the fast load steps of issue 06's
  sub-second windows (``services.dc_hires_load``), each 10-min interval as one
  equivalent unit whose Pst is the analytic method's sum over the interval's
  unequal changes; Plt from the intervals' cubic mean.

The THD and Pst limits are read from the study-basis record
(``basis.limits_for("load", ...)``). The record holds no per-order harmonic,
Plt or current-distortion limit, so those come from the record's power-quality
grid-code profile (``basis.PQ_PROFILE``) through the screens' own readers, and
each such row says so. Filter design is out of scope: a spectrum is judged as
supplied. Pure: nothing is written.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from services.adequacy import flicker_inputs as fi
from services.study_chain import basis as B

POC = "PoC"
STAGE = "load"
#: Power factor of every template unit, so rated MVA = MW / PF (assumed).
TEMPLATE_PF = 0.95
#: Changes the flicker screen counts: larger than this voltage change, % of
#: nominal (assumed; generic engineering, well below a visible step).
HYSTERESIS_D_PCT = 0.05
FLICKER_UNIT = "dc_load_steps"

_PF_SOURCE = (
    f"assumed: power factor {TEMPLATE_PF:g}, rated MVA = MW / PF (generic engineering)"
)
_PROFILE_ONLY = "grid-code profile {name}, not in the study basis"

LEDGER = (
    "the template spectra are the harmonic screen's demo shapes per topology, not a vendor's; "
    "a supplied spectrum replaces them",
    "the UPS rectifiers carry the IT power supplies; a double-conversion UPS isolates the "
    "supplies' own harmonics from the grid (assumed topology)",
    "I_L is the stated maximum demand; without one, the DC load's rated MVA, not IEEE 519's "
    "average of monthly maximum demands",
    "harmonic currents of the units sum with the IEC 61000-3-6 summation exponents "
    "(the harmonic screen's law 'iec')",
    "every voltage change of the sub-second window is a rectangular step (F = 1), conservative "
    "for the load's ramps; each 10-min interval's unequal changes sum by the IEC 61000-3-3 "
    "analytic method into one equivalent unit",
    "Plt is the cubic mean of an event hour's six 10-min Pst, the hour taken to repeat over "
    "the 2 h of twelve intervals (the event hour is the worst, so conservative)",
    f"changes of {HYSTERESIS_D_PCT:g} % of nominal voltage or less are noise, not counted (assumed)",
    "no smoothing battery or dynamic reactive support is credited (conservative)",
    "without a supplied X/R, a change's voltage form takes its X/R-free bound, "
    "dP · sqrt(1 + tan² φ), so an assumed X/R never makes a flicker pass",
    "filter design is out of scope: a spectrum is judged as supplied",
)


class PqCheckError(ValueError):
    """An emission set or point of connection the check cannot read."""


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise PqCheckError(message)


def _gridspine():
    """The screens and the grid-code profiles; PqCheckError when this build has
    no gridspine (packaging test: OPTIONAL_AT_RUNTIME), so the check is a named
    problem, never a 500."""
    try:
        from gridspine.static import current_tdd, flicker, harmonics
        from gridspine.templates import grid_codes
    except ImportError as exc:
        raise PqCheckError(
            "the power-quality screens need the grid study engine, which this build does not have"
        ) from exc
    return harmonics, flicker, current_tdd, grid_codes


def _positive(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


# ── the emission set ─────────────────────────────────────────────────────────


def _plant_overhead_mw(spec, timezone: str | None) -> float:
    """With the cooling plant on (DC 13): the largest hourly facility less IT MW
    of any phase, each phase's plant with no storage dispatch over a full year
    of hours on the template's clock; ``CoolingPlantUnreadable`` when the
    plant's figures cannot be computed."""
    from services import dc_cooling_plant
    from services.dc_load_profile import _basis_snapshots

    snapshots = _basis_snapshots(spec)
    peaks = []
    for index, phase in enumerate(spec.phases):
        it, facility = dc_cooling_plant.no_storage_parts(
            spec, index, snapshots, phase.it_mw, timezone
        )
        peaks.append(float((facility - it).max()))
    return max(peaks)


def template_emission_set(
    spec, aux_share: float, *, timezone: str | None = None
) -> list[dict]:
    """The DC load's default emission set from its load spec
    (``DataCentreLoadSpec``) and the hires settings' ``aux_share``. The UPS
    rectifiers carry the largest phase's IT MW and the UPS and distribution
    losses; the non-IT overhead at design PUE is cooling drives (1 -
    ``aux_share``) and auxiliary load (``aux_share``), as ``dc_hires_load``
    splits it. Every row carries its source. With the cooling plant on (DC 13)
    the overhead is the plant's peak hourly overhead with no storage
    (``_plant_overhead_mw`` on the ``timezone`` clock), never the PUE at
    design; ``CoolingPlantUnreadable`` when it cannot be computed."""
    it_mw = max(p.it_mw for p in spec.phases)
    if getattr(spec, "cooling", None) is None:
        overhead = (spec.pue_at_design - 1.0) * it_mw
        basis = "non-IT overhead at design PUE"
    else:
        overhead = _plant_overhead_mw(spec, timezone)
        basis = (
            "non-IT overhead as the cooling plant's peak hourly overhead with no "
            "storage (the largest of any phase)"
        )
    share = float(aux_share)
    _need(
        math.isfinite(share) and 0.0 <= share <= 1.0,
        "the auxiliary share must be in [0, 1]",
    )
    ups_mw = it_mw * (1.0 + spec.ups_distribution_loss_share)
    rows = (
        (
            "ups_rectifiers",
            "UPS rectifiers (IT power supplies)",
            ups_mw,
            "active-front-end",
            "largest phase IT MW with UPS and distribution losses; double-conversion UPS with an "
            "active front end (assumed topology)",
        ),
        (
            "cooling_drives",
            "Cooling drives",
            (1.0 - share) * overhead,
            "6-pulse",
            f"{basis} less the auxiliary share; variable-speed drives, "
            "6-pulse with a DC-link choke (assumed topology)",
        ),
        (
            "auxiliary",
            "Auxiliary load",
            share * overhead,
            "linear",
            f"auxiliary share of the {basis}; declared linear (assumed)",
        ),
    )
    return [
        {
            "unit": uid,
            "label": label,
            "rated_mva": mw / TEMPLATE_PF,
            "harmonic_source": topo,
            "harmonic_spectrum": None,
            "post_filter": False,
            "assumed": ["power_factor"],
            "source": f"{why}; {_PF_SOURCE}",
        }
        for uid, label, mw, topo, why in rows
        if mw > 0
    ]


def _units_frame(emissions: Sequence[Mapping]) -> pd.DataFrame:
    _need(len(emissions) > 0, "the emission set is empty")
    rows = []
    for e in emissions:
        _need(isinstance(e, Mapping), "an emission row must be an object")
        name = e.get("unit")
        _need(
            isinstance(name, str) and name.strip() != "",
            "an emission row needs a unit name",
        )
        _need(
            isinstance(e.get("source"), str) and e["source"].strip() != "",
            f"emission {name}: a row says where its values come from (source)",
        )
        rows.append(
            {
                "unit": name,
                "poc": POC,
                "rated_mva": e.get("rated_mva"),
                "harmonic_source": e.get("harmonic_source") or "",
                "harmonic_spectrum": e.get("harmonic_spectrum"),
                "post_filter": bool(e.get("post_filter", False)),
            }
        )
    return pd.DataFrame(rows)


# ── flicker from the sub-second windows ──────────────────────────────────────


def _intervals(
    window, i: int, k: float, hysteresis_mw: float
) -> tuple[list[dict], str | None]:
    """One issue-06 window cut into whole 10-min intervals (``flicker.T_P_S``):
    per interval its largest step (MW and voltage-form MVA), its equivalent
    rate (``flicker.equivalent_rate``; 0 with no change, so Pst 0) and its
    counted changes. The changes come from one pass over the whole window and
    belong to the interval they end in. A window shorter than one interval gives
    none and a reason;
    it is never scaled up. A tail shorter than an interval is left out with a
    reason too, so it blocks a pass (it may hold the worst step)."""
    fl = _gridspine()[1]

    dt = float(window.resolution_s)
    p = window.facility_mw
    per = int(round(fl.T_P_S / dt))
    n = len(p) // per
    name = f"window {i} ({window.event} at {window.snapshot})"
    if n == 0:
        return (
            [],
            f"{name}: {len(p) * dt:g} s, shorter than one {fl.T_P_S:g} s interval",
        )
    tail = (len(p) - n * per) * dt
    # One pass over the whole window, so a step on an interval boundary or a ramp
    # across one is one whole change; each change belongs to the interval it ends in.
    by_interval: list[list[float]] = [[] for _ in range(n + 1)]
    for t, dp in fl.voltage_changes(p, dt, hysteresis_mw):
        by_interval[min(int(round(t / dt)) // per, n)].append(abs(dp))
    out = []
    for j in range(n):
        steps = by_interval[j]
        step = max(steps, default=0.0)
        out.append(
            {
                "unit": f"{name} #{j + 1}",
                "window": name,
                "interval": j + 1,
                "step_mw": step,
                "step_mva": k * step,
                "changes": len(steps),
                "counted_per_min": 60.0 * len(steps) / fl.T_P_S,
                "changes_per_min": fl.equivalent_rate(steps, step, fl.T_P_S)
                if steps
                else 0.0,
            }
        )
    if tail > 0:
        return (
            out,
            f"{name}: its last {tail:g} s, shorter than one {fl.T_P_S:g} s interval",
        )
    return out, None


def _flicker(
    windows: Iterable, sk: float, xr: float | None, tan_phi: float, limits
) -> dict:
    """Pst per 10-min interval of every window through the flicker screen (one
    unit per interval, each judged alone), the worst interval, Plt per window as
    the cubic mean of its interval Pst, and the intervals the analytic method
    does not cover. ``xr`` None (not supplied) takes the X/R-free bound."""
    fl = _gridspine()[1]

    # Voltage form of a change dP with dQ = tan φ · dP (flicker_inputs); without a
    # supplied X/R its maximum over every X/R, sqrt(1 + tan² φ), so an assumed X/R
    # never makes a pass (review-gk AS11B-RVC-1).
    k = (
        fi.voltage_form_mva(1.0, tan_phi, xr)
        if xr is not None
        else math.hypot(1.0, tan_phi)
    )
    band = HYSTERESIS_D_PCT / 100.0 * sk / k
    units, short = [], []
    for i, w in enumerate(windows, start=1):
        found, why = _intervals(w, i, k, band)
        units += found
        if why:
            short.append((i, why))
    if not units:
        return {"units": [], "short": short, "outside": [], "worst": None, "plt": {}}
    frame = pd.DataFrame([{"poc": POC, **u} for u in units])
    rows = fl.flicker_table(
        frame[["unit", "poc", "step_mva", "changes_per_min"]], {POC: sk}, limits
    ).units.to_dict("records")
    outside = []
    for u, r in zip(units, rows):
        u["pst"] = _none(r["pst"])
        u["d_pct"] = _none(r["d_pct"])
        if (
            u["changes"]
            and 60.0 / u["counted_per_min"] < fl.MIN_INTERVAL_S - fl.TOLERANCE
        ):
            u["pst"] = None
            u["note"] = (
                f"{u['changes']} changes in {fl.T_P_S:g} s, under {fl.MIN_INTERVAL_S:g} s "
                "apart: outside the analytic method"
            )
        elif u["pst"] is None:
            u["note"] = r["note"]
        if u["pst"] is None:
            outside.append(u)
    judged = [u for u in units if u["pst"] is not None]
    worst = max(judged, key=lambda u: (u["pst"], u["unit"]), default=None)
    pst_by_window: dict[str, list] = {}
    for u in units:
        pst_by_window.setdefault(u["window"], []).append(u["pst"])
    # Plt over 12 consecutive Pst: the event hour's intervals repeat over the 2 h.
    plt_by_window = {
        name: None
        if any(v is None for v in ps)
        else (sum(v**3 for v in ps) / len(ps)) ** (1 / 3)
        for name, ps in pst_by_window.items()
    }
    return {
        "units": units,
        "short": short,
        "outside": outside,
        "worst": worst,
        "plt": plt_by_window,
    }


# ── limits ───────────────────────────────────────────────────────────────────


def _cite(criterion: Mapping) -> str:
    return criterion.get("cite") or f"user choice: {criterion.get('note', '')}"


def _limits(basis: Mapping):
    """(record criteria for the load stage, profile harmonic, flicker and TDD
    readings, profile name)."""
    hm, fl, td, grid_codes = _gridspine()

    record = B.limits_for(STAGE, basis)
    profile = grid_codes.load_grid_code(B.PQ_PROFILE)
    hm_lim, _ = hm.limits_from_profile(profile)
    fl_lim, _ = fl.limits_from_profile(profile)
    standard, _ = td.standard_from_profile(profile)
    h_limits = hm.Limits(
        thd_pct=float(record["thd"]["value"]), orders_pct=hm_lim.orders_pct
    )
    f_limits = fl.Limits(pst=float(record["pst"]["value"]), plt=fl_lim.plt)
    return record, h_limits, f_limits, standard


# ── the check ────────────────────────────────────────────────────────────────


def _row(
    rid: str,
    label: str,
    value,
    limit,
    unit: str,
    source: str,
    blocked: bool,
    note: str = "",
) -> dict:
    """One limit row: ``fail`` above the limit; ``unknown`` without a value or
    limit, or when a unit without input blocks a pass; else ``pass``."""
    if value is None or limit is None:
        verdict, margin = "unknown", None
    else:
        margin = float(limit) - float(value)
        verdict = "fail" if margin < -1e-9 else ("unknown" if blocked else "pass")
    return {
        "id": rid,
        "label": label,
        "value": value,
        "limit": limit,
        "unit": unit,
        "margin": margin,
        "verdict": verdict,
        "source": source,
        "note": note,
    }


def _relative(row: Mapping) -> float:
    """The margin as a share of the limit; a zero limit gives -inf when
    exceeded and +inf when met."""
    limit = float(row["limit"])
    return row["margin"] / limit if limit else math.copysign(math.inf, row["margin"])


def _none(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else v


def _gap(key: str, label: str, why: str) -> dict:
    return {"key": f"pq:{key}", "stage": STAGE, "label": label, "why": why}


def _windows_digest(windows: Sequence) -> list[str]:
    """One sha256 per window over its resolution and facility MW samples."""
    out = []
    for w in windows:
        h = hashlib.sha256(repr(float(w.resolution_s)).encode())
        h.update(np.ascontiguousarray(w.facility_mw, dtype=float).tobytes())
        out.append(h.hexdigest())
    return out


def _fingerprint(
    record: Mapping,
    h_limits,
    f_limits,
    standard,
    poc: dict,
    emissions: Sequence[Mapping],
    windows: Sequence,
    tan_phi: float,
    law: str,
) -> str:
    """Every limit the check used (the record's and the profile's) and every
    input: the point of connection, the emission set with the demo spectra its
    topologies take, the windows' samples, tan φ and the summation law. A change
    to any of them marks the check stale."""
    hm = _gridspine()[0]
    from harness.guards import fingerprint

    topologies = sorted(
        {
            str(e.get("harmonic_source"))
            for e in emissions
            if e.get("harmonic_source") in hm.DEFAULT_SPECTRA
        }
    )

    return fingerprint(
        {
            "record": {
                cid: B.criterion_fingerprint(record[cid]) for cid in ("thd", "pst")
            },
            "profile": {
                "name": B.PQ_PROFILE,
                "orders_pct": {
                    str(h): v for h, v in (h_limits.orders_pct or {}).items()
                },
                "plt": f_limits.plt,
                "standard": standard,
            },
            "poc": poc,
            "hysteresis_d_pct": HYSTERESIS_D_PCT,
            "demo_spectra": {
                t: {str(h): v for h, v in hm.DEFAULT_SPECTRA[t].items()}
                for t in topologies
            },
            "windows": _windows_digest(windows),
            "tan_phi": tan_phi,
            "law": law,
            "emissions": [
                {
                    k: e.get(k)
                    for k in (
                        "unit",
                        "rated_mva",
                        "harmonic_source",
                        "harmonic_spectrum",
                        "post_filter",
                    )
                }
                for e in emissions
            ],
        }
    )


def check(
    emissions: Sequence[Mapping],
    windows: Iterable,
    basis: Mapping,
    poc: Mapping,
    tan_phi_swing: float = 0.0,
    law: str = "iec",
) -> dict:
    """Judge the emission set and the sub-second windows at the point of
    connection ``poc`` (``sk_mva``, ``vn_kv``, ``xr``, and ``i_l_mva`` with its
    ``i_l_source``; any may be missing) against the study basis ``basis``.

    The verdict is ``fail`` when any limit fails, else ``incomplete`` when any
    limit cannot be judged, else ``pass``; ``qualifier`` says when it rests on
    demo spectra. Returns the verdict, the ``worst`` judged limit (the smallest
    margin as a share of its limit), the limit ``rows``, the ``emissions``
    table, the ``flicker`` intervals, the ``data_gaps``, the criteria judged,
    the ``fingerprint`` of every limit and input, and the ledger."""
    hm, _, td, _ = _gridspine()

    _need(isinstance(poc, Mapping), "the point of connection must be an object")
    tan_phi = float(tan_phi_swing)
    _need(
        math.isfinite(tan_phi) and tan_phi >= 0,
        "tan phi of the swing must be 0 or more",
    )
    record, h_limits, f_limits, standard = _limits(basis)
    sk, vn = _positive(poc.get("sk_mva")), _positive(poc.get("vn_kv"))
    xr_given = _positive(poc.get("xr"))
    xr = xr_given if xr_given is not None else fi.DEFAULT_XR

    units = _units_frame(emissions)
    gaps: list[dict] = []
    if sk is None:
        gaps.append(
            _gap(
                "sk_mva",
                "Fault level at the connection point",
                "not supplied: no limit can be judged",
            )
        )
    if vn is None:
        gaps.append(
            _gap(
                "vn_kv",
                "Voltage at the point of connection",
                "not supplied: no IEEE 519 table applies",
            )
        )
    if xr_given is None:
        gaps.append(
            _gap(
                "xr",
                "X/R at the point of connection",
                f"not supplied: harmonics and current distortion do not use it; "
                f"flicker takes the X/R-free bound, and {fi.DEFAULT_XR:g} is shown "
                f"({fi.XR_ASSUMED})",
            )
        )

    # IEC 61000-3-6 summation exponents across units (harmonics.alpha, law "iec").
    study = hm.harmonic_table(units, {POC: sk}, h_limits, law)
    table, demo = [], []
    for rec, u in zip(emissions, study.units.to_dict("records")):
        table.append(
            {
                "unit": u["unit"],
                "label": rec.get("label", u["unit"]),
                "rated_mva": u["rated_mva"],
                "harmonic_source": u["harmonic_source"],
                "spectrum_source": u["spectrum_source"],
                "post_filter": u["post_filter"],
                "thd_pct": _none(u["thd_pct"]),
                "source": rec["source"],
            }
        )
        if u["spectrum_source"].startswith("demo default"):
            demo.append(u["unit"])
            gaps.append(
                _gap(
                    f"spectrum:{u['unit']}",
                    f"Harmonic spectrum of {u['unit']}",
                    f"not supplied: the {u['spectrum_source']} spectrum is used "
                    "(harmonics.DEFAULT_SPECTRA, a demo shape)",
                )
            )
        elif u["note"].startswith("no input"):
            gaps.append(
                _gap(
                    f"spectrum:{u['unit']}",
                    f"Emission input of {u['unit']}",
                    f"not supplied: {u['note']}",
                )
            )
        if "power_factor" in (rec.get("assumed") or ()):
            gaps.append(
                _gap(
                    f"power_factor:{u['unit']}",
                    f"Power factor of {u['unit']}",
                    _PF_SOURCE,
                )
            )
    hp = study.pocs.iloc[0].to_dict()
    h_blocked = bool(hp["no_input_units"])

    i_l = _positive(poc.get("i_l_mva"))
    if i_l is not None:
        i_l_source = str(poc.get("i_l_source") or "stated maximum demand")
    else:
        rated = [u["rated_mva"] for u in table]
        # A linear unit may leave its rating out, but then the sum would miss its current.
        unrated_linear = any(
            u["rated_mva"] is None and u["spectrum_source"] == hm.DECLARED_LINEAR
            for u in table
        )
        i_l = (
            None
            if unrated_linear
            else sum(float(r) for r in rated if r is not None) or None
        )
        i_l_source = "the emission set's rated MVA (no maximum demand stated)"
        gaps.append(
            _gap(
                "i_l",
                "Maximum demand at the point of connection (I_L)",
                f"not supplied: {i_l_source}",
            )
        )
    tp = (
        td.tdd_table(
            units,
            {POC: sk},
            {POC: i_l},
            {POC: vn},
            standard,
            law,
            (f"I_L: {i_l_source}",),
        )
        .iloc[0]
        .to_dict()
    )

    windows = list(windows)
    fk = None
    if not windows:
        gaps.append(
            _gap(
                "windows",
                "Sub-second load windows",
                "none supplied: flicker from fast load steps is not judged",
            )
        )
    elif sk is not None:
        fk = _flicker(windows, sk, xr_given, tan_phi, f_limits)
        gaps.append(
            _gap(
                "hysteresis",
                "Smallest voltage change counted",
                f"assumed: changes of {HYSTERESIS_D_PCT:g} % of nominal or less are "
                "noise (generic engineering)",
            )
        )
        for i, why in fk["short"]:
            gaps.append(
                _gap(
                    f"window:{i}",
                    "Sub-second window not judged in full",
                    f"{why}: not judged, never scaled up",
                )
            )
        if fk["outside"]:
            gaps.append(
                _gap(
                    "flicker_meter",
                    "Flicker-meter study of the load steps",
                    f"{len(fk['outside'])} interval(s) outside the analytic method "
                    "(e.g. " + fk["outside"][0]["note"] + "); a flicker-meter study "
                    "(IEC 61000-4-15) is needed",
                )
            )

    profile = _PROFILE_ONLY.format(name=B.PQ_PROFILE)
    rows = [
        _row(
            "thd",
            record["thd"]["label"],
            _none(hp["thd_pct"]),
            h_limits.thd_pct,
            "%",
            _cite(record["thd"]),
            h_blocked,
            hp["note"],
        ),
    ]
    if h_limits.orders_pct:
        rows.append(
            _row(
                "u_h",
                f"Worst harmonic voltage (order {_none(hp['worst_order'])})",
                _none(hp["worst_u_h_pct"]),
                _none(hp["worst_limit_pct"]),
                "%",
                profile,
                h_blocked,
                "above the limit at orders " + ", ".join(map(str, hp["failing_orders"]))
                if hp["failing_orders"]
                else "",
            )
        )
    t_blocked = bool(tp["no_input_units"])
    rows += [
        _row(
            "tdd",
            "Total demand distortion (IEEE 519-2014)",
            _none(tp["tdd_pct"]),
            _none(tp["tdd_limit_pct"]),
            "% of I_L",
            f"{profile}: {standard}",
            t_blocked,
            tp["note"],
        ),
        _row(
            "i_h",
            f"Worst harmonic current (order {_none(tp['worst_order'])})",
            _none(tp["worst_i_h_pct"]),
            _none(tp["worst_limit_pct"]),
            "% of I_L",
            f"{profile}: {standard}",
            t_blocked,
        ),
    ]
    f_blocked = fk is None or bool(fk["outside"]) or bool(fk["short"])
    worst_i = None if fk is None else fk["worst"]
    plts = [] if fk is None else [v for v in fk["plt"].values() if v is not None]
    rows.append(
        _row(
            "pst",
            record["pst"]["label"],
            None if worst_i is None else worst_i["pst"],
            f_limits.pst,
            "Pst",
            _cite(record["pst"]),
            f_blocked,
            "" if worst_i is None else f"worst 10-min interval: {worst_i['unit']}",
        )
    )
    if f_limits.plt is not None:
        # An unjudged interval is in fk["outside"], so f_blocked covers a window without a Plt.
        rows.append(
            _row(
                "plt",
                "Long-term flicker severity (cubic mean of 12 Pst, the event hour repeated)",
                max(plts, default=None),
                f_limits.plt,
                "Plt",
                profile,
                f_blocked,
            )
        )
    verdicts = {r["verdict"] for r in rows}
    verdict = (
        "fail"
        if "fail" in verdicts
        else ("incomplete" if "unknown" in verdicts else "pass")
    )
    judged = [r for r in rows if r["verdict"] in ("pass", "fail")]
    worst = min(judged, key=lambda r: (_relative(r), r["id"]), default=None)
    poc_used = {
        "sk_mva": sk,
        "vn_kv": vn,
        "xr": xr,
        "xr_assumed": xr_given is None,
        "i_l_mva": i_l,
        "i_l_source": i_l_source,
    }
    return {
        "verdict": verdict,
        "qualifier": "indicative (demo spectra)" if demo else None,
        "worst": None
        if worst is None
        else {k: worst[k] for k in ("id", "label", "value", "limit", "unit", "margin")},
        "rows": rows,
        "emissions": table,
        "flicker": fk,
        "data_gaps": gaps,
        "criteria_judged": {
            cid: B.criterion_fingerprint(record[cid]) for cid in ("thd", "pst")
        },
        "fingerprint": _fingerprint(
            record,
            h_limits,
            f_limits,
            standard,
            poc_used,
            emissions,
            windows,
            tan_phi,
            law,
        ),
        "poc": poc_used,
        "ledger": list(LEDGER),
    }
