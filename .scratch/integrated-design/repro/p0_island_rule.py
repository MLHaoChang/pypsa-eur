# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: which fixed sizes the template's own settings allow. Args: <scratch dir> a|b. Needs SECRET_KEY and DATABASE_URL set.
import warnings,logging,time,threading,queue,sys,json,shutil
warnings.filterwarnings('ignore'); logging.disable(50)
from pathlib import Path
import project_templates.eh_templates as T
from routers.projects import _solver_config_from_dict
from services.solver_service import run_simulation
from services.pypsa_service import PyPSAService; from services.project_context import ProjectContext
S=Path(sys.argv[1]); src=Path('project_templates/eh_datacenter')
def go(tag,sizes,**kw):
    W=S/('v_'+tag); shutil.rmtree(W,ignore_errors=True); shutil.copytree(src,W)
    n=T.BUILDERS['eh_datacenter'](); IC=json.load(open(W/'island_config.json')); r=IC['requirements']
    for c,v in sizes.items():
        df=n.generators if c in n.generators.index else n.storage_units
        if v is None: continue
        if v>0: df.loc[c,['p_nom_min','p_nom_max']]=v
        else:
            n.remove('Generator' if df is n.generators else 'StorageUnit',c); IC['units'].pop(c,None)
            r['ride_through_storage']=[x for x in r.get('ride_through_storage',[]) if x!=c]
            if not r['ride_through_storage']: r.pop('ride_through_storage')
    json.dump(IC,open(W/'island_config.json','w'))
    d=json.load(open(W/'solver_config.json')); d.update(kw); cfg=_solver_config_from_dict(d)
    Q=queue.SimpleQueue(); t=time.time()
    with PyPSAService.solving_context(ProjectContext(network=n,storage_dir=str(W),network_revision=0)):
        out=run_simulation(cfg,n,threading.RLock(),threading.Event(),Q)
    print(tag,out,round(time.time()-t,1),{**n.generators.p_nom_opt.round(2).to_dict(),**n.storage_units.p_nom_opt.round(2).to_dict()} if out[0]=='ok' else [str(x)[:260] for x in iter(lambda:Q.get() if not Q.empty() else None,None) if any(w in str(x) for w in('sland','WARN','nfeas'))][:6],flush=True)
if sys.argv[2]=='a':
    d=json.load(open(src/'solver_config.json')); print({k:v for k,v in d.items() if v not in(None,[],{},False) and k not in('commercial','finance','finance_assumed')})
    go('shipped',{}); go('g20',{'genset_new':20.}); go('g20_nosm',{'genset_new':20.,'bess_smoothing_new':0})
else:
    go('g20_nobess',{'genset_new':20.,'bess_new':0}); go('g20b10',{'genset_new':20.,'bess_new':10.}); go('nosm',{'bess_smoothing_new':0}); go('none',{'genset_new':0,'bess_new':0,'bess_smoothing_new':0})
