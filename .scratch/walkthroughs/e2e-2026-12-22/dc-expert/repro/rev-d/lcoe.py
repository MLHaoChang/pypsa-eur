"""LCOE denominator counts the generation of kept existing assets that the site-today baseline also has."""
import dataclasses, numpy as np
from ic import *
from services.finance.metrics import npv
m=r.metrics; tl=r.tl; rr=fin.cost_of_equity; k=np.arange(tl.n); d=(1+rr)**k
e=r.op.energy_mwh; num=m['lcoe_nominal_per_mwh']*float((sum(e.values())/d).sum())
print('removed by the baseline (the investment):',[f for f in case.flags if f.startswith('baseline_removed')])
pv={g:float((v/d).sum()) for g,v in e.items()}
for g,v in pv.items(): print(f'  PV energy {g:18s} {v:10.0f} MWh')
print('reported LCOE            ',m['lcoe_nominal_per_mwh'])
new=sum(v for g,v in pv.items() if '_new_' in g)
print('same numerator / new plant generation only:',num/new)
# the baseline's own generation of the owner's generators
b=base.network if hasattr(base,'network') else None
print([x for x in dir(base) if not x.startswith('_')])
# control: the kept PV halved / absent changes no cash flow of the investment, but the LCOE moves
for s in (0.0,2.0):
    c2=dataclasses.replace(case,templates=tuple(dataclasses.replace(t,energy_mwh={g:(x*s if g=='rooftop_pv' else x) for g,x in t.energy_mwh.items()}) for t in case.templates))
    r2=run_case(c2,pack); print(f'existing PV output x{s:g}: NPV',r2.metrics['project_post_tax_npv'],'LCOE',r2.metrics['lcoe_nominal_per_mwh'])
