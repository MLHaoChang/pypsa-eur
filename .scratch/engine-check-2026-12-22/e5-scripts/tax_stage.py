"""Canadian class on later stages (eh_microgrid_staged: 2027, 2030, 2035), and loss carry-forward with an interest cap."""
import sys; sys.argv=["x","eh_microgrid_staged"]
import numpy as np
from tax_chk import *
r=run("ca_federal","cca_43.1",state_rate=.115,acquisition_date="2026-06-01",financial_close="2026-06-01")
print([(a,str(c),round(v)) for a,c,_,v in r.op.stage_items],{int(y):round(v) for y,v in zip(r.tl.years,r.op.replacement) if v})
def tax(share):
    n=len(r.tl.years); y0=int(r.tl.years[0]); d=np.zeros(n)
    def put(y,b):
        for j,f in enumerate(db(share(y),.3)):
            if y-y0+j<n: d[y-y0+j]+=b*f
    put(C.cod.year,r.op.capex.sum())
    for _,c,_,v in r.op.stage_items: put(c if isinstance(c,int) else c.year,v)
    for y,v in zip(r.tl.years,r.op.replacement):
        if v: put(int(y),v)
    d[-1]+=r.op.capex.sum()+r.op.stage_capex.sum()+r.op.replacement.sum()-d.sum(); return .265*(r.cash["ebitda"]-d)
cmp("every purchase at the first build's 100 %",r,tax(lambda y:1.)); cmp("each at its own year (100, 75, 55 %, half-year rule after)",r,tax(lambda y:1. if y<2030 else .75 if y<2032 else .55 if y<2034 else .15))
print([f for f in r.flags if "stag" in f or "ca_" in f or "tax" in f])
