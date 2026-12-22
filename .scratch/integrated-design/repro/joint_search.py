# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway check of the search in ../spec.md: cost order plus dominance cuts against brute force, copper plate only
# (no load flow, no feeders). Run from pypsa-gui/backend with PYTHONPATH=.:../.. ; prints, asserts one thing.
import itertools,sys,time,warnings,logging
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, project_templates.eh_templates as T
from services.adequacy import mc
from services.adequacy.link_supply import loop_scope,fleet_side,assemble_fleet
from services.solver_service import SolverConfig
DR=int(sys.argv[2]) if len(sys.argv)>2 else 4000
tid=sys.argv[1]; G,B,ug,ub=dict(eh_datacenter=('genset_new','bess_new',5.,5.),eh_microgrid=('diesel_new','bess_new',1.,1.))[tid]
NG,NB=6,6
n=T.BUILDERS[tid]()
ann=lambda on,life,fom,r=.07: on*r/(1-(1+r)**-life)+fom
cg=ann(n.generators.overnight_cost[G],n.generators.lifetime[G],n.generators.fom_cost[G]); cb=n.storage_units.capital_cost[B]
# the maximal fleet: every candidate unit is its own unit with its own outage path
for k in range(NG): n.add('Generator',f'cand_g{k}',**{c:n.generators.loc[G,c] for c in('bus','carrier','marginal_cost','efficiency','outage_rate_value','mttr_hours')},p_nom=ug)
for k in range(NB): n.add('StorageUnit',f'cand_b{k}',bus=n.storage_units.bus[B],carrier='battery',p_nom=ub,max_hours=n.storage_units.max_hours[B],efficiency_store=n.storage_units.efficiency_store[B],efficiency_dispatch=n.storage_units.efficiency_dispatch[B])
for c in('generators','storage_units','links'):
    d=getattr(n,c); d['p_nom_extendable']=False; d['p_nom_opt']=d['p_nom']
sc=loop_scope(n); inp=assemble_fleet(n,sc,side=fleet_side(n,sc),cfg=SolverConfig())
gi=[i for i,u in enumerate(inp.units) if u.name.startswith('cand_g')]
names=[s.name for s in inp.storage]
print('##',tid,'units',len(inp.units),'storage',names,'EUR/MW/a genset %.0f bess %.0f'%(cg,cb))
import inspect
src=inspect.getsource(mc._active_storage); evals=0; memo={}
def lole(g,b):
    global evals
    if (g,b) not in memo:
        evals+=1
        l,e=mc.simulate(inp,draws=DR,seed=0,exclude=frozenset(gi[g:]) if 'exclude' else 0,exclude_storage=frozenset(f'cand_b{k}' for k in range(b,NB)))
        memo[g,b]=(l.mean(),1.96*l.std(ddof=1)/DR**.5,e.mean())
    return memo[g,b]
t=time.time(); grid={(g,b):lole(g,b) for g in range(NG+1) for b in range(NB+1)}; tb=time.time()-t
print('LOLE h/yr, rows genset units 0..%d, columns battery units'%NG)
for g in range(NG+1): print('  ',' '.join('%6.2f'%grid[g,b][0] for b in range(NB+1)))
mono=all(grid[g,b][0]>=grid[min(g+1,NG),b][0]-1e-9 and grid[g,b][0]>=grid[g,min(b+1,NB)][0]-1e-9 for g,b in grid); print('monotone',mono,'brute',len(grid),'evals',round(tb,1),'s')
cost=lambda d:d[0]*ug*cg+d[1]*ub*cb
for goal in (10,3,1,.3):
    ok=[d for d in grid if grid[d][0]<=goal]; best=min(ok,key=cost) if ok else None
    memo.clear(); evals=0; cuts=[]; found=None
    for d in sorted(grid,key=cost):                      # the MILP master stands here
        if any(d[0]<=c[0] and d[1]<=c[1] for c in cuts): continue
        if lole(*d)[0]<=goal: found=d; break
        c=list(d)                                        # grow the miss as far as it still misses: a stronger cut
        for i in (0,1):
            while c[i]<(NG,NB)[i]:
                c[i]+=1
                if lole(*c)[0]<=goal: c[i]-=1; break
        cuts.append(tuple(c))
    print('goal',goal,'h/yr: brute',best,'search',found,'evals',evals,'cost kEUR/a',round(cost(found)/1e3) if found else None,'LOLE %.2f +- %.2f EUE %.1f'%grid[found] if found else '')
    assert found==best or cost(found)==cost(best)
