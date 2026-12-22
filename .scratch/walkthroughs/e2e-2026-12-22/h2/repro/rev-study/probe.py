import sys,queue,threading,json,pickle
B='/home/user/pypsa-eur/pypsa-gui/backend'
sys.path[:0]=[B,B+'/project_templates']
import eh_templates as T
for t in ['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged']:
    n=T.BUILDERS[t]()
    print('=====',t,len(n.snapshots),list(n.investment_periods))
    print(n.loads[['bus','carrier','p_set']].to_string()); print('series', {c:(round(float(n.loads_t.p_set[c].mean()),3)) for c in n.loads_t.p_set})
    print(n.snapshot_weightings.groupby(level=0).sum() if len(n.investment_periods) else n.snapshot_weightings.sum()); print(n.investment_period_weightings)
    print(n.buses[['carrier']].T.to_string())
    print(n.links[[c for c in ['bus0','bus1','bus2','carrier','p_nom','p_nom_extendable','build_year','efficiency','process_role'] if c in n.links]].to_string())
    print(n.generators[[c for c in ['bus','carrier','p_nom','p_nom_extendable','process_role'] if c in n.generators]].to_string())
    print(n.global_constraints.to_string())
    m=T.TEMPLATE_META[t]; print({k:(v if len(str(v))<900 else str(v)[:900]) for k,v in m.items()})
    print(json.dumps(T.solver_config(t),default=str)[:2500])
