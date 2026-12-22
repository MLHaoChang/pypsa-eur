"""One genset with a fuel curve: its cost and cost per MWh in the comparison, the asset table and the cost breakdown."""
import inspect
src=open("/tmp/e5/e5n/curve.py").read(); exec(src[:src.index("n=net(); print")])
n=net(); solve_out=solve(n); _,st,cfg=solve_out; print(solve_out[0])
from services.compare.economics import _compute_economics_summary as E
r=E(n,[],False,True,prices_from_state=False,cfg=cfg); c=r.by_carrier["diesel"]; mwh=n.generators_t.p.g.sum()*365
print("compare: opex MEUR",c.opex_meur.total,"GWh",c.dispatch_gwh.total,"LCOE",c.lcoe_eur_per_mwh.total,"by hand",4768360/mwh,"without starts",4695360/mwh)
from services.results.asset_economics import compute_asset_economics as A
from services.results.cost_breakdown import compute_cost_breakdown as B
try:
    a=A(n,cfg,result_df=lambda *x,**k: None)
    def rows(x,p=""):
        if isinstance(x,dict):
            if x.get("name")=="g" or x.get("asset")=="g": print("asset table",{k:v for k,v in x.items() if isinstance(v,(int,float)) and v})
            for v in x.values(): rows(v)
        elif isinstance(x,list):
            for v in x: rows(v)
    rows(a if isinstance(a,dict) else a.model_dump())
except Exception as e: print("asset Error",type(e).__name__,str(e)[:300])
try:
    b=B(n,cfg); b=b if isinstance(b,dict) else b.model_dump()
    print("breakdown keys",{k:v for k,v in b.items() if isinstance(v,(int,float))}); 
    for k,v in b.items():
        if isinstance(v,(list,dict)) and v: print("breakdown",k,str(v)[:600])
except Exception as e: print("breakdown Error",type(e).__name__,str(e)[:300])
from services.results import unit_commitment as U
print([x for x in dir(U) if x.startswith(("compute","unit","uc"))])
def RD(net_,attr,name=None,*a,**k):
    x=attr if hasattr(attr,"columns") else getattr(getattr(n,attr,None),name or "",None) if isinstance(attr,str) else None
    return x

from services.solver.process_uc import priced_start_cost as PS
print("unit view starts EUR",PS(n,"Generator","g","start_up_cost",n.generators_t.start_up.g))
a=A(n,cfg,result_df=RD); a=a if isinstance(a,dict) else a.model_dump()
print("asset table",{k:(str(v)[:900] if v else v) for k,v in a.items() if "gen" in k})
