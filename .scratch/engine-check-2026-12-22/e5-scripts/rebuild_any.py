"""Cash of a case rebuilt year by year from its year-1 lines and typed inputs (no engine function called)."""
import pickle,sys,numpy as np
from scipy.optimize import brentq
CL={"energy_import":"tariff","energy_export":"export","energy_wholesale":"export","fom":"opex","vom":"opex","demand_charge":"tariff","network_capacity":"tariff","network_energy":"tariff","tax":"tariff","certificates":"tariff","fuel":"fuel","lost_production":"fuel","retail_fixed":"tariff"}
pva=lambda m,q:(1-(1+q)**-m)/q
def go(name):
    o=pickle.load(open(f"/tmp/e5/out/{name}.pkl","rb")); c,r=o["case"],o["result"]; F=o["cfg"]["finance"]; base=c.base_year; y0=int(F["financial_close"][:4]); cod=c.cod.year; A=F["analysis_years"]; end=cod+A
    yrs=np.arange(y0,end); N=len(yrs); esc=F["escalation"]; X=lambda k,y:(1+esc[k])**(y-base)
    acod={a.name:(c.asset_cod.get(a.name).year if c.asset_cod.get(a.name) else cod) for a in c.assets}
    def fac(g,y):
        if g is None: return 1.
        d=F["degradation_by_asset"].get(g,None); k=y-acod.get(g,cod)
        if k<0: return 0.
        if isinstance(d,list):
            f=1.
            for j in range(k): f*=1-d[min(j,len(d)-1)]
            return f
        return (1-d)**k
    def net(ts):
        out=np.zeros(N)
        for i,y in enumerate(yrs):
            if y<cod: continue
            t=max((t for t in ts if t.first_year<=y),key=lambda t:t.first_year,default=ts[0])
            for l in t.lines:
                if l.source=="degradation": continue
                assert l.price_leg is None; out[i]+=l.amount*(X(CL[l.stream],y) if l.stream in CL else (1+l.indexation)**(y-(l.money_year or base)))*fac(l.degrades_with,y)
        return out
    inc=net(c.templates)-(net(c.counterfactual) if c.counterfactual else 0)
    cont=1+F["contingency_share"]; capex=np.zeros(N); repl=np.zeros(N); dep=np.zeros(N); term=0.; R=o["cfg"]["discount_rate"]
    cls=F["depreciation_class_by_asset"]; 
    def sl(b,a,y):
        L=int(cls[a].split("_")[1]); d=np.zeros(N)
        for j in range(L):
            if y-y0+j<N: d[y-y0+j]+=b/L
        d[-1]+=b-d.sum(); return d
    for a in c.assets:
        cost=sum(p.overnight_cost for p in a.parts); 
        if not cost: continue
        s=acod[a.name]
        if s==cod:
            for q,sh in enumerate(F["capex_phasing"]): capex[q]+=cost*cont*sh
            dep+=sl(cost*cont,a.name,cod)
        else:
            py=s-F["stage_capex_lead_years"]; v=cost*cont*X("capex",py); capex[py-y0]+=v; dep+=sl(v,a.name,s)
        for p in a.parts:
            L=p.lifetime_years; k=1; last=0; b=p.overnight_cost if s==cod else p.overnight_cost*X("capex",s-F["stage_capex_lead_years"])
            while s+k*L<end:
                y=int(s+k*L-1); b=p.overnight_cost*X("capex",y); repl[y-y0]+=b; dep+=sl(b,a.name,y); last=k*L; k+=1
            m=s+last+L-end
            if m>0: term+=b*pva(m,R)/pva(L,R)
    eb=inc.copy(); eb[-1]+=term; kst={2027:.15,2028:.14,2029:.13,2030:.12,2031:.11}
    rate=np.array([.035*F["hebesatz_pct"]/100+(.15 if y<2028 else kst.get(y,.10))*1.055 for y in yrs]); assert F["tax_losses"]=="offset_other_income"
    cash=eb-capex-repl-(eb-dep)*rate; npv=lambda q,x:sum(v/(1+q)**i for i,v in enumerate(x)); m=r.metrics; e=r.cash["project_post_tax"]
    print(f"{name:22s} y0 {y0} cod {cod}+{A} NPV mine {npv(F['wacc_nominal'],cash):15.2f} engine {m['project_post_tax_npv']:15.2f} | IRR {brentq(lambda q:npv(q,cash),-.5,1):.6f} {m['project_post_tax_irr']:.6f} | max yearly diff {np.abs(cash-e).max():.4f} | capex {np.abs(capex-r.op.capex-r.op.stage_capex).max():.4f} repl {np.abs(repl-r.op.replacement).max():.4f} term {term-r.op.terminal[-1]:.4f}")
    if np.abs(cash-e).max()>1: print(np.round(cash-e,0)); print("inc",np.round(inc-(r.cash['ebitda']-r.op.terminal),0))
for t in sys.argv[1:]: go(t)
