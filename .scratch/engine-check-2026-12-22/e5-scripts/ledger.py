"""Solve -> case -> report: counts and sums on both sides, name by name."""
import pickle,json,numpy as np
D="/tmp/e5/out/"
for t in("eh_ipp_hybrid","eh_datacenter","eh_microgrid","eh_microgrid_staged","eh_datacenter_staged","eh_h2_hub","eh_h2_hub_staged","eh_ammonia_staged"):
    o=pickle.load(open(D+t+".pkl","rb")); n,c,r=o["net"],o["case"],o["result"]; W=n["w"].objective; miss=[]; E={}
    G=n["generators_t"]["p"]
    multi=getattr(W.index,"nlevels",1)>1
    # energy per asset and period
    for T in c.templates:
        for a,e in T.energy_mwh.items():
            tab=G if a in G else n["storage_units_t"]["p"] if a in n["storage_units_t"].get("p",{}) else None
            if tab is None: miss.append(("energy not a generator",a)); continue
            sel=tab.index.get_level_values(0)==T.first_year if multi else slice(None)
            h=float((tab[a].clip(lower=0)[sel]*W[sel]).sum()); E[T.first_year,a]=(e,h)
    bad={k:v for k,v in E.items() if v[0] is None or abs(v[0]-v[1])>1e-6*max(1,v[1])}
    # built sizes against priced assets
    built={}
    for comp,nom in(("generators","p_nom"),("storage_units","p_nom"),("links","p_nom"),("stores","e_nom"),("lines","s_nom")):
        d=n[comp]
        if d.empty or nom+"_extendable" not in d: continue
        x=d[d[nom+"_extendable"].astype(bool)]; built.update({a:float(v) for a,v in x[nom+"_opt"].items()})
    A={a.name:a.overnight_cost for a in c.assets}
    noprice=[a for a,v in built.items() if v>1e-6 and not A.get(a)]; ghost=[a for a,v in A.items() if v and a not in built]
    rep=o["report"].get("report",o["report"]); cl=rep.get("cashflow_lines") or rep.get("cashflows") or []; 
    keys={l["source_id"] if isinstance(l,dict) and "source_id" in l else None for l in cl}
    print(f"{t:21s} energy entries {len(E)} differing {len(bad)} {list(bad.items())[:3]} | built {sum(v>1e-6 for v in built.values())} of {len(built)} | built without price {noprice} | priced, not built here {ghost} | odd {miss[:3]} | capex sum case {sum(v or 0 for v in A.values()):.0f}, engine lines {len(r.op.lines)}, unknown lines {[k for k,v in r.op.lines.items() if v is None]} report keys {[k for k in rep if 'cash' in k]}")
