# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: switchgear faults in the data centre's worked example of ../spec.md, two transformers, no load flow.
# Two switchgears that every supply path shares: SITE (dc_mv, takes out all load) and IT (it_bus, takes out the IT load).
# Library mv_switchgear: 0.0036 failures a year, 83 h each. So rare that plain draws hardly see one: the rate is raised K
# times, and the mean difference to the same draws without them is divided by K.
# Run on claude/integrated-design-p0 @e8eef065 from pypsa-gui/backend: PYTHONPATH=.:../.. python <this> <args>
# argv: batches of 20,000 draws, generators of 10 MW, batteries of 5 MW, K
import sys,warnings,logging,time,dataclasses
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, project_templates.eh_templates as T
from services.adequacy import mc
from services.integrated_design import contracts as C
from services.integrated_design.reliability import fleet_of
from services.solver_service import SolverConfig
B,NG,NB,K=int(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]),float(sys.argv[4]); t=time.time()
n=T.BUILDERS['eh_datacenter'](); G=n.generators.loc['genset_new']; sb=n.storage_units.loc['bess_new']; r=1178.5; q=r/(65*8760+r)
n.links.loc['site_transformer',['outage_rate_value','mttr_hours']]=[q,r]; row=n.links.loc['site_transformer'].copy()
n.add('Link','site_transformer_2',**{c:row[c] for c in('bus0','bus1','carrier','p_nom','efficiency','outage_rate_value','mttr_hours')})
for k in range(NG): n.add('Generator',f'cand_g{k}',**{c:G[c] for c in('bus','carrier','marginal_cost','efficiency','outage_rate_value','mttr_hours')},p_nom=10.)
for k in range(NB): n.add('StorageUnit',f'cand_b{k}',**{c:sb[c] for c in('bus','carrier','max_hours','efficiency_store','efficiency_dispatch','eh_bess_role') if c in sb},p_nom=5.)
for c in('generators','storage_units','links'): d=getattr(n,c); d['p_nom_extendable']=False; d['p_nom_opt']=d['p_nom']
fl=fleet_of(n,SolverConfig(),{'g':tuple(f'cand_g{k}' for k in range(NG)),'b':tuple(f'cand_b{k}' for k in range(NB))})
base=fl(C.UnitSet({x:y for x,y in(('g',NG),('b',NB)) if y}),B)
u=0.0036*K*83/8760; qs=u/(1+u); it=fl.pockets[0]; load=n.loads_t.p_set[['it_load','cooling','offices']].sum(axis=1).to_numpy(float)
site=mc.PocketSpec('site',(('SITE',qs,83.),),load); itb=mc.PocketSpec('it',(('IT',qs,83.),),it.load)
def run(p,k): return mc.simulate(dataclasses.replace(fl.inputs,pockets=p),draws=fl.draws,seed=np.random.SeedSequence(0,spawn_key=(k,)))[0]/fl.years
d1=[];d2=[]
for k in range(B): a=run((it,),k); d1.append(run((it,site),k)-a); d2.append(run((it,site,itb),k)-a)
print(f'generators {NG} batteries {NB} draws {fl.draws*B}: without {base.mean:.2f} [{base.low:.2f} {base.high:.2f}]',end='')
se0=(base.high-base.mean)/1.96
for name,d in(('SITE',d1),('SITE+IT',d2)):
    d=np.concatenate(d)/((u/(1+u))/(u/K/(1+u/K))); m,se=d.mean(),d.std(ddof=1)/d.size**.5; s=1.96*(se0**2+se**2)**.5
    print(f' | {name} adds {m:.3f} +- {1.96*se:.3f}, total {base.mean+m:.2f} [{base.mean+m-s:.2f} {base.mean+m+s:.2f}]',end='')
print(f' | 0.0036x83 = {0.0036*83:.3f} per switchgear | {time.time()-t:.0f} s')
