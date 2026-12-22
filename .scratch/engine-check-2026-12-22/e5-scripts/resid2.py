import pickle,numpy as np,pandas as pd
o=pickle.load(open("/tmp/e5/out/mg_start.pkl","rb")); n=o["net"]; w=n["w"].objective.values
print("objective",n["objective"],"constant",n["obj_const"]); tot=0
for c,nom in(("generators","p_nom"),("storage_units","p_nom"),("links","p_nom"),("stores","e_nom"),("lines","s_nom")):
    d=n[c]; t=n[c+"_t"]
    if d.empty: continue
    for a in d.index:
        r=d.loc[a]; cap=float((r.get("capital_cost") or 0)*r[nom+"_opt"]) ; ext=bool(r.get(nom+"_extendable",False)); mc=float(r.get("marginal_cost") or 0); pk="p0" if c in("links","lines") else "p"
        p=t[pk][a].values if pk in t and a in t[pk] else np.zeros(len(w)); mt=t.get("marginal_cost"); m=mt[a].values if mt is not None and a in mt else mc
        op=float((np.clip(p,0,None) *m*w).sum()) if c=="storage_units" else float((p*m*w).sum())
        extra={k:round(float(r[k]),4) for k in d.columns if any(s in k for s in("cost","fom","discount")) and isinstance(r[k],(int,float,np.floating)) and r[k]==r[k] and r[k] not in(0,)}
        if abs(cap)+abs(op)>1: print(c,a,"ext",ext,"capital",round(cap),"running",round(op),"opt",round(float(r[nom+"_opt"]),4),extra); tot+=op+(cap if ext else 0)
print("explained",tot,"residual",n["objective"]+(n["obj_const"] or 0)-tot); print({k:str(v)[:300] for k,v in n["meta"].items()})
print([k for k in o["cfg"] if o["cfg"][k]] )
g=n["generators_t"]["p"].sum(axis=1); print("w",w[0],"MWh gen",(g*w).sum(),"load",(n["loads_t"].get("p",n["loads_t"].get("p_set")).sum(axis=1)*w).sum(),"bess",(n["storage_units_t"]["p"].sum(axis=1)*w).sum())
print(n["generators_t"].keys()); print({c:round((n["generators_t"]["p"][c]*w).sum()) for c in n["generators_t"]["p"]}); print(n["generators_t"]["status"].describe().loc[["mean","min","max"]])
b=pickle.load(open("/tmp/e5/out/eh_microgrid.pkl","rb"))["net"]; print({c:round((b["generators_t"]["p"][c]*w).sum()) for c in b["generators_t"]["p"]}, (b["storage_units_t"]["p"].sum(axis=1)*w).sum(),(b["loads_t"]["p"].sum(axis=1)*w).sum()); print(o["status"]); print(o["ic"].get("status"),o["result"].flags)
