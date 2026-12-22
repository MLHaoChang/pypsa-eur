import pickle,json,numpy as np
o=pickle.load(open("/tmp/e5/out/eh_datacenter.pkl","rb")); n=o["net"]; w=n["w"].objective.values; c=o["case"]
com=o["cfg"]["commercial"]; print({k:v for k,v in com.items() if v not in(None,[],{}) and k not in("import_tariff","value_flows")})
for i in (com.get("import_tariff") or {}).get("items",[]): print("ITEM",{k:v for k,v in i.items() if v is not None})
print("snap",n["snapshots"][0],n["snapshots"][-1],len(w),w[:2],w.sum())
for t,T in(("T",c.templates),("CF",c.counterfactual)):
    for l in T[0].lines:
        if l.source!="degradation" and abs(l.amount or 0)>1e-6: print(t,l.key,l.stream,round(l.amount,2),l.esc_class,l.degrades_with)
for k in n["links_t"]:
    if k in("p0","ic_import_price","ic_export_price","marginal_cost"): print(k,{a:(round(float((n["links_t"][k][a]*w).sum()),3),round(float(n["links_t"][k][a].max()),4)) for a in n["links_t"][k]})
print("links",n["links"][["bus0","bus1","p_nom_opt","efficiency","marginal_cost"]].to_string()); print("gens",{a:(round(float((n["generators_t"]["p"][a]*w).sum()),1),n["generators"].at[a,"marginal_cost"]) for a in n["generators_t"]["p"]}); print("loads",{a:round(float((n["loads_t"]["p"][a]*w).sum()),1) for a in n["loads_t"]["p"]})
