"""LCOE of what the investment adds (BC-LCOE-1): owner's generation with and without it, and the new units on their own."""
import pickle,numpy as np
from services.finance.metrics import npv
for t in("eh_datacenter","eh_microgrid"):
    o=pickle.load(open(f"/tmp/e5/out/{t}.pkl","rb")); c,r,n=o["case"],o["result"],o["net"]; F=c.inputs; w=n["w"].generators.values; P=n["generators_t"]["p"]; Y=np.array(r.tl.years,int); q=F.cost_of_equity; d=(1+q)**-np.arange(len(Y)); op=Y>=r.tl.cod_year; esc=1.02**(Y-c.base_year)
    E=dict(c.templates[0].energy_mwh); run=lambda T:{l.source_id if False else l.key.split(":")[-1]:-l.amount for l in T.lines if l.stream=="vom"}; a,b=run(c.templates[0]),run(c.counterfactual[0]); mc=165. if "data" in t else 260.
    print("==",t,"with",{k:round(v) for k,v in E.items()},"fuel units with",{k:round(v/mc) for k,v in a.items()},"today",{k:round(v/mc) for k,v in b.items()},"new build",{x.name:round(x.overnight_cost) for x in c.assets if x.overnight_cost})
    print("   fuel units, MWh added (sun and wind not included):", round(sum(a.values())/mc-sum(b.values())/mc,1),"of",round(sum(E.values())))
    inv=r.op.capex+r.op.replacement-r.op.terminal; new=[x.name for x in c.assets if x.overnight_cost and x.name in E]
    if new:
        e=sum(E[g] for g in new)*op; fom=sum(-l.amount for l in c.templates[0].lines if l.stream=="fom" and l.key.split(":")[-1] in new)*op*esc; fuel=sum(a.get(g,0) for g in new)*op*esc
        print("   new units on their own",new,"MWh",e[-1],"before tax",((inv+fom+fuel)*d).sum()/(e*d).sum(),"fuel",(fuel*d).sum()/(e*d).sum(),"with case tax",((inv+fom+fuel+r.cash["tax"])*d).sum()/(e*d).sum())
