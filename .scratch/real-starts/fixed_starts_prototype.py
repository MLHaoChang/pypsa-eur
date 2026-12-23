import pypsa, linopy, numpy as np, pandas as pd, logging; logging.disable(50)
print(pypsa.__version__, linopy.__version__)
def net():
    n=pypsa.Network(); n.set_snapshots(range(24)); n.add("Bus",["e","h"])
    pv=np.clip(np.sin((np.arange(24)-6)/12*np.pi),0,None)
    n.add("Generator","pv",bus="e",p_nom_extendable=True,capital_cost=90,p_max_pu=pv)
    n.add("Generator","grid",bus="e",p_nom=50,marginal_cost=100.)
    n.add("Generator","buy",bus="h",p_nom=50,marginal_cost=300.)
    n.add("Link","proc",bus0="e",bus1="h",p_nom=20,efficiency=.5,committable=True,p_min_pu=.4,min_up_time=4,min_down_time=4,start_up_cost=50)
    n.add("Store","tank",bus="h",e_nom_extendable=True,capital_cost=5,e_cyclic=True)
    n.add("Load","d",bus="h",p_set=3.); return n
opt=dict(solver_name="highs",assign_all_duals=True,solver_options={"output_flag":False,"mip_rel_gap":1e-4})
a=net(); print("LP-relaxed",a.optimize(linearized_unit_commitment=True,**opt),a.objective, a.buses_t.marginal_price.shape)
n=net(); print("MIP",n.optimize(**opt),n.objective,"prices",n.buses_t.marginal_price.shape, "gap",getattr(n.model.solver_model.getInfo(),'mip_gap',None))
m=n.model; print("binaries",list(m.variables.binaries),"ints",list(m.variables.integers))
for name in list(m.variables.binaries):
    v=m.variables[name]; s=v.solution.round()
    v.attrs["binary"]=False
    v.lower=s.where(v.labels!=-1); v.upper=s.where(v.labels!=-1)
print("now binaries",list(m.variables.binaries))
print("MIP prices e,h", n.buses_t.marginal_price.head(4).round(2).values.tolist(), "sizes", n.generators.p_nom_opt["pv"].round(3), n.stores.e_nom_opt["tank"].round(3)); r=m.solve(solver_name="highs",output_flag=False); print("fixed LP",r,m.objective.value)
print("has dual",m.dual.data_vars.__len__(), "bal", m.constraints["Bus-nodal_balance"].dual.to_series().round(2).tolist()[:12])
from pypsa.optimization import optimize as O
n.optimize.assign_solution(); n.optimize.assign_duals(True); print("prices after",n.buses_t.marginal_price.shape, n.objective)
print("fixed prices", n.buses_t.marginal_price.head(4).round(2).values.tolist(), "sizes", n.generators.p_nom_opt["pv"].round(3), n.stores.e_nom_opt["tank"].round(3))
mp=n.buses_t.marginal_price
print("pv cost recovery at price", float((mp.e*n.generators_t.p.pv).sum()), "capital", 90*n.generators.p_nom_opt.pv)
print("status fractional", float((n.links_t.status-n.links_t.status.round()).abs().max().max()))
