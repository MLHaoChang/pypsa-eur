# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: BATTERY-RELIEF-2 in the data centre's worked example of ../spec.md, no load flow. While the grid connection is
# up, the batteries do not help the site; with the connection out, or behind a transformer that is out, they do.
# Run on claude/integrated-design-p0 @e8eef065 from pypsa-gui/backend: PYTHONPATH=.:../.. python <this> <args>
# argv: batches of 20,000 draws, generators of 10 MW, batteries of 5 MW, second transformer 0|1
import sys,warnings,logging,time
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, project_templates.eh_templates as T
from services.adequacy import mc
from services.integrated_design import contracts as C
from services.integrated_design.reliability import fleet_of
from services.solver_service import SolverConfig
B,NG,NB,F=(int(x) for x in sys.argv[1:5]); t=time.time()
n=T.BUILDERS['eh_datacenter'](); G=n.generators.loc['genset_new']; sb=n.storage_units.loc['bess_new']; r=1178.5; q=r/(65*8760+r)
n.links.loc['site_transformer',['outage_rate_value','mttr_hours']]=[q,r]; row=n.links.loc['site_transformer'].copy()
if F: n.add('Link','site_transformer_2',**{c:row[c] for c in('bus0','bus1','carrier','p_nom','efficiency','outage_rate_value','mttr_hours')})
for k in range(NG): n.add('Generator',f'cand_g{k}',**{c:G[c] for c in('bus','carrier','marginal_cost','efficiency','outage_rate_value','mttr_hours')},p_nom=10.)
for k in range(NB): n.add('StorageUnit',f'cand_b{k}',**{c:sb[c] for c in('bus','carrier','max_hours','efficiency_store','efficiency_dispatch','eh_bess_role') if c in sb},p_nom=5.)
for c in('generators','storage_units','links'): d=getattr(n,c); d['p_nom_extendable']=False; d['p_nom_opt']=d['p_nom']
imp=None; HELD=False; sample=mc._sample_capacity; plain=mc._PocketRun.dispatch
def with_import(units,H,draws,seed,*,groups=(),**k):
    global imp
    acc,parts=sample(units,H,draws,seed,groups=tuple(groups)+(frozenset(i for i,u in enumerate(units) if u.name=='link:grid_import'),),**k)
    imp=parts[-1]; return acc,parts[:-1]
def dispatch(self,h,deficit,*a):
    hold=np.where(imp[h]>0,np.maximum(deficit,0.),0.) if HELD else 0.
    return plain(self,h,deficit-hold,*a)+hold
mc._sample_capacity=with_import; mc._PocketRun.dispatch=dispatch
out=[]
for HELD in(False,True):
    fl=fleet_of(n,SolverConfig(),{'g':tuple(f'cand_g{k}' for k in range(NG)),'b':tuple(f'cand_b{k}' for k in range(NB))})
    e=fl(C.UnitSet({x:y for x,y in(('g',NG),('b',NB)) if y}),B); out.append('%s %.2f [%.2f %.2f]'%('held ' if HELD else 'today',e.mean,e.low,e.high))
print(f'second transformer {F} generators {NG} batteries {NB} draws {fl.draws*B}:',' | '.join(out),'| %.0f s'%(time.time()-t),flush=True)
