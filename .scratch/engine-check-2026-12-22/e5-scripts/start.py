import pickle,numpy as np
o=pickle.load(open("/tmp/e5/e5n/out/mg_start.pkl","rb")); n=o["net"]; c=o.get("case"); print(o["ic"].get("status"),{k:o["ic"].get(k) for k in("error_code","error")}); w=n["w"].objective.values
T={l.key:l.amount for l in c.templates[0].lines}; CF={l.key:l.amount for l in c.counterfactual[0].lines} if c.counterfactual else {}
S=n["generators_t"]; tot=0; st=0; add=0
for g in("diesel_1","diesel_2","diesel_3"):
    p=S["p"][g].values; on=S["status"][g].values.round(); up=np.r_[0,np.clip(np.diff(on),0,None)]; su=S.get("start_up"); s=su[g].values if su is not None and g in su else up
    fuel=(p*w).sum()*260; a=(s*w).sum()*500; print(g,"case line",round(T.get("asset:opex:Generator:"+g,0)),"fuel by hand",round(fuel),"starts modelled",s.sum(),"case line - fuel",round(-T.get("asset:opex:Generator:"+g,0)-fuel,2),"weighted start cost",round(a)); tot+=fuel; add+=a
print("NPV shown",o["result"].metrics["project_post_tax_npv"]); print("CF",{k:round(v) for k,v in CF.items()})
G=n["generators"]; B=n["storage_units"]; cap=(B.capital_cost.fillna(0)*B.p_nom_opt*B.p_nom_extendable).sum()+(G.capital_cost.fillna(0)*G.p_nom_opt*G.p_nom_extendable).sum()
print("objective",n["objective"]+(n["obj_const"] or 0),"= running",tot,"+ weighted starts",add,"+ sized capital",cap,"-> residual",n["objective"]-tot-add-cap)
