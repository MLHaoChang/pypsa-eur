import math,numpy as np,pandas as pd,pypsa,queue
from scipy.optimize import linprog
from services.solver import battery_wear as W
from services.solver_service import SolverConfig, build_lp_chain
from services.solver.periodized_costs import fill_periodized_cost_defaults
crf=lambda r,L:r/(1-(1+r)**-L)
# tiny net: 6 snapshots with unequal weights, efficiency .9/.95, max_hours 2, nominal 7%, infl 2%
wt=np.array([500,700,2000,900,300,4360.]) ; price=np.array([5,10,60,150,220,40.]); load=np.array([1,1,1,1,1,1.])
def build(mc=0.0,scale=1.0,eh=1.0):
    n=pypsa.Network(); n.set_snapshots(pd.date_range("2030",periods=6,freq="h"))
    n.snapshot_weightings["objective"]=wt*scale; n.snapshot_weightings["generators"]=wt*scale; n.snapshot_weightings["stores"]=1.
    n.add("Bus","b"); n.add("Load","l",bus="b",p_set=load); n.add("Generator","g",bus="b",p_nom=100,marginal_cost=price)
    n.add("StorageUnit","bat",bus="b",max_hours=2,p_nom_extendable=True,p_nom_max=.4,cyclic_state_of_charge=True,efficiency_store=.9,efficiency_dispatch=.95,marginal_cost=mc)
    for c,v in dict(inv_power_overnight=5e4,inv_power_lifetime=10.,inv_energy_overnight=9e4,inv_energy_lifetime=25.).items(): n.storage_units[c]=v
    return n
r=1.07/1.02-1
def hand(P,T_):  # exact nonlinear
    pass
def app(rule="part_lifetimes",**k):
    n=build(**k); c=SolverConfig(discount_rate=.07,inflation_rate=.02,finance={"replacement_rule":rule})
    rev=fill_periodized_cost_defaults(n,c)
    try: n.optimize(solver_name="highs",extra_functionality=build_lp_chain(n,c,queue.SimpleQueue()))
    finally: rev()
    return n
n=app(); ch=W.charged(n)
# independent: for each p_nom and annual out-of-cell energy cap T, max gross saving by linprog, minus exact cost
def saving(P,theta):  # theta EUR/MWh marginal on cell output -> dispatch
    pass
from scipy.optimize import minimize_scalar
def inner(P,Tmax):
    # vars ch(6) dis(6) soc(6); min sum wt*price*(ch-dis)
    c=np.r_[wt*price,-wt*price,np.zeros(6)]
    A=np.zeros((6,18)); 
    for t in range(6): A[t,12+t]=1; A[t,12+(t-1)%6]-=1; A[t,t]=-.9; A[t,6+t]=1/.95
    ub=np.zeros((1,18)); ub[0,6:12]=wt/.95
    res=linprog(c,A_ub=ub,b_ub=[Tmax],A_eq=A,b_eq=np.zeros(6),bounds=[(0,P)]*12+[(0,2*P)]*6); 
    return res.fun
best=None
P=.4
def tot(P,T):
    E=2*P; life=1/(.025+T/E/(6000*.8**1.5))
    return inner(P,T)+P*5e4*crf(r,10)+E*9e4*crf(r,min(25,life))
cand=[(tot(P,T),P,T) for P in (.1,.2,.3,.4) for T in np.linspace(0,P*sum(wt)/.95,400)]
best=min(cand); base=float((wt*price*load).sum())
print("app obj",n.objective,"p",n.storage_units.p_nom_opt.iloc[0],"use",ch)
print("hand best",best[0]+base,best, "zero",base)
n2=app(scale=.25); print("quarter horizon",n2.objective/n.objective, W.charged(n2)[0]["eur_per_year"])
n3=app(mc=10.); print("with own marginal cost 10: obj",n3.objective, W.charged(n3)[0]["eur_per_year"], "p",n3.storage_units.p_nom_opt.iloc[0])
# tangent errors for stated lives
for st in (10,15,20,25,30,40):
    ls=W.wear_lines(9e4,r,st); xs=np.linspace(0,2500,5001); err=0;arg=0; lo=0
    for c in xs:
        L=1/(.025+c/(6000*.8**1.5)); tr=9e4*crf(r,min(st,L)); g=9e4*crf(r,st)+max(0,*(a+b*c for a,b in ls)); e=g/tr-1
        if L>=3 and e<err: err=e;arg=L
        lo=max(lo,e)
    print("stated",st,"worst under %.2f%% at life %.1f, worst over %.3f%%"%(err*100,arg,lo*100))
print("marginal wear EUR/MWh at 189861:",[round(b,1) for a,b in W.wear_lines(189861,r,25)])
