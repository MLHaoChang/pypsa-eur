"""How much more diesel an off-grid site burns when its new solar gives less, plant sizes fixed (own small optimisation, per period)."""
import pickle,sys,numpy as np,pypsa,logging,warnings
warnings.filterwarnings("ignore"); logging.disable(logging.CRITICAL)
o=pickle.load(open("/tmp/e5/out/eh_microgrid_staged.pkl","rb")); n=o["net"]; W=n["w"].objective; G=n["generators"]; P=n["generators_t"]["p"]; U=n["generators_t"]["p_max_pu"]; B=n["storage_units"]; L=n["loads_t"]["p"]
def diesel(y,f):
    m=pypsa.Network(); idx=L.loc[y].index; m.set_snapshots(idx); m.add("Bus","i"); m.add("Load","l",bus="i",p_set=L.loc[y].sum(axis=1).values)
    for a in G.index:
        if a=="mainland_supply" or G.at[a,"build_year"]>y or G.at[a,"p_nom_opt"]<1e-6: continue
        pu=U.loc[y][a].values if a in U else 1.; pu=pu*(f if a.startswith("pv_new") else 1); m.add("Generator",a,bus="i",p_nom=G.at[a,"p_nom_opt"],p_max_pu=pu,marginal_cost=G.at[a,"marginal_cost"])
    for a in B.index:
        if B.at[a,"build_year"]<=y: m.add("StorageUnit",a,bus="i",p_nom=B.at[a,"p_nom_opt"],max_hours=B.at[a,"max_hours"],efficiency_store=B.at[a,"efficiency_store"],efficiency_dispatch=B.at[a,"efficiency_dispatch"],cyclic_state_of_charge=True)
    s=m.optimize(solver_name="highs",solver_options={"output_flag":False}); assert s[0]=="ok",s
    return float(m.generators_t.p[[a for a in m.generators.index if "diesel" in a]].sum().sum()*W.loc[y].iloc[0])
D={}
for y in(2027,2030,2035):
    app=float((P.loc[y][[a for a in P if "diesel" in a]].sum(axis=1)*W.loc[y]).sum()); D[y]=[diesel(y,f) for f in(1.,.98,.95,.9)]; print(y,"diesel MWh app",round(app,1),"own model at 100, 98, 95, 90 %",np.round(D[y],1))
# value of the lost years in the case: every operating year at its own ageing (0.5 %/yr per plant from its start), diesel 260 EUR/MWh growing 2 % (opex, as the case does)
c=o["case"]; Y=[int(y) for y in o["result"].tl.years]; w=c.inputs.wacc_nominal; esc=c.inputs.escalation["opex"]; pv=0.; pvt=0.; rate={2027:.15,2028:.14,2029:.13,2030:.12,2031:.11}
for i,y in enumerate(Y):
    if y<2027: continue
    p=max(q for q in(2027,2030,2035) if q<=y); new=[s for s in(2027,2030,2035) if s<=y]; age=np.mean([1-.995**(y-s) for s in new]); extra=np.interp(age,[0,.02,.05,.1],np.array(D[p])-D[p][0]); cost=extra*260*(1+esc)**(y-c.base_year); t=.14+1.055*(.10 if y>2031 else rate[y]); pv+=cost/(1+w)**i; pvt+=cost*(1-t)/(1+w)**i
print("present value of the extra diesel, before and after tax",round(pv),round(pvt),"of an NPV of",round(o["result"].metrics["project_post_tax_npv"]))
