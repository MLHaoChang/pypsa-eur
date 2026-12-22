"""What the campus verdicts say at another load power factor (LOAD-PF-1).

A load nobody gave a power factor stands at an assumed one. Two more load
flows show how much rests on that, over the loads whose ``pf`` is still
``assumed`` and no others:

``lower``
    Every such load at a worse value: an IT load at 0.95, an electrolyser
    at 0.82 (one simulated 12-pulse thyristor design without filters), any
    other at 0.90 (a judgement, not a cited value). An electrolyser with an
    active front end has no lower value. The study's selected hours. Read
    from it: transformer and cable loading, the lower side of the campus
    voltage, and what the site draws at the connection.
``unity``
    Every such load at 1.0, IT included. A load without its reactive draw no
    longer holds the voltage down. Hours: the selected ones picked for the
    largest export or renewable output, and the k hours of lowest
    consumption of each period. Read from it: the upper side of the campus
    voltage, and what the site feeds in at the connection.

Each is the study's own re-check (``campus_invest._study``): intact and every
N-1 transformer case, the same equipment, the reactive dispatch and the taps
solved again. Nothing is sized or bought from it, and the added hours never
enter the selection. An hour without a load flow solution is ``no_solution``,
neither a fail nor a pass. A leading power factor is not checked.
"""
import copy
import math

import pandas as pd

from gridspine.ingest.campus import IT_LOAD, LOAD_KIND, build_campus
from gridspine.ranking.select import _top_k_spread
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_compliance import Q_TOL
from gridspine.static.campus_flow import SizingCriteria
from gridspine.static.campus_invest import _compliance, _installed, _study
from gridspine.templates.grid_codes import band_for

LOWER, UNITY = "lower", "unity"
IT_LOWER_PF, ELECTROLYSIS_LOWER_PF, LOWER_PF = 0.95, 0.82, 0.90
UNITY_REASONS = frozenset({"max_export_mw", "max_renewable_mw"})
#: The whole row of these checks is read at ``lower``; the voltage and the reactive exchange are read by side.
LOWER_CHECKS = ("transformer_loading", "cable_loading", "pcc_q_band", "pcc_power_factor")
COLUMNS = ("case", "check", "side", "status", "value", "limit", "unit", "worst_period", "worst_hour", "worst_case",
           "source")
LOAD_COLUMNS = ("case", "unit", "load_kind", "pf", "pf_case")


def _kind(unit):
    kind = unit.get(LOAD_KIND)
    return kind.get("value") if isinstance(kind, dict) else kind


def lower_pf(unit, active_front_end=False) -> float | None:
    """The worse power factor to try for one load, or None when it has none below its own."""
    kind = _kind(unit)
    if kind == "electrolysis":
        value = None if active_front_end else ELECTROLYSIS_LOWER_PF
    else:
        value = IT_LOWER_PF if kind == IT_LOAD else LOWER_PF
    return value if value is not None and value < float(unit["pf"]["value"]) else None


def with_load_pf(spec, case, active_front_ends=frozenset()):
    """``(spec, loads)``: a copy of ``spec`` with the assumed loads at the ``case``'s power factor, and one row per load
    that moved. A load somebody gave a power factor stays."""
    if case not in (LOWER, UNITY):
        raise ContractError(f"unknown load power factor case {case!r}; allowed {[LOWER, UNITY]}")
    out, loads = copy.deepcopy(spec), []
    for uid, u in out["campus"]["units"].items():
        pf = u.get("pf")
        if u.get("kind") != "load" or not isinstance(pf, dict) or pf.get("source") != "assumed":
            continue
        value = 1.0 if case == UNITY else lower_pf(u, u.get("pypsa_name") in active_front_ends)
        if value is None or value == float(pf["value"]):
            continue
        loads.append({"case": case, "unit": str(uid), "load_kind": _kind(u), "pf": float(pf["value"]),
                      "pf_case": value})
        pf["value"] = value
    return out, loads


def unity_hours(metrics, selection, k) -> list:
    """``[(period, hour)]`` of the unity case, from the run's metrics and selection."""
    hours = {(int(r.period), int(r.hour)) for r in selection.itertuples(index=False)
             if UNITY_REASONS & set(r.reasons)}
    for period, block in metrics.groupby("period"):
        low = (-block.set_index("hour")["consumption_mw"].astype(float)).sort_index()
        ranked = low.sort_values(ascending=False, kind="mergesort")
        hours |= {(int(period), int(h)) for h in _top_k_spread(ranked, int(k))}
    return sorted(hours)


