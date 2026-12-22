"""Debt on the IPP case: own schedule against the engine, line by line."""
import pickle,dataclasses as D,numpy as np
from scipy.optimize import brentq
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
from models.finance import DebtTranche
o=pickle.load(open("/tmp/e5/e5n/out/eh_ipp_hybrid.pkl","rb")); c=o["case"]; pack=load_pack("eu_de",as_of=c.inputs.financial_close)
yrs=np.arange(2028,2055); N=27; r0=o["result"]
kst={2028:.14,2029:.13,2030:.12,2031:.11}; kst=np.array([kst.get(y,.1)*1.055 for y in yrs])
capex=r0.op.capex; repl=r0.op.replacement; ebitda=r0.cash["ebitda"]; term=r0.op.terminal; cfads=ebitda-term-repl
dep0=r0.tax.depreciation["kst"]
def mine(kind,rate,ten,fee,com,months,rr,gear=None,base="capex",dscr=None,cap=None,fee_tax="amortised"):
    C=capex.sum(); w=capex/C; grow=w[0]*(1+rate)+w[1]
    def sched(A):
        I,P=np.zeros(N),np.zeros(N); b=A
        for m in range(ten):
            i=2+m; I[i]=b*rate
            if kind=="annuity": s=A*rate/(1-(1+rate)**-ten); P[i]=s-I[i]
            elif kind=="level": P[i]=A/ten
            else: P[i]=sv[i]-I[i]
            b-=P[i]
        return I,P
    sv=np.zeros(N)
    def parts(A,ww):
        I,P=sched(A); S=I+P; g=ww[0]*(1+rate)+ww[1]; dr=ww*(A/g); idc=dr[0]*rate; f=np.zeros(N); f[0]=fee*A; f[1]=com*(A/g-dr[0]); ds=np.zeros(N); ds[1:-1]=months/12*S[2:]
        return I,P,S,dr,idc,f,ds
    if kind=="dscr_target":
        sv[2:2+ten]=np.maximum(cfads[2:2+ten],0)/dscr; A=sum(sv[2+m]/(1+rate)**(m+1) for m in range(ten))
        if cap and A>cap*C*(1+fee): k=cap*C*(1+fee)/A; sv*=k; A*=k
        ww=w
    elif base=="capex": A=gear*C; ww=w
    else:
        A=gear*C; ww=w
        for _ in range(400):
            I,P,S,dr,idc,f,ds=parts(A,ww); u=capex+f; u[1]+=ds[1]; A=gear*(u.sum()+idc); ww=u/u.sum()
    I,P,S,dr,idc,f,ds=parts(A,ww); fund=np.diff(np.r_[0,ds]); ri=np.r_[0,rr*ds[:-1]]
    # tax: dep on IDC pro rata to assets; GewSt adds back 25 % of interest above 200k
    idep=np.zeros(N); 
    for a in c.assets:
        sh=idc*a.overnight_cost/sum(x.overnight_cost for x in c.assets); L={"wind_farm":16,"pv_plant":20,"bess":10}[a.name]; idep[2:2+L]+=sh/L
    fd=np.zeros(N)
    if fee_tax=="amortised": fd[2:2+ten]=f.sum()/ten
    b=ebitda-dep0-idep-I+ri-fd; gew=(b+.25*np.clip(I-200000,0,None))*.14; tax=gew+b*kst
    eq=ebitda-capex-repl-f-S+dr+ri-fund-tax; d=np.where(S>1e-6,cfads/np.where(S>1e-6,S,1),np.nan)
    return dict(debt=A,equity=eq,npv=sum(x/1.09**i for i,x in enumerate(eq)),irr=brentq(lambda r:sum(x/(1+r)**i for i,x in enumerate(eq)),-.5,1),mind=np.nanmin(d),avg=np.nanmean(d),llcr=sum(cfads[2+m]/(1+rate)**(m+1) for m in range(ten))/A,plcr=sum(cfads[2+m]/(1+rate)**(m+1) for m in range(25))/A)
def eng(fee_tax="amortised",rr=.02,**t):
    x=D.replace(c,inputs=c.inputs.model_copy(update={"debt":[DebtTranche(kind="term_loan",**t)],"reserves_rate":rr,"financing_fee_tax":fee_tax,"solve_ppa":None})); return run_case(x,pack)
def show(nm,r,m):
    k=r.metrics; print("==",nm,r.sections,r.reasons)
    for a,b in(("debt_size","debt"),("equity_post_tax_npv","npv"),("equity_post_tax_irr","irr"),("min_dscr","mind"),("avg_dscr","avg"),("llcr","llcr"),("plcr","plcr")): print(f"   {a:22s} {k[a]!r:>24} {m[b]!r:>28}")
    if r.cash["equity_post_tax"] is not None: print("   max equity cash diff",np.abs(r.cash["equity_post_tax"]-m["equity"]).max())
com=dict(rate=.05,tenor_years=15,upfront_fee=.015,commitment_fee=.005,dsra_months=6,grace_years=0)
show("annuity 60 % of capex",eng(gearing=.6,sculpting="annuity",gearing_base="capex",**com),mine("annuity",.05,15,.015,.005,6,.02,gear=.6))
show("level 60 % of total uses",eng(gearing=.6,sculpting="level",gearing_base="total_uses",**com),mine("level",.05,15,.015,.005,6,.02,gear=.6,base="total_uses"))
show("sculpted 1.35",eng(sculpting="dscr_target",dscr_target=1.35,max_gearing=.7,**com),mine("dscr_target",.05,15,.015,.005,6,.02,dscr=1.35,cap=.7))
show("sculpted 2.5",eng(sculpting="dscr_target",dscr_target=2.5,**com),mine("dscr_target",.05,15,.015,.005,6,.02,dscr=2.5))
