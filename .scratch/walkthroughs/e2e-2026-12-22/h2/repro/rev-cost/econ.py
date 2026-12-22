from solve import *
import json
from services.results.asset_economics import compute_asset_economics
from services.results.economics_by_carrier import compute_economics_by_carrier
from services.results.cost_breakdown import compute_cost_breakdown
from services.compare.economics import _compute_economics_summary
import pandas as pd
for t in ['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged']:
    n,cfg=load(t); print('=====',t)
    a=compute_asset_economics(n,cfg,result_df=raw)
    print({k:type(v).__name__ for k,v in a.items()})
    fx=0
    for k,v in a.items():
        if isinstance(v,list):
            print(k)
            for r in v:
                if not isinstance(r,dict): continue
                fx+=r.get('fixed_cost_eur') or r.get('fixed_cost') or 0
                print('  ',{x:(round(y,3) if isinstance(y,float) else y) for x,y in r.items() if not isinstance(y,(list,dict)) and y not in(None,0,0.0)})
    cb=compute_cost_breakdown(n,cfg); print('CB',{k:v for k,v in cb.items() if not isinstance(v,(list,dict))},cb.get('by_period')); print('fixed sum',fx)
    e=compute_economics_by_carrier(n,cfg,None,result_df=raw)
    for c,v in e['by_carrier'].items(): print(' ',c,{x:(y if not isinstance(y,dict) else (round(y['total'],1) if y.get('total') is not None else None, {p:round(z,1) for p,z in (y.get('by_period') or {}).items()})) for x,y in v.items()})
    per=[int(p) for p in n.investment_periods]
    s=_compute_economics_summary(n,per,bool(per),True,lost_load_cap=None,cfg=cfg,result_df=raw)
    for r in s.per_asset_lcoh: print('LCOH*',r.name,r.lcoh_eur_per_mwh)