def _row(case, check, side, status, value=math.nan, limit=math.nan, unit="", at=(None, None, None), source=None):
    return dict(zip(COLUMNS, (case, check, side, status, value, limit, unit, *at, source)))


def _voltage(case, study, compliance, profile):
    """The campus voltage on the side the case can break: low at ``lower``, high at ``unity``. Each bus against its own
    band, the worst by excursion, as ``campus_compliance`` reads it."""
    side, edge, sign = ("low", "v_min", -1.0) if case == LOWER else ("high", "v_max", 1.0)
    source = compliance.set_index("check").at["campus_voltage", "source"]
    net = study.campus.net
    pcc = int(net.ext_grid["bus"].iloc[0])
    limits = {str(b["name"]): float((profile.get("campus_voltage") or band_for(profile, float(b["vn_kv"])))[edge])
              for i, b in net.bus.iterrows() if i != pcc}
    inside = study.bus[study.bus["bus"].astype(str).isin(limits)]
    if inside.empty:                                    # no bus inside: nothing to check, never a pass
        return _row(case, "campus_voltage", side, "unknown", unit="pu", source=source)
    limit = inside["bus"].astype(str).map(limits)
    over = sign * (inside["vm_pu"].astype(float) - limit)
    w = inside.loc[over.idxmax()]
    return _row(case, "campus_voltage", side, "fail" if float(over.max()) > 1e-9 else "pass", float(w["vm_pu"]),
                float(limit[over.idxmax()]), "pu", (int(w["period"]), int(w["hour"]), str(w["case"])), source)


def _exchange(case, study, req):
    """What the site draws (``lower``) or feeds in (``unity``) at the connection, in Mvar, after its own dispatch."""
    side, sign = ("drawing", 1.0) if case == LOWER else ("feeding", -1.0)
    q = sign * study.q["q_final_mvar"].astype(float)
    w = study.q.loc[q.idxmax()]
    value = max(float(q.max()), 0.0)
    return _row(case, "pcc_reactive", side, "fail" if value > req.q_limit_mvar + Q_TOL else "pass", value,
                float(req.q_limit_mvar), "Mvar", (int(w["period"]), int(w["hour"]), "intact"), req.source)


def load_pf_cases(spec, hourly, metrics, selection, req, profile, criteria: SizingCriteria = SizingCriteria(), k=3,
                  pcc_tap_control="campus", active_front_ends=frozenset()) -> dict:
    """``{"checks", "loads"}`` (``COLUMNS``, ``LOAD_COLUMNS``) for the campus as ``spec`` has it, bought equipment
    included. A case that moves no load has no row in either."""
    checks, moved = [], []
    for case in (LOWER, UNITY):
        varied, loads = with_load_pf(spec, case, active_front_ends)
        if not loads:
            continue
        moved += loads
        hours = (unity_hours(metrics, selection, k) if case == UNITY else
                 [(int(p), int(h)) for p, h in selection[["period", "hour"]].itertuples(index=False)])
        rows_of = {(p, h): hourly[(hourly["period"] == p) & (hourly["hour"] == h)] for p, h in hours}
        study = _study(build_campus(varied), hours, rows_of, _installed(hourly), req, criteria, recheck=True,
                       profile=profile, pcc_tap_control=pcc_tap_control)
        names = [("campus_voltage", "low" if case == LOWER else "high"),
                 ("pcc_reactive", "drawing" if case == LOWER else "feeding")]
        if not study.converged:
            checks += [_row(case, c, s, "no_solution") for c, s in
                       names + ([(c, None) for c in LOWER_CHECKS] if case == LOWER else [])]
            continue
        compliance = _compliance(study, req, profile)
        checks += [_voltage(case, study, compliance, profile), _exchange(case, study, req)]
        if case == LOWER:
            for r in compliance[compliance["check"].isin(LOWER_CHECKS)].itertuples(index=False):
                if r.check == "cable_loading" and study.line.empty:
                    continue                            # no cable, so nothing that could hold
                # as is: this study is of the equipment in place, and a larger size on offer is no pass
                checks.append(_row(case, r.check, None, r.status_as_is, r.value, r.limit, r.unit,
                                   (r.worst_period, r.worst_hour, r.worst_case), r.source))
    return {"checks": pd.DataFrame(checks, columns=list(COLUMNS)),
            "loads": pd.DataFrame(moved, columns=list(LOAD_COLUMNS))}
