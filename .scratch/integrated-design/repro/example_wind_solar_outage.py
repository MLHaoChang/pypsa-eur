# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: failures of wind and solar beside the shared fuel store in the microgrid's worked example of ../spec.md, no load flow.
# The store takes out every diesel at once: library fuel_storage_onsite, 0.05 failures a year, 24 h (judgement).
# So rare that plain draws hardly see it: the rate is raised K times and the mean difference to the same draws without
# it is divided by the ratio of the unavailabilities (K 40: 39.8). Batteries start every week full, as everywhere in P0.
# Run on claude/integrated-design-p0 @e8eef065 from pypsa-gui/backend: PYTHONPATH=.:../.. python <this> <args>
# argv: batches of 20,000 draws, diesels of 3 MW, batteries of 3 MW, second feeder 0|1, K, share of time out and hours per
# failure of the wind turbines (6 MW, all at once), the same of the solar plant (12 MW, all at once)
import sys,warnings,logging,time,dataclasses
warnings.filterwarnings('ignore'); logging.disable(50)
import numpy as np, project_templates.eh_templates as T
from services.adequacy import mc
from services.adequacy.common_cause import SharedEvent
from services.integrated_design import contracts as C
from services.integrated_design.reliability import fleet_of
from services.solver_service import SolverConfig
B,NG,NB,F=(int(x) for x in sys.argv[1:5]); K=float(sys.argv[5]); t=time.time()
n=T.BUILDERS['eh_microgrid']()
for g,a in (('wind_turbines',6),('pv_plant',8)): n.generators.loc[g,['outage_rate_value','mttr_hours']]=[float(x) for x in sys.argv[a:a+2]]
G=n.generators.loc['diesel_new']; sb=n.storage_units.loc['bess_new']; L='hospital_feeder'; r=94.6; q=r/(8760*48.6+r)
n.links.loc[L,['outage_rate_value','mttr_hours']]=[q,r]; row=n.links.loc[L].copy()
if F: n.add('Link',L+'_2',**{c:row[c] for c in('bus0','bus1','carrier','p_nom','efficiency','outage_rate_value','mttr_hours')})
for k in range(NG): n.add('Generator',f'cand_g{k}',**{c:G[c] for c in('bus','carrier','marginal_cost','efficiency','outage_rate_value','mttr_hours')},p_nom=3.)
for k in range(NB): n.add('StorageUnit',f'cand_b{k}',**{c:sb[c] for c in('bus','carrier','max_hours','efficiency_store','efficiency_dispatch','eh_bess_role') if c in sb},p_nom=3.)
for c in('generators','storage_units','links'): d=getattr(n,c); d['p_nom_extendable']=False; d['p_nom_opt']=d['p_nom']
M={'g':tuple(f'cand_g{k}' for k in range(NG)),'b':tuple(f'cand_b{k}' for k in range(NB)),'f':(L+'_2',) if F else ()}; M={k:v for k,v in M.items() if v}
fl=fleet_of(n,SolverConfig(),M); base=fl(C.UnitSet({k:len(v) for k,v in M.items()}),B)
di=set(n.generators.index[n.generators.carrier=='diesel'])
mem=tuple(i for i,u in enumerate(fl.inputs.units) if any(u.name==x or u.name.startswith(x+' ') or u.name.startswith(x+'#') for x in di))
u=0.05*K*24/8760; ev=SharedEvent('fuel',u/(1+u),24.,mem)
def run(cc,k): return mc.simulate(dataclasses.replace(fl.inputs,pockets=(),common_cause=cc),draws=fl.draws,seed=np.random.SeedSequence(0,spawn_key=(k,)))[0]/fl.years
d=np.concatenate([run((ev,),k)-run((),k) for k in range(B)])/((u/(1+u))/(u/K/(1+u/K))); m,se=d.mean(),d.std(ddof=1)/d.size**.5
hi=1.96*(((base.high-base.mean)/1.96)**2+se**2)**.5; lo=1.96*(((base.mean-base.low)/1.96)**2+se**2)**.5
print(f'wind {sys.argv[6:8]} solar {sys.argv[8:10]} diesels +{NG} batteries +{NB} feeders {F+1} draws {fl.draws*B} K {K:g} units hit {[fl.inputs.units[i].name for i in mem]}: without {base.mean:.2f} [{base.low:.2f} {base.high:.2f}] | fuel store adds {m:.3f} +- {1.96*se:.3f} | total {base.mean+m:.2f} [{base.mean+m-lo:.2f} {base.mean+m+hi:.2f}] | {time.time()-t:.0f} s')
