# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Chosen hours against every hour, from the drivers' own result files."""
import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent / "runs"
K = ["period", "hour"]


def rd(run, name):
    p = run / name
    try:
        return pd.read_csv(p)
    except (FileNotFoundError, pd.errors.EmptyDataError):
        return pd.DataFrame()


def nh(df):
    return len(df[K].drop_duplicates()) if len(df) else 0


def ext(df, col, how, by=None):
    d = df[pd.to_numeric(df[col], errors="coerce").notna()] if len(df) and col in df else df
    if not len(d):
        return None
    i = getattr(d[col].astype(float), "idx" + how)()
    r = d.loc[i]
    return f"{float(r[col]):.4g} @{int(r.period)}/{int(r.hour)}" + (f" {r[by]}" if by else "") + (f" {r['case']}" if "case" in d else "")


def facts(run):
    o = {}
    c = rd(run, "campus_compliance.csv")
    for _, r in c.iterrows():
        o["comply " + r.check] = f"{r.status_as_is}/{r.status_with_measures} {r.value:.5g} lim {r.limit:.5g} @{r.worst_period}/{r.worst_hour} {r.worst_case}"
    b, t, l, p = (rd(run, f"campus_lf_{x}.csv") for x in ("bus", "trafo", "line", "pcc"))
    o["lf not converged"] = int((~p.converged.astype(bool)).sum()) if len(p) else None
    o["lf vm min"], o["lf vm max"] = ext(b, "vm_pu", "min", "bus"), ext(b, "vm_pu", "max", "bus")
    o["lf trafo max"] = ext(t, "loading_pct", "max", "trafo")
    o["lf trafo >100% hours"] = nh(t[t.loading_pct > 100]) if len(t) else 0
    for _, r in rd(run, "campus_sizing_trafo.csv").iterrows():
        o["size trafo " + r.group] = f"req {r.required_unit_mva:.5g} rec {r.recommended_unit_mva} ok={r.adequate} util {r.utilisation:.4g} @{r.worst_period}/{r.worst_hour}"
    for _, r in rd(run, "campus_cable_rating.csv").iterrows():
        o["size cable " + r.cable] = " ".join(f"{k}={r[k]}" for k in ("design_i_ka", "design_case", "chosen_id", "flag"))
        lc = l[l.cable == r.cable]
        o["size cable " + r.cable] += f" >declared h {nh(lc[lc.i_ka > r.declared_i_ka])}"
    for _, r in rd(run, "campus_sizing_compensation.csv").iterrows():
        o[f"size comp {_}"] = " ".join(f"{k}={v:.5g}" if isinstance(v, float) else f"{k}={v}" for k, v in r.items())
    q = rd(run, "campus_reactive.csv")
    if len(q):
        o["reactive hours needing Q"] = nh(q[~q.compliant_without.astype(bool)])
        o["reactive q0 max"], o["reactive q0 min"] = ext(q, "q0_mvar", "max"), ext(q, "q0_mvar", "min")
        o["reactive comp max/min"] = f"{ext(q, 'q_comp_mvar', 'max')} / {ext(q, 'q_comp_mvar', 'min')}"
    f = rd(run, "campus_island_flow.csv")
    if len(f):
        o["isl not viable hours"] = nh(f[~f.viable.astype(bool)])
        o["isl gate fail hours"] = nh(f[~f.gate_ok.astype(bool)])
        o["isl gate problems"] = "; ".join(sorted({x.strip()[:60] for s in f.gate_problems.dropna() for x in str(s).split(";")}))[:400]
        fb, fr = rd(run, "campus_island_flow_bus.csv"), rd(run, "campus_island_flow_branch.csv")
        o["isl vm min"], o["isl vm max"] = ext(fb, "vm_pu", "min", "bus"), ext(fb, "vm_pu", "max", "bus")
        o["isl out of band hours"] = nh(fb[~fb.in_band.astype(bool)])
        o["isl branch max"] = ext(fr, "loading_pct", "max", "branch")
        o["isl branch >100 hours"] = nh(fr[fr.loading_pct > 100])
        o["isl df min/max"] = f"{ext(f, 'df_hz', 'min')} / {ext(f, 'df_hz', 'max')}"
        fu = rd(run, "campus_island_flow_units.csv")
        o["isl unit max"] = ext(fu, "loading_pct", "max", "unit_id")
        s = rd(run, "campus_island_sc.csv")
        for case, g in s.groupby("case"):
            o[f"isl Ik max {case}"] = ext(g, "ikss_max_ka", "max", "bus")
            o[f"isl Ik min {case}"] = ext(g, "ikss_min_ka", "min", "bus")
            o[f"isl Ik N-1 min {case}"] = ext(g, "ikss_min_n1_ka", "min", "bus")
        for nm, key in (("relays", "relay"), ("earth_relays", "e-relay")):
            r = rd(run, f"campus_island_{nm}.csv")
            for (case, v), g in (r.groupby(["case", "verdict"]) if len(r) else []):
                o[f"isl {key} {case} '{v}' pairs|hours"] = f"{len(g.drop_duplicates(['relay', 'fault_bus']))}|{nh(g)}"
        u = rd(run, "campus_island_sc_unbalanced.csv")
        for case, g in u.groupby("case"):
            o[f"isl Ik1 min {case}"] = ext(g, "ik1_min_ka", "min", "bus")
        e = rd(run, "campus_island_earth.csv")
        if len(e):
            for case, g in e.groupby("case"):
                lost = g[g.lost_on_islanding.astype(bool)]
                o[f"isl earth lost {case} buses|hours"] = f"{lost.bus.nunique()}|{nh(lost)}"
    br = rd(run, "e9_bridge.csv")
    if len(br):
        br = br.assign(m=br.e_mwh - br.energy_mwh) if "energy_mwh" in br else br
        for kind, g in br.groupby("kind"):
            bad = g[g.ok.astype(str) == "False"]
            o[f"bridge {kind} fail hours"] = f"{nh(bad)} of {nh(g)}"
            o[f"bridge {kind} worst"] = ext(g, "m", "min", "unit") if kind == "gfm" else ext(g, "autonomy_s", "min", "unit")
    pl = rd(run, "e9_planned.csv")
    if len(pl):
        o["planned infeasible hours"] = nh(pl[~pl.feasible.astype(bool)])
        o["planned ramp max"], o["planned shortfall max"] = ext(pl[pl.feasible.astype(bool)], "ramp_s", "max"), ext(pl, "shortfall_mw", "max")
    n1 = rd(run, "campus_planning.csv")
    if len(n1):
        bad = n1[n1.verdict == "fail"]
        o["N-1 failing contingencies|hours|hours screened"] = f"{bad.contingency_id.nunique()} {sorted(bad.contingency_id.unique())[:8]}|{nh(bad)}|{nh(n1)}"
        for c_, how in (("max_loading_pct", "max"), ("min_vm_pu", "min"), ("max_vm_pu", "max")):
            for c2 in [x for x in n1.columns if x.endswith(c_)]:
                o["N-1 " + c2] = ext(n1, c2, how, "contingency_id")
    v = rd(run, "campus_voltage_control.csv")
    for _, r in v.iterrows():
        o["vc " + str(r.iloc[0])] = " | ".join(str(x)[:110] for x in r.iloc[1:6])
    vl = rd(run, "campus_voltage_control_lf.csv")
    if len(vl):
        o["vc rows"] = len(vl)
        for c_ in vl.select_dtypes("bool").columns:
            o[f"vc {c_} False hours"] = nh(vl[~vl[c_]])
    iv = rd(run, "campus_investment.csv")
    if len(iv):
        for need, g in iv.groupby("need") if "need" in iv else []:
            o["invest " + need] = "; ".join(f"{a.status}:{a.library_id if 'library_id' in g else ''}x{a.units}" for a in g.itertuples())[:200]
        o["invest cost"] = str(rd(run, "campus_cost.csv").sum(numeric_only=True).round(0).to_dict())[:200]
        for _, r in rd(run, "campus_compliance_invested.csv").iterrows():
            o["invested " + r.check] = f"{r.status_with_measures} {r.value:.5g} lim {r.limit:.5g} @{r.worst_period}/{r.worst_hour} {r.worst_case}"
    return o


for tid in sys.argv[1:]:
    a, b = facts(HERE / tid / "chosen"), facts(HERE / tid / "all")
    n = [len(rd(HERE / tid / x, "campus_selected.csv")) for x in ("chosen", "all")]
    print(f"\n### {tid}: {n[0]} chosen of {n[1]} hours")
    for k in dict.fromkeys([*a, *b]):
        x, y = a.get(k), b.get(k)
        print(("  = " if x == y else "  * ") + f"{k}: {x}" + ("" if x == y else f"  ==> {y}"))
