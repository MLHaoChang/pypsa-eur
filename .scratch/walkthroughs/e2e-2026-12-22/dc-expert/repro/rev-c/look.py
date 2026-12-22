import warnings,logging; warnings.filterwarnings('ignore'); logging.disable(50)
import pandas as pd, json
from project_templates import eh_templates as T
pd.set_option('display.width',250); pd.set_option('display.max_columns',30)
for tid in ('eh_datacenter','eh_datacenter_staged'):
    n=getattr(T,'build_'+tid)()
    print('=====',tid,n.snapshots[:2],n.investment_periods)
    for t,cs in (('links',['bus0','bus1','p_nom','p_nom_extendable','build_year','lifetime','capital_cost','efficiency']),('generators',['bus','p_nom','p_nom_extendable','build_year','lifetime','committable','marginal_cost']),('storage_units',['bus','p_nom','max_hours','build_year','lifetime','efficiency_store']),('stores',['bus','e_nom','build_year']),('loads',['bus','p_set'])):
        df=getattr(n,t); print(t); print(df[[c for c in cs if c in df]].to_string())
    print(n.loads_t.p_set.describe().to_string()); print(list(n.meta)); print(json.dumps(n.meta.get('dc_load'),default=str)[:2500])
