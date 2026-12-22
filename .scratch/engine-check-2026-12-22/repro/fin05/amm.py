import pickle,dataclasses
from services.finance.engine import run_case
d=pickle.load(open("amm_free.pkl","rb")); c=d["case"]
def go(c): 
    r=run_case(c,d["pack"],layers=d["layers"],_solve=False); return r
r=go(c); print(r.metrics["project_post_tax_npv"], r.tl.years[0],r.tl.cod_year,r.tl.years[-1],c.inputs.terminal_value,c.inputs.replacement_rule)
print([(x.asset,x.part,x.year,x.amount) for x,_ in r.op.replacement_items]); print([(x.asset,x.life_years,x.stated_life_years,x.not_scheduled,x.binding) for x in c.degradation])
print([(a.name,a.overnight_cost,a.lifetime_years,a.parts) for a in c.assets if "h2" in a.name], c.asset_cod)
def life(c,L):
    A=[]
    for a in c.assets:
        if a.name=="h2_storage":
            a=dataclasses.replace(a,lifetime_years=L if not a.parts else a.lifetime_years,parts=tuple(dataclasses.replace(p,lifetime_years=float(L)) for p in a.parts))
        A.append(a)
    return dataclasses.replace(c,assets=tuple(A))
for L in (30,12,10,7):
    try: q=go(life(c,L)); print(L,q.metrics["project_pre_tax_npv"],q.metrics["project_post_tax_npv"])
    except Exception as e: print(L,repr(e))
    
