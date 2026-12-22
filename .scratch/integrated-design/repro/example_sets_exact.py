# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: the worked examples of ../spec.md with P0's Fleet (known feeder share exact), without load flow.
# Run on claude/integrated-design-p0 @e8eef065 from pypsa-gui/backend: PYTHONPATH=.:../.. python <this> <args>
# argv: template, batches, MW per generator, most generators, MW per battery, most batteries, feeder link, failures a year, repair h, second feeder 0|1
import sys,warnings,logging,time
warnings.filterwarnings('ignore'); logging.disable(50)
import project_templates.eh_templates as T
from services.integrated_design import contracts as C
from services.integrated_design.reliability import fleet_of
from services.solver_service import SolverConfig
a=sys.argv; tid,B=a[1],int(a[2]); GM,NG,BM,NB=float(a[3]),int(a[4]),float(a[5]),int(a[6]); L,lam,r,F=a[7],float(a[8]),float(a[9]),int(a[10])
q=r/(8760/lam+r); t=time.time()
n=T.BUILDERS[tid](); g='genset_new' if 'genset_new' in n.generators.index else 'diesel_new'; G=n.generators.loc[g]; sb=n.storage_units.loc['bess_new']
n.links.loc[L,['outage_rate_value','mttr_hours']]=[q,r]
if F: row=n.links.loc[L].copy(); n.add('Link',L+'_2',**{c:row[c] for c in('bus0','bus1','carrier','p_nom','efficiency','outage_rate_value','mttr_hours') if c in row})
for k in range(NG): n.add('Generator',f'cand_g{k}',**{c:G[c] for c in('bus','carrier','marginal_cost','efficiency','outage_rate_value','mttr_hours')},p_nom=GM)
for k in range(NB): n.add('StorageUnit',f'cand_b{k}',**{c:sb[c] for c in('bus','carrier','max_hours','efficiency_store','efficiency_dispatch','eh_bess_role') if c in sb},p_nom=BM)
for c in('generators','storage_units','links'): d=getattr(n,c); d['p_nom_extendable']=False; d['p_nom_opt']=d['p_nom']
M={'g':tuple(f'cand_g{k}' for k in range(NG)),'b':tuple(f'cand_b{k}' for k in range(NB))}
if F: M['f']=(L+'_2',)
fl=fleet_of(n,SolverConfig(),M)
print('##',a[1:],'q %.6f = %.2f h/yr'%(q,q*8760),'draws',fl.draws*B,'notes',fl.notes,'pockets',[(p.name,p.feeders) for p in fl.pockets])
for f in range(F+1):
  for b in range(NB+1):
    out=[]
    for k in range(NG+1):
        e=fl(C.UnitSet({x:y for x,y in(('g',k),('b',b),('f',f)) if y}),B); out.append('%.2f [%.2f %.2f]'%(e.mean,e.low,e.high)+' '.join('+'.join(c.types if hasattr(c,'types') else [str(c)])[:0] for c in e.causes))
    print('second feeder',f,'batteries',b,'| generators 0..%d:'%NG,'  '.join(out),flush=True)
print('%.0f s'%(time.time()-t))
