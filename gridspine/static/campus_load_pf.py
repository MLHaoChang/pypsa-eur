"""What the campus verdicts say at another load power factor (LOAD-PF-1).

A load nobody gave a power factor stands at an assumed one. Two more load
flows show how much rests on that, over the loads whose ``pf`` is still
``assumed`` and no others:

``lower``
    Every such load at a worse value: an IT load at 0.95, an electrolyser
    at 0.82 (one simulated 12-pulse thyristor design without filters), any
    other at 0.90 (a judgement, not a cited value). An electrolyser with an
    active front end has no lower value. A load whose project now says
    another kind than the template's in the file takes the project's. A load
    whose own reactive demand reaches a lower power factor than the file's,
    at part load or because the demand changed since the draft, takes the
    lowest of its hours (``ingest.load_pf.stated_demands``). The
    study's selected hours. Read from it: every row of the compliance table
    a load's Mvar can move, of the campus voltage the lower side and of the
    exchange at the connection what the site draws.
``unity``
    Every such load at 1.0, IT included. A load without its reactive draw no
    longer holds the voltage down. Hours: the selected ones picked for the
    largest export or renewable output, and the k hours of lowest
    consumption of each period. Read from it: the upper side of the campus
    voltage, and what the site feeds in at the connection.

Each is the study's own re-check (``campus_invest._study``): intact and every
N-1 transformer case, the same equipment, the reactive dispatch and the taps
solved again. Nothing is sized or bought from it, and the added hours never
enter the selection. An hour without a load flow solution turns a pass into
``unknown`` and is named; a fail in a solved hour stays one. A leading power factor is not checked.
"""
import copy
import math

import pandas as pd

from gridspine.ingest.campus import IT_LOAD, LOAD_KIND, build_campus
from gridspine.ingest.load_pf import PF_SAME
from gridspine.ranking.select import _top_k_spread
from gridspine.schema.contracts import ContractError
from gridspine.schema.sources import is_assumed
from gridspine.static.campus_compliance import READS, Q_TOL, _named, plant_not_checked, unsolved_cases, withdraw_unsolved
from gridspine.static.campus_flow import SizingCriteria
from gridspine.static.campus_invest import _compliance, _installed, _pcc_table, _study
from gridspine.static.campus_reactive import supplier_rating
from gridspine.templates.grid_codes import band_for

LOWER, UNITY = "lower", "unity"
#: The checks a leading demand left out of the campus file could turn from pass to fail.
LEADING_CHECKS = ("pcc_reactive", "pcc_q_band", "pcc_power_factor", "campus_voltage")
#: A power factor of this source stands on its own: the project's own demand does not vary it. Not yet ``datasheet``,
#: which the app also writes by itself for an edited value.
OWN = frozenset({"measured"})
#: One row per campus load whose project states a reactive demand: the file's number and the project's now.
DEMAND_TABLE = ("unit", "load", "pf", "source", "pf_project", "p_mw", "q_mvar", "pf_lowest", "q_leading_mvar")
IT_LOWER_PF, ELECTROLYSIS_LOWER_PF, LOWER_PF = 0.95, 0.82, 0.90
UNITY_REASONS = frozenset({"max_export_mw", "max_renewable_mw"})
#: Read by side, not as the table's row.
BY_SIDE = ("campus_voltage", "pcc_reactive")
#: Rows no load's power factor moves here: the grid voltage, which this load flow holds, and the fault current. A real
#: grid's voltage does move with a load's Mvar; the voltage stability study covers that. ``lower`` reads every other row.
UNMOVED = ("pcc_voltage", "switchgear")
#: Rows of a campus with switches only, which is refused here.
NOT_HERE = ("switch_loading",)
#: ``detail`` in words, and what it says as fields: how many cases of the check have no load flow solution and the
#: first of them; the Mvar a pass takes from the site's own units, which units and on what rating.
COLUMNS = ("case", "check", "side", "status", "value", "limit", "unit", "worst_period", "worst_hour", "worst_case",
           "source", "detail", "unsolved", "unsolved_period", "unsolved_hour", "unsolved_case", "own_mvar", "own_units",
           "own_rating")
