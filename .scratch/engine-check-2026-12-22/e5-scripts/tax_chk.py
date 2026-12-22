"""US, Canadian, Dutch and German tax by hand on the hybrid plant (battery power part bought again in 2039)."""
import pickle,copy,dataclasses,sys,numpy as np
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
T=sys.argv[1] if len(sys.argv)>1 else "eh_ipp_hybrid"
C=pickle.load(open(f"/tmp/e5/e5n/out/{T}.pkl","rb"))["case"]
cost={a.name:sum(p.overnight_cost or 0 for p in a.parts)*(1+C.inputs.contingency_share) for a in C.assets}; cost={k:v for k,v in cost.items() if v}
car={a.name:a.carrier for a in C.assets}; print(cost,{k:car[k] for k in cost})
def run(pack,cls,**kw):
    d=C.inputs.model_dump(); d.update({**dict(tax_pack_id=pack,state_rate=None,hebesatz_pct=None,tax_losses="offset_other_income",depreciation_class_by_asset={a.name:cls for a in C.assets}),**kw})
    c=dataclasses.replace(C,inputs=type(C.inputs).model_validate(d)); return run_case(c,load_pack(pack,as_of=c.inputs.financial_close))
def IDC(r):
    v=getattr(r.debt,"idc",0.) if r.debt is not None else 0.
    return float(np.sum(v)) if v is not None else 0.
def dep(r,first,again=None,red=0.,lag=0,bonus=0.):
    """first/again: shares of cost per year for the build and for what is bought again; the rest is written off in the last year."""
    n=len(r.tl.years); c0=C.cod.year-int(r.tl.years[0]); tot=sum(cost.values())+IDC(r); d=np.zeros(n); again=again or first; b=tot-(0 if lag else red)
    s=np.zeros(max(n,len(first))+2); s[:len(first)]=[b*(1-bonus)*f for f in first]; s[0]+=b*bonus
    if lag:
        rest=tot-s[:lag].sum(); left=rest-red
        if left>=0: s[lag:]*=left/rest
        else: s[lag:]=0; s[lag]=left
    for j,v in enumerate(s):
        if c0+j<n: d[c0+j]+=v
    for i,v in enumerate(r.op.replacement):
        for j,f in enumerate(again):
            if v and i+j<n: d[i+j]+=v*f*(1-bonus)
        if v: d[i]+=v*bonus
    d[-1]+=tot-red+r.op.replacement.sum()-d.sum(); return d
npv=lambda x: sum(v/(1+C.inputs.wacc_nominal)**i for i,v in enumerate(x))
def cmp(t,r,tax,extra=0.):
    if r.cash["project_post_tax"] is None: print(t,"NOT ESTABLISHED",{k:v for k,v in r.reasons.items() if v}); return
    g=r.cash["ebitda"]-r.op.capex-r.op.replacement-(r.op.stage_capex if r.op.stage_capex is not None else 0)-tax+extra; f=r.cash["project_post_tax"]
    print(f"{t:58s} NPV by hand {npv(g):15.2f} engine {npv(f):15.2f} engine-hand {npv(f)-npv(g):12.2f}")
M5=[.2,.32,.192,.1152,.1152,.0576]
def db(first,rate,n=100):
    o=[first]; u=1-first
    for _ in range(n): o.append(u*rate); u-=u*rate
    return o
if __name__=="__main__":
    eb=lambda r:r.cash["ebitda"]; tot=sum(cost.values()); idx=lambda r:C.cod.year-int(r.tl.years[0])
    inc=lambda k,**e:[{"kind":k,"eligibility":{},**e}]
    u=dict(state_rate=.05,acquisition_date="2026-03-01",construction_start="2025-12-01",pwa_met=True,small_business_163j=False)
    r=run("us_federal","macrs_5",**u); s=.05*(eb(r)-dep(r,M5)); f=.21*(eb(r)-s-dep(r,M5,bonus=1.)); cmp("US state 5 %, bonus 100 %",r,s+f)
    itc=.3*tot; r=run("us_federal","macrs_5",**u,incentives=inc("itc")); x=np.zeros(len(r.tl.years)); x[idx(r)]=itc
    s=.05*(eb(r)-dep(r,M5)); f=.21*(eb(r)-s-dep(r,M5,bonus=1.,red=itc/2)); cmp("US with a 30 % tax credit",r,s+f,x)
    r=run("eu_nl","slm_20"); d=dep(r,[.05]*20); b=eb(r)-d; cmp("Dutch, 20 years",r,np.where(b>0,.19*np.clip(b,0,2e5)+.258*np.clip(b-2e5,0,None),.258*b))
    ca=dict(state_rate=.115,acquisition_date="2026-06-01"); one=db(.75,.3); half=db(.15,.3)
    r=run("ca_federal","cca_43.1",**ca,financial_close="2028-01-01"); cmp("Canada 43.1, programme also for what is bought in 2039",r,.265*(eb(r)-dep(r,one,one))); cmp("  same, half-year rule for what is bought in 2039",r,.265*(eb(r)-dep(r,one,half)))
    itc=.3*tot; r=run("ca_federal","cca_43.1",**ca,pwa_met=True,incentives=inc("itc")); x=np.zeros(len(r.tl.years)); x[idx(r)]=itc; cmp("Canada with the 30 % credit, off the cost a year later",r,.265*(eb(r)-dep(r,one,one,red=itc,lag=1)),x)
    print([f for f in r.flags if "ca_" in f or "tax" in f or "vint" in f or "replac" in f])
    # Germany: degressive, bought in the window (to 2027-12-31); what is bought in 2039 is outside it
    def deg(rate,n):
        o=[];left=1.
        for j in range(n): v=max(left*rate,left/(n-j)); o.append(v); left-=v
        return o
    kst={2028:.14,2029:.13,2030:.12,2031:.11}; n=20; q=run("eu_de","db_0.15_20",hebesatz_pct=400.,acquisition_date="2027-10-01"); rt=np.array([.14+kst.get(int(y),.10)*1.055 for y in q.tl.years])
    cmp("Germany degressive, also for what is bought in 2039",q,rt*(eb(q)-dep(q,deg(.15,20)))); cmp("  same, straight line for what is bought in 2039",q,rt*(eb(q)-dep(q,deg(.15,20),[.05]*20)))
    print([f for f in q.flags if "degr" in f or "replac" in f or "written" in f])
