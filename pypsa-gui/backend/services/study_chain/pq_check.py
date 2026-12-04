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
  sub-second windows (``services.dc_hires_load``) as one equivalent unit whose
  Pst is the analytic method's sum over the window's unequal changes.

The THD and Pst limits are read from the study-basis record
(``basis.limits_for("load", ...)``). The record holds no per-order harmonic,
Plt or current-distortion limit, so those come from the record's power-quality
grid-code profile (``basis.PQ_PROFILE``) through the screens' own readers, and
each such row says so. Filter design is out of scope: a spectrum is judged as
supplied. Pure: nothing is written.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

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

_PF_SOURCE = f"assumed: power factor {TEMPLATE_PF:g}, rated MVA = MW / PF (generic engineering)"
_PROFILE_ONLY = "grid-code profile {name}, not in the study basis"

LEDGER = (
    "the template spectra are the harmonic screen's demo shapes per topology, not a vendor's; "
    "a supplied spectrum replaces them",
    "the UPS rectifiers carry the IT power supplies; a double-conversion UPS isolates the "
    "supplies' own harmonics from the grid (assumed topology)",
    "I_L is the DC load's rated MVA, not IEEE 519's average of monthly maximum demands",
    "every voltage change of the sub-second window is a rectangular step (F = 1), and the "
    "window's unequal changes sum by the analytic method into one equivalent unit",
    f"changes of {HYSTERESIS_D_PCT:g} % of nominal voltage or less are noise, not counted (assumed)",
    "no smoothing battery or dynamic reactive support is credited (conservative)",
    "filter design is out of scope: a spectrum is judged as supplied",
)


class PqCheckError(ValueError):
    """An emission set or point of connection the check cannot read."""


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise PqCheckError(message)


