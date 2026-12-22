import sys; sys.path.insert(0,'/home/user/pypsa-eur/pypsa-gui/backend')
import pandas as pd
from project_templates import eh_templates as T
for t in ['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged']:
    n=T.BUILDERS[t](); print('=====',t,len(n.snapshots),n.snapshot_weightings.sum().to_dict(), n.investment_period_weightings.to_dict())
    print(n.snapshot_weightings.drop_duplicates())
    print(n.buses[['carrier','unit']])
    c=[c for c in ['bus0','bus1','bus2','carrier','p_nom','p_nom_extendable','efficiency','efficiency2','capital_cost','overnight_cost','fom_cost','marginal_cost','lifetime','build_year','discount_rate'] if c in n.links]
    print(n.links[c].to_string())
    for k in ['generators','stores','storage_units','loads']:
        d=getattr(n,k); cc=[c for c in ['bus','carrier','p_nom','e_nom','p_set','capital_cost','overnight_cost','fom_cost','marginal_cost','curtailment_cost','build_year','lifetime','sign','p_nom_extendable'] if c in d]
        print(k);print(d[cc].to_string())
    print({k:list(v.columns) for k,v in n.links_t.items() if len(v.columns)},{k:list(v.columns) for k,v in n.generators_t.items() if len(v.columns)})
    print(n.global_constraints.to_string()); print(str(n.meta)[:800])
