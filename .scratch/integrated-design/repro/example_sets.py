# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: the worked examples of ../spec.md. Every offered set simulated on one maximal fleet, without load flow.
# argv: template, draws, MW per generator, most generators, MW per battery, most batteries, feeder link, its q, its repair h, feeders 1|2
import sys,warnings,logging,time,dataclasses
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, project_templates.eh_templates as T
from services.adequacy import mc, critical_feeders as cf
from services.adequacy.link_supply import loop_scope,fleet_side,assemble_fleet
from services.solver_service import SolverConfig
from services.adequacy.eh_stages import _critical_pockets
a=sys.argv; tid,D=a[1],int(a[2]); GM,NG,BM,NB=float(a[3]),int(a[4]),float(a[5]),int(a[6]); L,q,r,F=a[7],float(a[8]),float(a[9]),int(a[10])
n=T.BUILDERS[tid](); g='genset_new' if 'genset_new' in n.generators.index else 'diesel_new'; G=n.generators.loc[g]; sb=n.storage_units.loc['bess_new']
print('##',a[1:],'costs',{k:G.get(k) for k in('capital_cost','overnight_cost')},{k:sb.get(k) for k in('capital_cost','overnight_cost','max_hours')})
if L!='-':
    n.links.loc[L,['outage_rate_value','mttr_hours']]=[q,r]
    if F==2: row=n.links.loc[L].copy(); n.add('Link',L+'_2',**{c:row[c] for c in('bus0','bus1','carrier','p_nom','efficiency','outage_rate_value','mttr_hours') if c in row})
for k in range(NG): n.add('Generator',f'cand_g{k}',**{c:G[c] for c in('bus','carrier','marginal_cost','efficiency','outage_rate_value','mttr_hours')},p_nom=GM)
for k in range(NB): n.add('StorageUnit',f'cand_b{k}',**{c:sb[c] for c in('bus','carrier','max_hours','efficiency_store','efficiency_dispatch','eh_bess_role') if c in sb},p_nom=BM)
for c in('generators','storage_units','links'): d=getattr(n,c); d['p_nom_extendable']=False; d['p_nom_opt']=d['p_nom']
cfg=SolverConfig(); sc=loop_scope(n); inp=assemble_fleet(n,sc,side=fleet_side(n,sc),cfg=cfg); pk=_critical_pockets(n,sc,inp,cfg=cfg); sp=cf.mc_pocket_specs(n,sc.critical_feeders,pk,inp)
print('feeders',[(x['name'],x['model'],x.get('q')) for x in sc.critical_feeders],'sampled pockets',[(s.name,s.feeders) for s in sp],'bounds',[getattr(p,'bound',None) for p in pk])
gi=[i for i,u in enumerate(inp.units) if u.name.startswith('cand_g')]; I=dataclasses.replace(inp,pockets=sp) if sp else inp
for b in range(NB+1):
    out=[]
    for k in range(NG+1):
        l,e=mc.simulate(I,draws=D,seed=0,exclude=frozenset(gi[k:]),exclude_storage=frozenset(f'cand_b{j}' for j in range(b,NB))); out.append('%.2f±%.2f'%(l.mean(),1.96*l.std(ddof=1)/D**.5))
    print('batteries',b,'| by generators 0..%d:'%NG,' '.join(out),flush=True)
