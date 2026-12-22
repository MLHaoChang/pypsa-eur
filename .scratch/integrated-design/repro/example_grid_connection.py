# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: the data centre's worked example of ../spec.md with OUTAGE-DATA-4, no load flow. Grid connection: one 110 kV
# breaker (1/48 a year, 15 h) plus one transformer without a spare (1/65 a year, 1,178.5 h): 0.0362 a year, 18.44 h/yr,
# drawn as one unit with the mean repair time of 509 h. So rare that plain draws hardly see it: the rate is raised K times,
# and the mean difference to the same draws without it is divided by the ratio of the unavailabilities (GK A2: hours grow
# with the unavailability, not the rate; K 40 gives 36.97).
# Run on claude/integrated-design-p0 @e8eef065 from pypsa-gui/backend: PYTHONPATH=.:../.. python <this> <args>
# argv: batches of 20,000 draws, second site transformer 0|1, batteries of 5 MW, K, generators of 10 MW ...
import sys,warnings,logging,time
warnings.filterwarnings('ignore'); logging.disable(50)
import project_templates.eh_templates as T
from services.integrated_design import contracts as C
from services.integrated_design.reliability import fleet_of
from services.solver_service import SolverConfig
B,F,NB=(int(x) for x in sys.argv[1:4]); K=float(sys.argv[4]); GS=[int(x) for x in sys.argv[5:]]; r=1178.5; q=r/(65*8760+r)
LAM=1/48+1/65; U=15/48+r/65; NG=max(GS)
def fleet(k):
    n=T.BUILDERS['eh_datacenter'](); G=n.generators.loc['genset_new']; sb=n.storage_units.loc['bess_new']; X='site_transformer'
    n.links.loc[X,['outage_rate_value','mttr_hours']]=[q,r]; row=n.links.loc[X].copy()
    u=U*k/8760; n.links.loc['grid_import',['outage_rate_value','mttr_hours']]=[u/(1+u),U/LAM]
    if F: n.add('Link',X+'_2',**{c:row[c] for c in('bus0','bus1','carrier','p_nom','efficiency','outage_rate_value','mttr_hours')})
    for j in range(NG): n.add('Generator',f'cand_g{j}',**{c:G[c] for c in('bus','carrier','marginal_cost','efficiency','outage_rate_value','mttr_hours')},p_nom=10.)
    for j in range(NB): n.add('StorageUnit',f'cand_b{j}',**{c:sb[c] for c in('bus','carrier','max_hours','efficiency_store','efficiency_dispatch','eh_bess_role') if c in sb},p_nom=5.)
    for c in('generators','storage_units','links'): d=getattr(n,c); d['p_nom_extendable']=False; d['p_nom_opt']=d['p_nom']
    M={'g':tuple(f'cand_g{j}' for j in range(NG)),'b':tuple(f'cand_b{j}' for j in range(NB)),'f':(X+'_2',) if F else ()}
    return fleet_of(n,SolverConfig(),{k:v for k,v in M.items() if v})
Q=lambda k: U*k/8760/(1+U*k/8760)
D=Q(K)/Q(1)
never,often=fleet(1e-9),fleet(K)
for g in GS:
    t=time.time(); s=C.UnitSet({k:v for k,v in(('g',g),('b',NB),('f',F)) if v}); a,b=never(s,B),often(s,B)
    m=a.mean+(b.mean-a.mean)/D; sa,sb_=(a.high-a.mean),(b.high-b.mean); h=(sa**2+(sa**2+sb_**2)/D**2)**.5
    print(f'transformers {F+1} generators {g} batteries {NB} draws {never.draws*B} K {K:g} ratio {D:.2f}: {m:.2f} [{m-h:.2f} {m+h:.2f}] | grid never out {a.mean:.3f} | {time.time()-t:.0f} s',flush=True)