def _positive(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


# ── the emission set ─────────────────────────────────────────────────────────


def template_emission_set(spec, aux_share: float) -> list[dict]:
    """The DC load's default emission set from its load spec
    (``DataCentreLoadSpec``) and the hires settings' ``aux_share``. The UPS
    rectifiers carry the largest phase's IT MW and the UPS and distribution
    losses; the non-IT overhead at design PUE is cooling drives (1 -
    ``aux_share``) and auxiliary load (``aux_share``), as ``dc_hires_load``
    splits it. Every row carries its source."""
    it_mw = max(p.it_mw for p in spec.phases)
    overhead = (spec.pue_at_design - 1.0) * it_mw
    share = float(aux_share)
    _need(math.isfinite(share) and 0.0 <= share <= 1.0, "the auxiliary share must be in [0, 1]")
    ups_mw = it_mw * (1.0 + spec.ups_distribution_loss_share)
    rows = (
        ("ups_rectifiers", "UPS rectifiers (IT power supplies)", ups_mw, "active-front-end",
         "largest phase IT MW with UPS and distribution losses; double-conversion UPS with an "
         "active front end (assumed topology)"),
        ("cooling_drives", "Cooling drives", (1.0 - share) * overhead, "6-pulse",
         "non-IT overhead at design PUE less the auxiliary share; variable-speed drives, "
         "6-pulse with a DC-link choke (assumed topology)"),
        ("auxiliary", "Auxiliary load", share * overhead, "linear",
         "auxiliary share of the non-IT overhead at design PUE; declared linear (assumed)"),
    )
    return [
        {"unit": uid, "label": label, "rated_mva": mw / TEMPLATE_PF, "harmonic_source": topo,
         "harmonic_spectrum": None, "post_filter": False,
         "source": f"{why}; {_PF_SOURCE}"}
        for uid, label, mw, topo, why in rows
        if mw > 0
    ]


def _units_frame(emissions: Sequence[Mapping]) -> pd.DataFrame:
    _need(len(emissions) > 0, "the emission set is empty")
    rows = []
    for e in emissions:
        _need(isinstance(e, Mapping), "an emission row must be an object")
        name = e.get("unit")
        _need(isinstance(name, str) and name.strip() != "", "an emission row needs a unit name")
        _need(isinstance(e.get("source"), str) and e["source"].strip() != "",
              f"emission {name}: a row says where its values come from (source)")
        rows.append({"unit": name, "poc": POC, "rated_mva": e.get("rated_mva"),
                     "harmonic_source": e.get("harmonic_source") or "",
                     "harmonic_spectrum": e.get("harmonic_spectrum"),
                     "post_filter": bool(e.get("post_filter", False))})
    return pd.DataFrame(rows)


# ── flicker from the sub-second windows ──────────────────────────────────────


def window_steps(window, k: float, hysteresis_mw: float) -> dict:
    """One issue-06 window's changes over its focus window: the largest step
    (MW), the equivalent rate (``flicker.equivalent_rate``), the counted rate
    and the score that orders windows by Pst (``step^3.2 · rate``)."""
    from gridspine.static import flicker as fl

    dt = float(window.resolution_s)
    p = window.facility_mw
    start, end = window.focus_s
    i0, i1 = max(0, int(round(start / dt))), min(len(p), int(round(end / dt)))
    _need(i1 - i0 >= 2, f"window {window.event}: its focus window holds fewer than two samples")
    seconds = (i1 - i0) * dt
    changes = fl.voltage_changes(p[i0:i1], dt, hysteresis_mw)
    steps = [abs(dp) for _, dp in changes]
    step = max(steps, default=0.0)
    rate = fl.equivalent_rate(steps, step, seconds) if step > 0 else 0.0
    return {"snapshot": str(window.snapshot), "event": window.event, "seconds": seconds,
            "step_mw": step, "step_mva": k * step, "changes": len(steps),
            "counted_per_min": 60.0 * len(steps) / seconds, "changes_per_min": rate,
            "score": step ** fl.EXPONENT * rate}


def _flicker_unit(windows: Iterable, sk: float | None, xr: float, tan_phi: float) -> dict | None:
    """The worst window as the flicker screen's unit, or None without windows."""
    # Voltage form of a change dP with dQ = tan φ · dP (flicker_inputs).
    k = fi.voltage_form_mva(1.0, tan_phi, xr)
    band = HYSTERESIS_D_PCT / 100.0 * sk / k if sk is not None else 0.0
    found = [window_steps(w, k, band) for w in windows]
    if not found:
        return None
    return max(found, key=lambda s: (s["score"], s["snapshot"]))


# ── limits ───────────────────────────────────────────────────────────────────


def _cite(criterion: Mapping) -> str:
    return criterion.get("cite") or f"user choice: {criterion.get('note', '')}"


def _limits(basis: Mapping):
    """(record criteria for the load stage, profile harmonic, flicker and TDD
    readings, profile name)."""
    from gridspine.static import current_tdd as td
    from gridspine.static import flicker as fl
    from gridspine.static import harmonics as hm
    from gridspine.templates import grid_codes

    record = B.limits_for(STAGE, basis)
    profile = grid_codes.load_grid_code(B.PQ_PROFILE)
    hm_lim, _ = hm.limits_from_profile(profile)
    fl_lim, _ = fl.limits_from_profile(profile)
    standard, _ = td.standard_from_profile(profile)
    h_limits = hm.Limits(thd_pct=float(record["thd"]["value"]), orders_pct=hm_lim.orders_pct)
    f_limits = fl.Limits(pst=float(record["pst"]["value"]), plt=fl_lim.plt)
    return record, h_limits, f_limits, standard


# ── the check ────────────────────────────────────────────────────────────────


def _row(rid: str, label: str, value, limit, unit: str, source: str, blocked: bool,
         note: str = "") -> dict:
    """One limit row: ``fail`` above the limit; ``unknown`` without a value or
    limit, or when a unit without input blocks a pass; else ``pass``."""
    if value is None or limit is None:
        verdict, margin = "unknown", None
    else:
        margin = float(limit) - float(value)
        verdict = "fail" if margin < -1e-9 else ("unknown" if blocked else "pass")
    return {"id": rid, "label": label, "value": value, "limit": limit, "unit": unit,
            "margin": margin, "verdict": verdict, "source": source, "note": note}


def _none(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else v


def _gap(key: str, label: str, why: str) -> dict:
    return {"key": f"pq:{key}", "stage": STAGE, "label": label, "why": why}


def check(emissions: Sequence[Mapping], windows: Iterable, basis: Mapping, poc: Mapping,
          tan_phi_swing: float = 0.0, law: str = "iec") -> dict:
    """Judge the emission set and the sub-second windows at the point of
    connection ``poc`` (``sk_mva``, ``vn_kv``, ``xr``; any may be missing)
    against the study basis ``basis``. Returns the overall ``verdict``, the
    ``worst`` limit (the smallest margin as a share of its limit), the limit
    ``rows``, the ``emissions`` table, the flicker ``unit``, the ``data_gaps``,
    the criteria judged with their fingerprints, and the ledger."""
    from gridspine.static import current_tdd as td
    from gridspine.static import flicker as fl
    from gridspine.static import harmonics as hm

    _need(isinstance(poc, Mapping), "the point of connection must be an object")
    tan_phi = float(tan_phi_swing)
    _need(math.isfinite(tan_phi) and tan_phi >= 0, "tan phi of the swing must be 0 or more")
    record, h_limits, f_limits, standard = _limits(basis)
    sk, vn = _positive(poc.get("sk_mva")), _positive(poc.get("vn_kv"))
    xr_given = _positive(poc.get("xr"))
    xr = xr_given if xr_given is not None else fi.DEFAULT_XR

    units = _units_frame(emissions)
    gaps: list[dict] = []
    if sk is None:
        gaps.append(_gap("sk_mva", "Short-circuit level at the point of connection",
                         "not supplied: no limit can be judged"))
    if vn is None:
        gaps.append(_gap("vn_kv", "Voltage at the point of connection",
                         "not supplied: no IEEE 519 table applies"))
    if xr_given is None:
        gaps.append(_gap("xr", "X/R at the point of connection", fi.XR_ASSUMED))

    study = hm.harmonic_table(units, {POC: sk}, h_limits, law)
    table = []
    for rec, u in zip(emissions, study.units.to_dict("records")):
        table.append({"unit": u["unit"], "label": rec.get("label", u["unit"]),
                      "rated_mva": u["rated_mva"], "harmonic_source": u["harmonic_source"],
                      "spectrum_source": u["spectrum_source"], "post_filter": u["post_filter"],
                      "thd_pct": _none(u["thd_pct"]), "source": rec["source"]})
        if u["spectrum_source"].startswith("demo default"):
            gaps.append(_gap(f"spectrum:{u['unit']}", f"Harmonic spectrum of {u['unit']}",
                             f"not supplied: the {u['spectrum_source']} spectrum is used"))
        elif u["spectrum_source"] == "no harmonic_source and no spectrum" or u["rated_mva"] is None:
            gaps.append(_gap(f"spectrum:{u['unit']}", f"Emission input of {u['unit']}",
                             f"not supplied: {u['note']}"))
    hp = study.pocs.iloc[0].to_dict()
    h_blocked = bool(hp["no_input_units"])

    i_l = sum(float(u["rated_mva"]) for u in table if u["rated_mva"] is not None) or None
    tp = td.tdd_table(units, {POC: sk}, {POC: i_l}, {POC: vn}, standard, law).iloc[0].to_dict()

    funit = _flicker_unit(windows, sk, xr, tan_phi)
    outside = None
    if funit is None:
        gaps.append(_gap("windows", "Sub-second load windows (issue 06)",
                         "none supplied: flicker from fast load steps is not judged"))
        fp = None
    else:
        fp = fl.flicker_table(pd.DataFrame([{"unit": FLICKER_UNIT, "poc": POC,
                                             "step_mva": funit["step_mva"],
                                             "changes_per_min": funit["changes_per_min"]}]),
                              {POC: sk}, f_limits).pocs.iloc[0].to_dict()
        counted = funit["counted_per_min"]
        if sk is not None and counted > 0 and 60.0 / counted < fl.MIN_INTERVAL_S - fl.TOLERANCE:
            outside = (f"{funit['changes']} changes in {funit['seconds']:g} s, under "
                       f"{fl.MIN_INTERVAL_S:g} s apart: outside the analytic method")
        elif fp["outside_range_units"]:
            outside = fp["note"]
        if outside:
            gaps.append(_gap("flicker_meter", "Flicker-meter study of the load steps",
                             f"{outside}; a flicker-meter study (IEC 61000-4-15) is needed"))

    profile = _PROFILE_ONLY.format(name=B.PQ_PROFILE)
    rows = [
        _row("thd", record["thd"]["label"], _none(hp["thd_pct"]), h_limits.thd_pct, "%",
             _cite(record["thd"]), h_blocked),
    ]
    if h_limits.orders_pct:
        rows.append(_row("u_h", f"Worst harmonic voltage (order {_none(hp['worst_order'])})",
                         _none(hp["worst_u_h_pct"]), _none(hp["worst_limit_pct"]), "%",
                         profile, h_blocked,
                         "above the limit at orders " + ", ".join(map(str, hp["failing_orders"]))
                         if hp["failing_orders"] else ""))
    t_blocked = bool(tp["no_input_units"])
    rows += [
        _row("tdd", "Total demand distortion (IEEE 519-2014)", _none(tp["tdd_pct"]),
             _none(tp["tdd_limit_pct"]), "% of I_L", f"{profile}: {standard}", t_blocked,
             tp["note"]),
        _row("i_h", f"Worst harmonic current (order {_none(tp['worst_order'])})",
             _none(tp["worst_i_h_pct"]), _none(tp["worst_limit_pct"]), "% of I_L",
             f"{profile}: {standard}", t_blocked),
    ]
    f_value = None if fp is None or outside else _none(fp["pst"])
    rows += [
        _row("pst", record["pst"]["label"], f_value, f_limits.pst, "Pst", _cite(record["pst"]),
             False, outside or (fp["note"] if fp else "")),
        _row("plt", "Long-term flicker severity (Plt = Pst, steady pattern)", f_value,
             f_limits.plt, "Plt", profile, False),
    ]
    verdicts = {r["verdict"] for r in rows}
    verdict = "fail" if "fail" in verdicts else ("unknown" if "unknown" in verdicts else "pass")
    judged = [r for r in rows if r["margin"] is not None and r["limit"]]
    worst = min(judged, key=lambda r: (r["margin"] / r["limit"], r["id"]), default=None)
    return {
        "verdict": verdict,
        "worst": None if worst is None else {k: worst[k] for k in
                                             ("id", "label", "value", "limit", "unit", "margin")},
        "rows": rows,
        "emissions": table,
        "flicker_unit": funit,
        "data_gaps": gaps,
        "criteria_judged": {cid: B.criterion_fingerprint(record[cid]) for cid in ("thd", "pst")},
        "poc": {"sk_mva": sk, "vn_kv": vn, "xr": xr, "i_l_mva": i_l},
        "ledger": list(LEDGER),
    }
