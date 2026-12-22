import pickle,dataclasses as D,numpy as np
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
o=pickle.load(open("/tmp/e5/e5n/out/eh_ipp_hybrid.pkl","rb")); c=o["case"]
c=D.replace(c,inputs=c.inputs.model_copy(update={"solve_ppa":None})); pack=load_pack("eu_de",as_of=c.inputs.financial_close)
def show(nm,c):
    r=run_case(c,pack); m=r.metrics; print(f"{nm:44s} NPV {m['project_post_tax_npv']:14.2f} IRR {m['project_post_tax_irr']:.5f} LCOE {m['lcoe_nominal_per_mwh']:.4f}"); return r
show("as shipped",c)
def mapl(c,f): return D.replace(c,templates=tuple(D.replace(t,lines=tuple(x for l in t.lines for x in f(l))) for t in c.templates))
c0=mapl(c,lambda l:[D.replace(l,tenor_years=None) if l.stream=="ppa_settlement" else l]); r0=show("no tenor, financial settlement (one line)",c0)
ref={}
for t in c0.templates:
    for l in t.lines:
        if l.stream=="ppa_settlement": ref[l.source_id if l.degrades_with is None else l.degrades_with]=l.amount-l.price_leg
def phys(l):
    if l.stream=="ppa_settlement": return [D.replace(l,amount=l.price_leg,price_qty_mwh=None)]
    if l.key.startswith("export_price:"): return [D.replace(l,amount=l.amount+ref[l.degrades_with])]
    return [l]
r1=show("no tenor, physical delivery, same cash",mapl(c0,phys)); print("cash identical:",np.abs(r0.cash["equity_post_tax"]-r1.cash["equity_post_tax"]).max())
def split(l):
    if l.stream=="ppa_settlement": return [D.replace(l,amount=l.price_leg,price_qty_mwh=None),D.replace(l,key=l.key+":ref",amount=l.amount-l.price_leg,price_qty_mwh=None,esc_class="export",contract_id=l.contract_id)]
    return [l]
r2=show("no tenor, two lines, same cash",mapl(c0,split)); print("cash identical:",np.abs(r0.cash["equity_post_tax"]-r2.cash["equity_post_tax"]).max())
for p in (45,55,65,75,85,100):
    show(f"wind PPA price {p}",mapl(c,lambda l:[D.replace(l,amount=l.amount+(p-65)*l.price_qty_mwh,price=float(p))] if l.key=="contract:ppa_wind:ppa_energy" else [l]))
show("no contracts at all",mapl(c,lambda l:[] if l.stream=="ppa_settlement" else [l]))
