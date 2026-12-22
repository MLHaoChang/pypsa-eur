# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway: offer, search and figures of one template. From pypsa-gui/backend: PYTHONPATH=.:../.. python <this> eh_datacenter 8
import warnings,logging,time,sys,json
warnings.filterwarnings('ignore'); logging.disable(50)
import project_templates.eh_templates as T
from services.integrated_design import contracts as C
from services.integrated_design.reliability import fleet_of
from services.integrated_design.candidates import offer
from services.integrated_design.search import offers,search
from services.solver_service import SolverConfig
k=sys.argv[1]; n=T.BUILDERS[k](); t=time.time()
try: ic=json.load(open(f'project_templates/{k}/island_config.json'))
except OSError: ic=None
o=offer(n,SolverConfig(),ic)
for c in o.candidates: print(c.id,c.unit_size,c.max_units,round(c.capex_eur),round(c.annual_cost_eur),c.outage_rate,c.repair_h)
for l in o.left_out: print('-',l.text)
F=fleet_of(o.network,SolverConfig(),o.members); print(F.draws,F.notes,round(time.time()-t,1))
S=offers(o.candidates); r=search(S,F,3.0,int(sys.argv[2]))
for a,e in r.tried: print(dict(a.units.counts),round(a.capex_eur/1e6,2),'%.3f [%.3f %.3f]'%(e.mean,e.low,e.high),e.batches)
print(r.outcome,dict(r.chosen.units.counts),r.full_search,len(r.tried),'of',len(S),round(time.time()-t,1),'s')
