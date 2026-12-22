import warnings,logging; warnings.filterwarnings('ignore'); logging.disable(50)
from project_templates import eh_templates as T
for t in ('eh_datacenter','eh_datacenter_staged'):
    n=getattr(T,'build_'+t)(); print(t,n.snapshot_weightings.objective.sum(), n.investment_period_weightings.to_dict() if len(n.investment_periods) else None); print({k:v for k,v in T.solver_config(t).items() if not isinstance(v,(dict,list))}); import json; print(json.dumps(T.island_config(t),default=str)[:2600])
