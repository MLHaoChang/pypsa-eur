# SPDX-License-Identifier: MIT
"""IPP plant, rebuilt from the dispatch and the typed inputs only (no engine function called)."""
import pickle, numpy as np
from scipy.optimize import brentq
o=pickle.load(open("/tmp/e5/e5n/out/eh_ipp_hybrid.pkl","rb"))
n,F,res=o["net"],o["cfg"]["finance"],o["result"]
w=n["w"].generators.values; g=n["generators_t"]["p"]; L0=n["links_t"]["p0"]; L1=n["links_t"]["p1"]
px=n["links_t"]["ic_export_price"]["grid_export"].values; pm=n["links_t"]["ic_import_price"]["grid_import"].values
print("price mean/min/neg h",px.mean(),px.min(),(px<0).sum(),"import==export price",np.allclose(px,pm))
exp_poi=L0["grid_export"].values; imp_grid=L0["grid_import"].values; imp_poi=-L1["grid_import"].values
gen={a:g[a].values for a in("wind_farm","pv_plant")}
b=n["storage_units_t"]["p"]["bess"].values; dis,ch=np.clip(b,0,None),np.clip(-b,0,None)
print("POI balance max err",abs(sum(gen.values())+b+imp_poi-exp_poi).max())
Y={}
Y["export"]=(exp_poi*px*w).sum(); Y["import_energy"]=-(imp_grid*pm*w).sum(); Y["network"]=-(imp_grid*w).sum()*20.
for a,p,k in(("wind_farm",65,"ppa_w"),("pv_plant",50,"ppa_p")):
    on=px>=0; Y[k]=(0.7*gen[a]*(p-px)*on*w).sum(); Y[k+"_leg"]=(0.7*gen[a]*p*on*w).sum()
G=n["generators"]; B=n["storage_units"].loc["bess"]
Y["fom_w"]=-60*G.fom_cost["wind_farm"]; Y["fom_p"]=-G.p_nom_opt["pv_plant"]*G.fom_cost["pv_plant"]
Y["vom_b"]=-(dis*w).sum()*2; 
print({k:round(v,2) for k,v in Y.items()}); print("bess cols",{k:v for k,v in B.items() if v not in ("",None) and v==v}); print("batt MWh dis/ch",(dis*w).sum(),(ch*w).sum())
T={l.key:l.amount for l in o["case"].templates[0].lines}
eng={"export":T['export_price:export_price:pv_plant']+T['export_price:export_price:wind_farm'],"import_energy":T['import_price:import_price'],"network":T['bill:network_charges'],"ppa_w":T['contract:ppa_wind:ppa_energy'],"ppa_p":T['contract:ppa_pv:ppa_energy'],"fom_w":T['asset:fom:Generator:wind_farm'],"fom_p":T['asset:fom:Generator:pv_plant'],"vom_b":T['asset:opex:StorageUnit:bess']}
for k,v in eng.items(): print(f"{k:14s} engine {v:16.2f} mine {Y[k]:16.2f} diff {v-Y[k]:.4f}")
# cash, year by year
yrs=np.arange(2028,2055); N=len(yrs); op=yrs>=2030; k=np.where(op,yrs-2030,0); e=1.02**(yrs-2030.)
dw,dp=0.997**k,0.995**k; gw,gp=(gen["wind_farm"]*w).sum(),(gen["pv_plant"]*w).sum(); sh=gw/(gw+gp)
ten=(yrs>=2030)&(yrs<2040)
rev=op*Y["export"]*e*(sh*dw+(1-sh)*dp)
ppa=ten*(dw*(Y["ppa_w_leg"]+(Y["ppa_w"]-Y["ppa_w_leg"])*e)+dp*(Y["ppa_p_leg"]+(Y["ppa_p"]-Y["ppa_p_leg"])*e))
fomb=T['asset:fom:StorageUnit:bess']; cost=op*e*(Y["import_energy"]+Y["network"]+Y["fom_w"]+Y["fom_p"]+fomb+Y["vom_b"])
net=rev+ppa+cost
A={a.name:{p.name:(p.overnight_cost,p.lifetime_years) for p in a.parts} for a in o["case"].assets}
capex0=sum(c for a in A.values() for c,_ in a.values())*1.05; capex=np.zeros(N); capex[0],capex[1]=.4*capex0,.6*capex0
AFA={"wind_farm":16,"pv_plant":20,"bess":10}; dep=np.zeros(N); repl=np.zeros(N); term=0
def sl(b,life,i0):
    global dep
    d=np.zeros(N); 
    for j in range(life):
        if i0+j<N: d[i0+j]+=b/life
    d[-1]+=b-d.sum(); dep=dep+d
pva=lambda m,r=.07:(1-(1+r)**-m)/r if m>0 else 0
for a,parts in A.items():
    sl(sum(c for c,_ in parts.values())*1.05,AFA[a],2)
    for pn,(c,life) in parts.items():
        last,b=0,c; q=1
        while q*life<25:
            y=2030+int(q*life)-1; amt=c*1.02**(y-2030); repl[y-2028]+=amt; sl(amt,AFA[a],y-2028); last,b=q*life,amt; q+=1
        rem=last+life-25
        if rem>0: term+=b*pva(rem)/pva(life)
ebitda=net.copy(); ebitda[-1]+=term
base=ebitda-dep; kst={2028:.14,2029:.13,2030:.12,2031:.11}
tax=base*np.array([.14+kst.get(y,.10)*1.055 for y in yrs])
cash=ebitda-capex-repl-tax; npv=lambda r,c:sum(x/(1+r)**i for i,x in enumerate(c))
O=res.op; print("terminal",term,O.terminal[-1]); 
def cmp(nm,a,b): print(f"{nm:18s} max abs diff {np.abs(np.asarray(a)-np.asarray(b)).max():.4f}")
cmp("capex",capex,O.capex);cmp("replacement",repl,O.replacement);cmp("ebitda",ebitda,res.cash["ebitda"]);cmp("tax",tax,res.cash["tax"]);cmp("project cash",cash,res.cash["project_post_tax"])
print("NPV@7",npv(.07,cash),res.metrics["project_post_tax_npv"],"IRR",brentq(lambda r:npv(r,cash),0,.5),res.metrics["project_post_tax_irr"])
print("NPV@9",npv(.09,cash),"pre-tax",npv(.07,cash+tax),"payback cum",np.cumsum(cash)[12:16])
print("diff by year",np.round(cash-res.cash["project_post_tax"],1))
en=op*(gw*dw+gp*dp); kk=np.arange(N); print("LCOE eng",res.metrics["lcoe_nominal_per_mwh"],"PV cost/PV energy @9:",(npv(.09,capex+repl-cost+tax)-term/1.09**(N-1))/npv(.09,en))
