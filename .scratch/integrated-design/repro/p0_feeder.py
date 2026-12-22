# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: outage simulation with and without the site transformer. Run from pypsa-gui/backend: PYTHONPATH=.:../.. python <this> 20000
import warnings,logging,time,threading,sys,dataclasses
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, project_templates.eh_templates as T
from services.adequacy import mc, critical_feeders as cf
from services.adequacy.link_supply import loop_scope,fleet_side,assemble_fleet
from services.solver_service import SolverConfig
from services.adequacy.eh_stages import _critical_pockets
n=T.BUILDERS['eh_datacenter'](); cfg=SolverConfig()
NG,NB=4,6
for k in range(NG): n.add('Generator',f'cand_g{k}',**{c:n.generators.loc['genset_new',c] for c in('bus','carrier','marginal_cost','efficiency','outage_rate_value','mttr_hours')},p_nom=10.)
sb=n.storage_units.loc['bess_new']
for k in range(NB): n.add('StorageUnit',f'cand_b{k}',**{c:sb[c] for c in('bus','carrier','max_hours','efficiency_store','efficiency_dispatch','eh_bess_role')},p_nom=5.)
for c in('generators','storage_units','links'):
    d=getattr(n,c); d['p_nom_extendable']=False; d['p_nom_opt']=d['p_nom']
sc=loop_scope(n); inp=assemble_fleet(n,sc,side=fleet_side(n,sc),cfg=cfg)
print([ (u.name,u.q,u.mttr_hours) for u in inp.units],[s.name for s in inp.storage]); print('notes',inp.fleet_notes,'w',inp.weights[:2],inp.nyears,'peakres',inp.residual.max())
pk=_critical_pockets(n,sc,inp,cfg=cfg); specs=cf.mc_pocket_specs(n,sc.critical_feeders,pk,inp)
print('rows',sc.critical_feeders); print('pockets',[(p.name if hasattr(p,'name') else p.feeders,p.own_units,p.bound,p.sampled) for p in pk]); print('specs',[(s.name,s.feeders,s.units,s.stores) for s in specs])
gi=[i for i,u in enumerate(inp.units) if u.name.startswith('cand_g')]
D=int(sys.argv[1])
for tag,I in(('plate',inp),('pocket',dataclasses.replace(inp,pockets=specs))):
    if tag=='pocket' and not specs: continue
    for g,b in((0,0),(1,0),(2,0),(1,2),(4,6)):
        t=time.time(); l,e=mc.simulate(I,draws=D,seed=0,exclude=frozenset(gi[g:]),exclude_storage=frozenset(f'cand_b{k}' for k in range(b,NB)))
        print(tag,g,b,'%.3f +- %.3f'%(l.mean(),1.96*l.std(ddof=1)/D**.5),round(time.time()-t,2),'s',flush=True)
