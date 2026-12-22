import pickle,pypsa,traceback,warnings; warnings.filterwarnings('ignore')
import logging; logging.disable(50)
n=pypsa.Network('/tmp/claude-0/s/557824004393/scratchpad/rev-d/staged.nc')
import routers.results as R
d=pickle.load(open('/tmp/claude-0/s/557824004393/scratchpad/rev-d/staged.pkl','rb')); cfg=d['cfg']
rdf=lambda n,a,b,source='lopf': getattr(getattr(n,a),b,None)
from services.results_workbook import views_grid as G, registry, scenarios as S
registry.load_builders()
run=S.Run(name='B',ic_report=None,case_state=None,network=n,cfg=cfg,lost_load=d['ll'],result_df=rdf,solved_settings=lambda:None,project_id=None,solver_state={})
f=[getattr(G,x) for x in dir(G) if 'loadflow' in x.lower() or 'load_flow' in x.lower()]
print(f)
for x in f:
    try: r=x(run); print('ok')
    except Exception: traceback.print_exc()
from services.results.economics_by_carrier import compute_economics_by_carrier as E
e=E(n,cfg,d['ll'],result_df=rdf)['by_carrier']
for c in e: print(c,e[c]['lcoe_eur_per_mwh'],e[c]['dispatch_gwh'],e[c]['capex_meur'])
from services.results.cost_breakdown import compute_cost_breakdown
cb=compute_cost_breakdown(n,cfg); print({k:v for k,v in cb.items() if not isinstance(v,(list,dict))}); print(cb['by_component'])