#: ``project_kind`` only where the project now contradicts the file's ``load_kind``.
#: ``basis`` of ``pf_case``: "assumed" (engineering judgement), "simulated" (one simulated thyristor rectifier design)
#: or "stated" (the load's own demand).
LOAD_COLUMNS = ("case", "unit", "load_kind", "project_kind", "pf", "pf_case", "basis")


def _kind(unit):
    kind = unit.get(LOAD_KIND)
    return kind.get("value") if isinstance(kind, dict) else kind


def demand_table(spec, demands) -> pd.DataFrame:
    """``DEMAND_TABLE`` of the campus loads in ``demands`` (``ingest.load_pf.stated_demands``). A split load has a row
    per unit, each with the whole load's MW and Mvar."""
    rows = []
    for uid, u in spec["campus"]["units"].items():
        name = str(u.get("pypsa_name"))
        if u.get("kind") == "load" and name in demands.index:
            d = demands.loc[name]
            rows.append({"unit": str(uid), "load": name, "pf": u["pf"]["value"], "source": u["pf"]["source"],
                         "pf_project": d["pf"], **{k: d[k] for k in ("p_mw", "q_mvar", "pf_lowest", "q_leading_mvar")}})
    return pd.DataFrame(rows, columns=list(DEMAND_TABLE))


def leading_left_out(demands) -> list[dict]:
    """``{load, mvar}`` of every leading reactive demand the campus file leaves out: it has no way to say "leading"."""
    if demands is None:
        return []
    left = demands[demands["q_leading_mvar"] > 0].drop_duplicates("load")
    return [{"load": str(r.load), "mvar": float(r.q_leading_mvar)} for r in left.itertuples(index=False)]


def withhold_leading(table, demands, columns=("status_as_is", "status_with_measures")) -> pd.DataFrame:
    """``table`` with a pass of ``LEADING_CHECKS`` turned into ``unknown`` in ``columns`` while a leading demand is
    left out of the campus file, naming the loads and their Mvar in the detail. A fail stays a fail. The power factor's
    source does not matter: the file has no way to say "leading", so no number in it contradicts the demand."""
    left = leading_left_out(demands)
    if not left:
        return table
    out = table.copy()
    said = ", ".join(f"{d['load']} ({d['mvar']:.3g} Mvar)" for d in left)
    note = f"Not judged, because the campus file leaves out a leading reactive demand: {said}."
    for col in columns:
        hit = out["check"].isin(LEADING_CHECKS) & (out[col] == "pass")
        out.loc[hit, col] = "unknown"
        detail = "detail_with_measures" if col == "status_with_measures" and "detail_with_measures" in out else "detail"
        if detail in out:
            out.loc[hit, detail] = [d if note in str(d) else f"{d.rstrip('.')}. {note}" if isinstance(d, str) and d
                                    else note for d in out.loc[hit, detail]]
    return out


def lower_pf(unit, active_front_end=False, project_kind=None) -> float | None:
    """The worse power factor to try for one load, or None when it has none below its own. ``project_kind`` is the
    kind the project says now, where it contradicts the file's."""
    kind = project_kind or _kind(unit)
    if kind == "electrolysis":
        value = None if active_front_end else ELECTROLYSIS_LOWER_PF
    else:
        value = IT_LOWER_PF if kind == IT_LOAD else LOWER_PF
    return value if value is not None and value < float(unit["pf"]["value"]) else None


