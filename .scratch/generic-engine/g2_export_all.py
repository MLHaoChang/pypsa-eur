"""G2 evidence: solve, draft and export one hour of a template (args: template id, out folder)."""
import sys, os, json, time, logging, pathlib, traceback
logging.disable(50)
import warnings; warnings.filterwarnings('ignore')
os.environ['TQDM_DISABLE']='1'
ROOT=pathlib.Path(__file__).resolve().parents[2]; B=ROOT/"pypsa-gui/backend"
sys.path[:0]=[str(B),str(B/'project_templates'),str(ROOT)]
os.chdir(B)
import pandas as pd
import eh_templates as T
from tests._year_base import build_for_solve
from gridspine.producers.campus import draft_campus
from gridspine.drivers import campus_study as cs
tid,out=sys.argv[1],pathlib.Path(sys.argv[2])/sys.argv[1]
out.mkdir(parents=True,exist_ok=True)
t=time.time()
nc=out/'network.nc'
if not nc.exists():
    n=build_for_solve(T,tid)
    st=n.optimize(solver_name='highs',log_to_console=False,**({"multi_investment_periods":True} if len(n.investment_periods) else {}))
    print(tid,'solve',st,n.objective,round(time.time()-t,1)); n.export_to_netcdf(str(nc))
T.write_sidecars(out,tid)
from services.adequacy.island_config import load_island_config, SIDECAR_NAME
d=cs.draft_from_project(nc,island=load_island_config(out/SIDECAR_NAME))
for u,s in d.spec['campus']['units'].items():
    if s['kind']=='load': print('  load',u,s['pypsa_name'],s['p_mw']['value'])
import shutil
run=out/'run'; shutil.rmtree(run,ignore_errors=True)
cs.prepare_campus(run,d.spec,nc)
h,_=cs.campus_tables(run)
p,hr=h.iloc[0][['period','hour']]
import json
from services import site_facts
from gridspine.producers.pypsa_nodal import load_solved_network
m=out/'eh_template.json'
kinds=site_facts.kinds_of_units(site_facts.kinds_by_name(json.loads(m.read_text()) if m.is_file() else None,load_solved_network(nc)),d.spec['campus']['units'])
b=cs.psse_campus(run,[(p,hr)],load_kinds=kinds)
for x in b:
    a=x.assignment; print(a[a.kind=='load'][['unit_id','status','note']].assign(note=lambda d:d.note.str[:60]).to_string())
    c=x.path/'dc_load_models.csv'; print('  csv units', pd.read_csv(c).unit_id.unique().tolist() if c.exists() else None)
print(tid,'done',round(time.time()-t,1))
