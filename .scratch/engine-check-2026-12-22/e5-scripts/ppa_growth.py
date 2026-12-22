"""Baseload and market-plus-premium contracts with their market part growing with the market (2 %), by hand and through the engine's own two-leg line."""
import pickle,dataclasses,numpy as np
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
P="/tmp/e5/e5n/out/"
for t,price,mw in(("ipp_base",{"ppa_wind":65.,"ppa_pv":50.},10.),("ipp_mpp",None,None)):
    o=pickle.load(open(P+t+".pkl","rb")); c,r=o["case"],o["result"]; T=c.templates[0]; w=c.inputs.wacc_nominal; extra=np.zeros(len(r.tl.years)); new=[]; hrs=o["net"]["w"].objective.sum()
    for l in T.lines:
        if not l.key.startswith("contract:"): new.append(l); continue
        pl=price[l.contract_id]*mw*hrs if price else 0.; ref=l.amount-pl
        for i,y in enumerate(r.tl.years):
            k=int(y)-2030
            if 0<=k<l.tenor_years: d=(1-.0)**k; deg=r.op.lines[l.key][i]/l.amount; extra[i]+=ref*(1.02**k-1)*deg
        new.append(dataclasses.replace(l,price=price[l.contract_id] if price else 1e-9,price_qty_mwh=mw*hrs if price else 1.))
    kst={2028:.14,2029:.13,2030:.12,2031:.11}; tx=np.array([.14+kst.get(int(y),.10)*1.055 for y in r.tl.years]); hand=r.metrics["project_post_tax_npv"]+sum(extra*(1-tx)/(1+w)**np.arange(len(extra)))
    c2=dataclasses.replace(c,templates=(dataclasses.replace(T,lines=type(T.lines)(new)),*c.templates[1:])); r2=run_case(c2,load_pack("eu_de",as_of=c.inputs.financial_close)); 
    print(t,"shown",round(r.metrics["project_post_tax_npv"]),round(r.metrics["project_post_tax_irr"],5),"| right by hand",round(hand),"| two-leg line in the engine",round(r2.metrics["project_post_tax_npv"]),round(r2.metrics["project_post_tax_irr"],5))
