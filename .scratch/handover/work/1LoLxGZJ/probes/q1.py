import warnings,logging,sys; warnings.filterwarnings("ignore"); logging.disable(logging.CRITICAL)
import tests.conftest,numpy as np,pandas as pd,pypsa
import services.solver; from services.solver import own_process as O
def net(s):
    r=np.random.default_rng(s); n=pypsa.Network(); n.set_snapshots(range(24)); B=[f"b{i}" for i in range(3)]
    for b in B: n.add("Bus",b,v_nom=110.); n.add("Load","l"+b,bus=b,p_set=r.uniform(5,20,24))
    for i in range(3): n.add("Line",f"e{i}",bus0=B[i],bus1=B[(i+1)%3],x=.1,r=.01,s_nom=30.)
    for i in range(5): n.add("Generator",f"g{i}",bus=B[r.integers(3)],p_nom=r.uniform(10,40),marginal_cost=r.uniform(5,60),p_nom_extendable=bool(r.random()<.4),capital_cost=r.uniform(1,40),marginal_cost_quadratic=r.uniform(0,.5) if s%3==0 else 0.,ramp_limit_up=.6)
    n.add("Generator","back",bus="b0",p_nom=500.,marginal_cost=300.); n.add("StorageUnit","s",bus="b1",p_nom=8.,max_hours=4,cyclic_state_of_charge=True,efficiency_store=.9)
    n.add("GlobalConstraint","c",type="primary_energy",carrier_attribute="co2_emissions",sense="<=",constant=1e6)
    if s%3==1: n.generators.loc[["g0","g1"],"committable"]=True; n.generators.loc[["g0","g1"],"p_nom_extendable"]=False; n.generators.loc[["g0","g1"],["p_min_pu","start_up_cost"]]=.4,50.
    return n
runs=[0]; R=O._Child.run
def run(self): runs[0]+=1; return R(self)
O._Child.run=run; need=O.needed
def go(s,child):
    n=net(s); O.needed=need if child else (lambda h:False)
    opt={} if s%3==0 else {"solver":["ipm","pdlp"][s%2]} 
    st=n.optimize(solver_name="highs",solver_options={**opt,"output_flag":False}); return n,st
if __name__=='__main__':
    bad=0
    for s in range(int(sys.argv[1]),int(sys.argv[2])):
        a,sa=go(s,True); b,sb=go(s,False); same=sa==sb and ((a.objective==b.objective) if sa[0]=="ok" else True)
        for c,k in (("generators","p"),("buses","marginal_price"),("storage_units","state_of_charge"),("lines","p0")):
            same&=getattr(a,c+"_t")[k].equals(getattr(b,c+"_t")[k])
        same&=a.generators.p_nom_opt.equals(b.generators.p_nom_opt)
        g=lambda n:n.model.solver_model.getInfo().mip_gap; same&=g(a)==g(b) or s%3!=1
        if not same: bad+=1; print("Q DIFF",s,sa,sb,getattr(a,"objective",None),getattr(b,"objective",None))
    print("Q done bad",bad,"child runs",runs[0])
