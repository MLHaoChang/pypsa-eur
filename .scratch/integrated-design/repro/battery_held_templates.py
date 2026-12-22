# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: which shipped templates change under BATTERY-RELIEF-2 (issue 31). Outage simulation only: no feeder pockets, no grid area.
# "held": no battery help while the import Link is up. Run on master from pypsa-gui/backend: PYTHONPATH=.:../.. python <this> <args>
# argv: template shipped|solved draws [MW of genset_new, MW of bess_new: data centre only]. Three rules on services.adequacy.link_supply.sampled_fleet (no feeder pockets).
import sys,warnings,logging,time; warnings.filterwarnings('ignore'); logging.disable(50)
import tests.conftest  # same local test settings as the suite
import numpy as np
import project_templates.eh_templates as T
from services.adequacy.link_supply import sampled_fleet
from services.adequacy import mc
from routers.projects import _solver_config_from_dict
tid,mode,D=sys.argv[1],sys.argv[2],int(sys.argv[3]); t=time.time()
n=T.BUILDERS[tid](); n=n[0] if isinstance(n,tuple) else n
cfg=_solver_config_from_dict(T.solver_config(tid))
if mode=='solved':
    from services.solver_service import run_simulation
    import queue,threading,pathlib
    import routers.simulation as R
    from services.pypsa_service import PyPSAService
    from services.solver import island as I
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config
    from tests.conftest import install_network_into_backend
    q=pathlib.Path('project_templates')/tid/SIDECAR_NAME
    if q.exists():
        isl_=load_island_config(q); isl_['cuts']=[]; I.load_project_island=lambda: isl_
    install_network_into_backend(n); R._state['solver_config']=cfg; n=PyPSAService.get_network()
    print('solve:',run_simulation(cfg,n,PyPSAService.get_lock(),threading.Event(),queue.SimpleQueue(),state_update=lambda **k:None))
    print({k:round(float(v),1) for c in('generators','storage_units','links') for k,v in getattr(n,c).p_nom_opt.items() if '_new' in k or 'bess' in k})
if len(sys.argv)>5:
    n.generators.loc['genset_new','p_nom'],n.storage_units.loc['bess_new','p_nom']=float(sys.argv[4]),float(sys.argv[5])
    for d_ in(n.generators,n.storage_units,n.links): d_['p_nom_extendable']=False; d_['p_nom_opt']=d_['p_nom']
inp=sampled_fleet(n,keep_zero_capacity=True,cfg=cfg) if mode=='shipped' else sampled_fleet(n,cfg=cfg)
H=inp.residual.size
print('##',tid,mode,'H',H,'nyears',inp.nyears,'units',[(u.name,round(float(u.capacity_mw),1),float(u.q)) for u in inp.units][:14])
print('storage',[(s.name,round(s.p_nom_mw,2),round(s.e_nom_mwh,2)) for s in inp.storage]); print('notes',inp.fleet_notes)
st=mc.sample_unit_states(inp.units,H,D,1,periods=inp.periods,common_cause=inp.common_cause)
def cap_of(u):
    c=getattr(u,'capacity_series',None); return np.full(H,float(u.capacity_mw)) if c is None else np.asarray(c)
caps=[cap_of(u) for u in inp.units]; links=set(getattr(inp,'supply_links',()) or ()); 
isl=[i for i,u in enumerate(inp.units) if 'import' in u.name or 'tie' in u.name]
full=sum(caps) if caps else np.zeros(H)
chk=mc.simulate(inp,draws=D,seed=1)[0].mean() if inp.units else 0; print('mc.simulate, hours on the horizon: %.4f'%chk)
res={}
for rule in('today','held','held_but_planned','no_battery'):
    out=[]
    for label,a,b in inp.periods:
        stores=mc._active_storage(inp,rule!='no_battery',())
        nS,p,e,es,ed=mc.block_store_arrays(stores,a,b,any_series=any(s.capacity_series is not None for s in stores))
        soc=np.repeat((e*1.0)[:,None],D,axis=1) if nS else np.zeros((0,D)); L=np.zeros(D);E=np.zeros(D)
        for h in range(a,b):
            c=sum(caps[i][h]*st[i][:,h] for i in range(len(caps))) if caps else np.zeros(D)
            d=inp.residual[h]-c
            if nS:
                order=np.argsort(soc,axis=0,kind='stable'); hold=np.zeros(D)
                if rule.startswith('held') and isl:
                    up=np.any([st[i][:,h]&(caps[i][h]>0) for i in isl],axis=0); need=np.maximum(d,0)
                    planned=max(inp.residual[h]-full[h],0.) if rule=='held_but_planned' else 0.
                    hold=np.where(up,np.maximum(need-planned,0),0)
                d=mc._dispatch(d-hold,soc,p,e,es,ed,order)+hold
            s=d>mc.SHORTFALL_TOL; L+=inp.weights[h]*s; E+=inp.weights[h]*np.maximum(d,0)
        ny=inp.weights[a:b].sum()/8760
        if rule=='today': res[label]=L.mean()
        out.append('%s: %.2f±%.2f h/yr %.1f MWh/yr'%(label,L.mean()/ny,1.96*L.std()/ny/D**.5,E.mean()/ny))
    print('%-17s'%rule,' | '.join(out),flush=True)
print('this loop, the same: %.4f'%sum(res.values()))
print('import units',[inp.units[i].name for i in isl],'%.0f s'%(time.time()-t))
