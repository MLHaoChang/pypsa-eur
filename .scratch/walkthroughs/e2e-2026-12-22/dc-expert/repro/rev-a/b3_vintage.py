"""A vintaged asset: shown CAPEX vs the CAPEX in the LP objective."""
import os
from common import *
import logging; None
from services import vintage_service as V
def prep(n):
    n.add('Generator','newgen',bus='dc_mv',carrier=n.generators.carrier['genset_1'],p_nom=0.,p_nom_extendable=True,p_nom_max=100.,build_year=2027,lifetime=40.,capital_cost=50000.,marginal_cost=500.)
    V.set_bounds_for_asset(n,'Generator','newgen',{'2027':{'p_nom_min':2.,'p_nom_max':2.},'2030':{'p_nom_min':0.,'p_nom_max':0.},'2035':{'p_nom_min':30.,'p_nom_max':30.}})
for sep in ('',):
    n,cfg=solve('eh_datacenter_staged',prep)
    from services.results.cost_breakdown import *
    c=R.get_cost_breakdown(); c=c if isinstance(c,dict) else json.loads(c.body)
    print({k:c[k] for k in('capex','capex_expansion','opex','total')}); print('by period',c['by_period'])
    print('objective',n.objective,'const',getattr(n,'objective_constant',None))
    print('vintages',n.meta.get('vintage_results'))
    ac=S.asset_costs(); ac=json.loads(ac.body) if hasattr(ac,"body") else ac; r=ac['generators']['newgen']; print(r)
    y=n.investment_period_weightings['years'].to_dict(); vr=n.meta['vintage_results']['Generator']['newgen']; print('years',y)
    print(n.generators[['build_year','lifetime','p_nom','p_nom_opt','capital_cost']].to_string())
    from services.results.cost_breakdown import periodized_cost_view
    with periodized_cost_view(n,cfg) as v:
        a=float(v.generators.at['newgen','capital_cost']); f=float(v.generators['fom_cost'].fillna(0)['newgen'])
    rate=a+f; print('rate EUR/MW/yr',rate,'as asset active in every period: ',rate*32*18,' truth by vintage:',rate*(2*18+30*10))

    from pypsa import Network
    print('by_class',c['by_component'])
    print('per-period capex truth increments: 2027',rate*2*3,'2030',rate*2*5,'2035',rate*32*10)
