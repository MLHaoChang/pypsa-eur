"""Loss carry-forward and the interest cap by hand: US, Netherlands, Germany (hybrid plant with 60 % debt)."""
import sys; sys.argv=["x"]
from tax_chk import *
D=[dict(kind="term_loan",gearing=.6,rate=.055,tenor_years=15,sculpting="annuity",dsra_months=0,upfront_fee=0,commitment_fee=0,grace_years=0)]
def cap(e,i,share,free=None,allow=0.):
    o=[];c=0.
    for x,y in zip(e,i):
        k=y+c
        if free is not None and k<free: o.append(k);c=0.;continue
        a=min(k,max(0,share*x,allow)); o.append(a); c=k-a
    return np.array(o)
def carry(b,rate,allow,lim,years):
    p=0.;o=[]
    for y,x in zip(years,b):
        if x<0: p-=x;o.append(0.);continue
        l=lim(int(y)); u=min(p,min(x,allow)+l*max(0,x-allow)); p-=u; o.append(rate(int(y),x-u))
    return np.array(o)
def c2(t,r,tx):
    e=r.tax.total_liability if r.tax else None
    if e is None: print(t,r.reasons);return
    print(f"{t:40s} tax by hand {tx.sum():15.2f} engine {e.sum():15.2f} max yearly diff {abs(tx-e).max():.4f}; interest {r.debt.interest.sum():.0f}")
def I(r):
    i=getattr(r.debt,"interest",None); return np.array(i)
r=run("eu_de","afa_20",hebesatz_pct=400.,tax_losses="carryforward",debt=D,acquisition_date="2029-01-01",financing_fee_tax="amortised"); print(r.sections,{k:v for k,v in r.reasons.items() if v})
if r.tax:
    Y=r.tl.years; i=I(r); e=r.cash["ebitda"]; d=dep(r,[.05]*20); di=cap(e,i,.3,3e6); kst={2028:.14,2029:.13,2030:.12,2031:.11}
    g=carry(e-d-di+.25*np.clip(di-2e5,0,None),lambda y,x:.14*x,1e6,lambda y:.6,Y); k=carry(e-d-di,lambda y,x:kst.get(y,.10)*1.055*x,1e6,lambda y:.7 if y<2028 else .6,Y); c2("Germany, losses carried",r,g+k)
r=run("eu_nl","slm_20",tax_losses="carryforward",debt=D,financing_fee_tax="amortised")
if r.tax: i=I(r); e=r.cash["ebitda"]; c2("Netherlands, losses carried",r,carry(e-dep(r,[.05]*20)-cap(e,i,.245,allow=1e6),lambda y,x:.19*min(x,2e5)+.258*max(x-2e5,0),1e6,lambda y:.5,r.tl.years))
r=run("us_federal","macrs_5",tax_losses="carryforward",debt=D,state_rate=.05,acquisition_date="2026-03-01",construction_start="2025-12-01",small_business_163j=False,financing_fee_tax="amortised")
if r.tax:
    i=I(r); e=r.cash["ebitda"]; di=cap(e,i,.3); s=carry(e-dep(r,M5)-di,lambda y,x:.05*x,0,lambda y:1.,r.tl.years); f=carry(e-dep(r,M5,bonus=1.)-di-s,lambda y,x:.21*x,0,lambda y:.8,r.tl.years); c2("US, losses carried",r,s+f)