def with_load_pf(spec, case, active_front_ends=frozenset(), project_kinds=None, demands=None):
    """``(spec, loads)``: a copy of ``spec`` with the assumed loads at the ``case``'s power factor, and one row per load
    that moved. A load somebody gave a power factor stays. ``project_kinds``: ``{unit: kind}`` of the contradicted. ``demands`` (``DEMAND_TABLE``): at
    ``lower`` a load also takes the lowest power factor of its own stated demand (``basis`` "stated")."""
    if case not in (LOWER, UNITY):
        raise ContractError(f"unknown load power factor case {case!r}; allowed {[LOWER, UNITY]}")
    out, loads = copy.deepcopy(spec), []
    lowest = {} if demands is None else dict(zip(demands["unit"].astype(str), demands["pf_lowest"].astype(float)))
    for uid, u in out["campus"]["units"].items():
        pf = u.get("pf")
        if u.get("kind") != "load" or not isinstance(pf, dict) or pf.get("source") in OWN:
            continue
        value, basis = None, "assumed"
        now = (project_kinds or {}).get(str(uid))
        if is_assumed(pf.get("source")):
            value = 1.0 if case == UNITY else lower_pf(u, u.get("pypsa_name") in active_front_ends, now)
            basis = "simulated" if value == ELECTROLYSIS_LOWER_PF else "assumed"
        own = lowest.get(str(uid)) if case == LOWER else None
        if own is not None and own < min(float(pf["value"]), value or 1.0) - PF_SAME:
            value, basis = own, "stated"
        if value is None or value == float(pf["value"]):
            continue
        loads.append({"case": case, "unit": str(uid), "load_kind": _kind(u), "project_kind": now,
                      "pf": float(pf["value"]), "pf_case": value, "basis": basis})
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


def _row(case, check, side, status, value=math.nan, limit=math.nan, unit="", at=(None, None, None), source=None,
         detail=""):
    return {**dict.fromkeys(COLUMNS),
            **dict(zip(COLUMNS, (case, check, side, status, value, limit, unit, *at, source, detail))), "unsolved": 0}


def _with_unsolved(row, unsolved) -> dict:
    """``row`` with the cases its check has no load flow solution for."""
    cases = unsolved.of(row["check"])[0] if row["check"] in READS else ()
    if not cases:
        return row
    period, hour, name = cases[0]
    return {**row, "unsolved": len(cases), "unsolved_period": period, "unsolved_hour": hour, "unsolved_case": name}


def _judged(row, unsolved) -> dict:
    """``row`` after the hours without a solution (``campus_compliance.withdraw_unsolved``)."""
    r = withdraw_unsolved({"check": row["check"], "status_as_is": row["status"], "status_with_measures": row["status"],
                           "detail": row["detail"]}, unsolved)
    return {**row, "status": r["status_as_is"], "detail": r["detail"]}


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


def _own_mvar(study, sign) -> dict:
    """The Mvar the site's own units give in the hour this side needs them most, as the row's ``own_*``
    fields; empty where it needs none."""
    solved = study.q[study.q["converged"].astype(bool)]
    results = [study.reactive[(int(p), int(h))] for p, h in solved[["period", "hour"]].itertuples(index=False)]
    r = max(results, key=lambda x: sign * x.q_inverters_mvar)
    if sign * r.q_inverters_mvar < 0.05:
        return {}
    ids = [uid for uid, q in r.unit_q.items() if abs(q) > 1e-9]
    machines = [study.campus.units.at[uid, "kind"] == "genset" for uid in ids]
    who = "generators" if all(machines) else "inverters and generators" if any(machines) else "inverters"
    return {"own_mvar": round(sign * float(r.q_inverters_mvar), 1), "own_units": who,
            "own_rating": supplier_rating(study.campus, ids)}


