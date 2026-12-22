import pickle,sys,dataclasses,numpy as np
from services.finance.engine import run_case
from services.finance.replacements import annuity as a, annuity_pv_factor as pva
F=pickle.load(open(sys.argv[1]+"_free.pkl","rb")); N=pickle.load(open(sys.argv[1]+"_none.pkl","rb"))
L=int(sys.argv[2]); 
def rc(d): return run_case(d["case"],d["pack"],layers=d["layers"],_solve=False)
f,n=rc(F),rc(N); Y=f.tl.years; D=1.07**-(Y-2028.0); pv=lambda x: float((x*D).sum())/1e6
print("years",Y[0],Y[-1]); 
for r in (f,n): print({k:r.metrics[k] for k in("project_pre_tax_npv","project_post_tax_npv")})
r=1.07/1.02-1; P,E=[p.overnight_cost for p in [x for x in F["case"].assets if x.name=="bess"][0].parts]
su=F["su"]; w=F["wear"][0]; mw=su["p_nom_opt"]
lf={l.key:l.amount for l in F["case"].templates[0].lines}; ln={l.key:l.amount for l in N["case"].templates[0].lines}
d={k:lf[k]-ln.get(k,0) for k in lf if abs(lf[k]-ln.get(k,0))>1}; print("line deltas",{k:round(v) for k,v in d.items()})
fom=-d["asset:fom:StorageUnit:bess"]; rev=sum(v for k,v in d.items() if "fom" not in k)
cap=su["capital_cost"]*mw; print("LP: rev",rev,"cap",cap,"(calc",P*a(r,10)+E*a(r,25),") fom",fom,"W",w["eur_per_year"],"net",rev-cap-fom-w["eur_per_year"],"obj delta",N["obj"]-F["obj"])
op=Y>=2030; t=Y-2030
k25=sum(1.02**(y-2030)*1.07**-(y-2028) for y in range(2030,2055))/1e6
print("PV factor",k25*1e6)
S=[]
net=rev-cap-fom-w["eur_per_year"]
S.append(("LP net benefit x PV factor",net*k25))
cl=w["eur_per_year"]+E*a(r,25)
true=E*a(r,w["life_years"])
S.append(("tangent -> true curve at the LP's life",(cl-true)*k25))
sy0=F["case"].templates[0].storage["bess"]
from services.finance.degradation import cycle_fade as cfd
g0=F["case"].degradation[0].params; rl=g0.eol_fade/(g0.calendar_fade+cfd(g0,sy0.cycle_counts))
S.append((f"depth: full cycles {w['life_years']:.2f} -> counted cycles {rl:.2f} y",(true-E*a(r,rl))*k25))
S.append((f"cells life rounded up to {L} y",(E*a(r,rl)-E*a(r,L))*k25))
C=P+E
S.append(("first capex in 2030 money paid 2029 (not deflated)",-(C-C/1.02)/1.07/1e6))
S.append(("40 % of it paid a year earlier",-(0.4*C*(1-1/1.07))/1e6))
cont=0.05*C*(0.4+0.6/1.07)/1e6
S.append(("contingency 5 %",-cont))
S.append(("degradation of revenue at PV/wind rates",pv(sum(f.op.lines[k]-n.op.lines.get(k,0) for k in d if "fom" not in k)-rev*op*1.02**t.clip(0))))
tb={x.part:x for x in f.op.terminal_terms if x.asset=="bess"}
tv=sum(x.value for x in tb.values()); last=1.07**-(2054-2028.)/1e6
ideal=sum(c*a(r,x.lifetime_years)*pva(r,x.remaining_years)*1.02**24 for c,x in((P,tb["power"]),(E,tb["energy"])))
realbase=sum(x.base*a(r,x.lifetime_years)*pva(r,x.remaining_years) for x in tb.values())
print("tv",tv,realbase,ideal,[(x.part,x.remaining_years,x.base) for x in tb.values()])
S.append(("end value: nominal rate instead of real",(tv-realbase)*last)); S.append(("end value: cost in purchase-year money",(realbase-ideal)*last))
pre=(f.metrics["project_pre_tax_npv"]-n.metrics["project_pre_tax_npv"])/1e6; post=(f.metrics["project_post_tax_npv"]-n.metrics["project_post_tax_npv"])/1e6
s=sum(v for _,v in S); S.append(("UNEXPLAINED pre-tax",pre-s)); S.append(("= PRE-TAX",pre)); S.append(("tax",post-pre)); S.append(("= AFTER TAX",post))
for k,v in S: print(f"{k:60s}{v:8.3f}")
print("finance PVs: rev",pv(sum(f.op.lines[k]-n.op.lines.get(k,0) for k in d if "fom" not in k)),"fom",pv(f.op.lines["asset:fom:StorageUnit:bess"]),"capex",-pv(f.op.capex-n.op.capex),"repl",-pv(f.op.replacement-n.op.replacement),"tv",pv(f.op.terminal-n.op.terminal))
print("other tv", {x.asset:round(x.value) for x in f.op.terminal_terms},"depth",F["case"].templates[0].storage["bess"].depth_of_discharge,"cycles",F["case"].templates[0].storage["bess"].cycles)
from services.finance.degradation import cycle_fade
sy=F["case"].templates[0].storage["bess"]; g=F["case"].degradation[0].params
x=(g.calendar_fade+cycle_fade(g,sy.cycle_counts))/g.eol_fade; print("rainflow life",1/x)
tx=lambda z:z.cash["project_pre_tax"]-z.cash["project_post_tax"]
print("tax delta PV",pv(tx(f)-tx(n)),"undisc pre",(f.cash["project_pre_tax"]-n.cash["project_pre_tax"]).round())

rate=.29825
dep=np.zeros(len(Y))
def sl(amt,y0,life=10):
    for j in range(life):
        if y0+j<=2054: dep[y0+j-2028]+=amt/life
    if y0+life-1>2054: dep[-1]+=amt*(y0+life-1-2054)/life
sl(1.05*C,2030)
for x,v in f.op.replacement_items:
    if x.asset=="bess": sl(v,x.year)
inc=(sum(f.op.lines[k]-n.op.lines.get(k,0) for k in d)+f.op.terminal-n.op.terminal)
print("hand tax",pv(rate*(inc-dep)),"undiscounted dep",dep.sum(), "tax if fully deductible at once", rate*pre)
print("engine tax d", (tx(f)-tx(n)).round()); print("hand inc", inc.round()); print("hand dep",dep.round()); print("implied rate", ((tx(f)-tx(n))/(inc-dep)).round(3))
print([ (l.name,l.rate if hasattr(l,'rate') else None) for l in F["layers"]] if F["layers"] else F["layers"])
