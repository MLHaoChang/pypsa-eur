import sys; sys.path.insert(0,'/home/user/pypsa-eur/pypsa-gui/backend/project_templates')
import eh_templates as T
for t in ('eh_datacenter','eh_datacenter_staged'):
    n=T.BUILDERS[t]()
    print(t,len(n.snapshots),n.snapshots[:2],n.investment_period_weightings if n.has_investment_periods else '')
    print(n.snapshot_weightings.iloc[0].to_dict())
    c=['bus','carrier','p_nom','p_nom_extendable','p_nom_max','build_year','lifetime','p_max_pu','capital_cost','overnight_cost']
    print(n.generators[[x for x in c if x in n.generators]].to_string())
    print(n.storage_units[[x for x in c if x in n.storage_units]].to_string())
    print(n.links[[x for x in ['bus0','bus1','efficiency']+c if x in n.links]].to_string())
    print(n.lines, n.transformers[['bus0','bus1','s_nom','s_nom_extendable']], n.loads)
    print(n.loads_t.p_set.groupby(level=0).max() if n.has_investment_periods else n.loads_t.p_set.max())
    print({k:v for k,v in T.solver_config(t).items() if k!='commercial'})