def _exchange(case, study, req):
    """What the site draws (``lower``) or feeds in (``unity``) at the connection, in Mvar, after its own dispatch."""
    side, sign = ("drawing", 1.0) if case == LOWER else ("feeding", -1.0)
    solved = study.q[study.q["converged"].astype(bool)]
    if req.sized_for_demand(study.campus):
        # the limit is the one for demand sites: a generating plant gets no pass and no fail against it
        return _row(case, "pcc_reactive", side, "unknown", unit="Mvar", source="assumed",
                    detail=plant_not_checked(study.campus.site_class.text))
    if solved.empty:
        return _row(case, "pcc_reactive", side, "unknown", limit=float(req.q_limit_mvar), unit="Mvar", source=req.source)
    q = sign * solved["q_final_mvar"].astype(float)
    w = solved.loc[q.idxmax()]
    value = max(float(q.max()), 0.0)
    status = "fail" if value > req.q_limit_mvar + Q_TOL else "pass"
    own = _own_mvar(study, sign) if status == "pass" else {}
    detail = "with {own_mvar:.1f} Mvar from the site's {own_units} ({own_rating})".format(**own) if own else ""
    return {**_row(case, "pcc_reactive", side, status, value, float(req.q_limit_mvar), "Mvar",
                   (int(w["period"]), int(w["hour"]), "intact"), req.source, detail), **own}


def load_pf_cases(spec, hourly, metrics, selection, req, profile, criteria: SizingCriteria = SizingCriteria(), k=3,
                  pcc_tap_control="campus", active_front_ends=frozenset(), project_kinds=None,
                  demands=None) -> dict:
    """``{"checks", "loads"}`` (``COLUMNS``, ``LOAD_COLUMNS``) for the campus as ``spec`` has it, bought equipment
    included. A case that moves no load has no row in either."""
    checks, moved = [], []
    for case in (LOWER, UNITY):
        varied, loads = with_load_pf(spec, case, active_front_ends, project_kinds, demands)
        if not loads:
            continue
        moved += loads
        hours = (unity_hours(metrics, selection, k) if case == UNITY else
                 [(int(p), int(h)) for p, h in selection[["period", "hour"]].itertuples(index=False)])
        rows_of = {(p, h): hourly[(hourly["period"] == p) & (hourly["hour"] == h)] for p, h in hours}
        study = _study(build_campus(varied), hours, rows_of, _installed(hourly), req, criteria, recheck=True,
                       profile=profile, pcc_tap_control=pcc_tap_control)
        unsolved = unsolved_cases(study.q, _pcc_table(study))
        if all(not flows["intact"].converged for flows in study.flows.values()):
            # the table refuses a study without one solved hour: nothing is judged, and every check says so
            why = f"No load-flow solution in {_named(unsolved.cases)}."
            sides = zip(BY_SIDE, ("low", "drawing") if case == LOWER else ("high", "feeding"))
            rest = [c for c, reads in READS.items() if reads and c not in BY_SIDE + UNMOVED + NOT_HERE] if case == LOWER else []
            checks += [_with_unsolved(_row(case, c, s, "unknown", detail=why), unsolved) for c, s in [*sides, *((c, None) for c in rest)]]
            continue
        compliance = _compliance(study, req, profile)
        whole = compliance[~compliance["check"].isin(BY_SIDE + UNMOVED)] if case == LOWER else compliance.iloc[:0]
        checks += [_with_unsolved(_judged(r, unsolved), unsolved)
                   for r in (_voltage(case, study, compliance, profile), _exchange(case, study, req))]
        for r in whole.itertuples(index=False):
            if r.check == "cable_loading" and study.line.empty:
                continue                                # no cable, so nothing that could hold
            # as is: this study is of the equipment in place, and a larger size on offer is no pass
            checks.append(_with_unsolved(_row(case, r.check, None, r.status_as_is, r.value, r.limit, r.unit,
                                              (r.worst_period, r.worst_hour, r.worst_case), r.source, r.detail),
                                         unsolved))
    checks = withhold_leading(pd.DataFrame(checks, columns=list(COLUMNS)), demands, ("status",))
    return {"checks": checks,
            "loads": pd.DataFrame(moved, columns=list(LOAD_COLUMNS))}
