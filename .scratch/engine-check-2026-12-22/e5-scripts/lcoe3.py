import pickle,numpy as np,dataclasses as D
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
for tid in("eh_datacenter","eh_microgrid"):
    o=pickle.load(open(f"/tmp/e5/e5n/out/{tid}.pkl","rb")); c,r=o["case"],o["result"]; F=c.inputs; n=o["net"]
    yrs=r.tl.years; N=len(yrs); op=yrs>=r.tl.cod_year; k=np.maximum(yrs-r.tl.cod_year,0); d=(1+F.cost_of_equity)**-np.arange(N)
    print("==",tid,"y0",r.tl.y0,"base",r.tl.base_year,"n",r.tl.analysis_years,"coe",F.cost_of_equity,"cur yr",F.currency_year,"esc",F.escalation)
    # year-1 fuel and energy straight from the dispatch
    w=n["w"].generators.values; P=n["generators_t"]["p"]; G=n["generators"]; mc=n["generators_t"].get("marginal_cost")
    own=[a for a in c.templates[0].energy_mwh]; tot=0;cost=0
    for g in own:
        e=(P[g].values*w).sum(); m=mc[g].values if mc is not None and g in mc else G.marginal_cost[g]; f=(P[g].values*w*m).sum(); tot+=e; cost+=f; print(f"  {g:14s} {e:10.1f} MWh  run cost {f:12.0f}  EUR/MWh {f/e if e>1 else 0:.1f}")
    print("  running cost only, all owned generation, year 1 money: EUR/MWh",cost/tot)
    dg={g:(1-(F.degradation_by_asset.get(g) or 0.))**k if not isinstance(F.degradation_by_asset.get(g),list) else None for g in own}
    esc=1.02**(yrs-r.tl.base_year)
    fuel=sum((P[g].values*w*(mc[g].values if mc is not None and g in mc else G.marginal_cost[g])).sum()*dg[g]*op*esc for g in own)
    en=sum((P[g].values*w).sum()*dg[g]*op for g in own)
    fom=-sum(l.amount for l in c.templates[0].lines if l.stream=="fom")*op*esc
    tax=r.cash["tax"]; inv=r.op.capex+r.op.replacement; term=r.op.terminal
    full=((inv+fuel+fom-term)*d).sum()/(en*d).sum(); wt=((inv+fuel+fom-term+tax)*d).sum()/(en*d).sum()
    print("  engine LCOE",r.metrics["lcoe_nominal_per_mwh"],"| all costs of that energy, before tax",full,"with the case's tax",wt,"| fuel only",(fuel*d).sum()/(en*d).sum(),"| invest+fom only",((inv+fom-term)*d).sum()/(en*d).sum())
    # metamorphic: same case, only the comparison site changes
    pack=load_pack(F.tax_pack_id,as_of=F.financial_close); r2=run_case(D.replace(c,counterfactual=()),pack); print("  engine LCOE, same plant, no comparison site:",r2.metrics["lcoe_nominal_per_mwh"])
