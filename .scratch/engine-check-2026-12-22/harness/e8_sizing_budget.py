# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
from e8_sizing_common import *
n=tiny(100000.,2)
def go(B):
    seen=[]
    def spy(*a,**kw):
        r=slr.solve_once(*a,**kw)
        if r.get('network') is not None:
            m=r['network']; c=m.model.constraints['capex_budget_0']
            seen.append((float(c.lhs.solution.sum()), m.links.p_nom_opt['trafo'], bool(m.links.p_nom_extendable['trafo'])))
        return r
    o=slr.run_sizing(n,T._config(capex_budget_per_period={'0':B}),T._inputs(reduce=False),freeze_after=1,solve=spy)
    return o,seen
o,s=go(1e12); show('slack',o); print('N',s)
from services.solver.objective import budget_coefficient
k,d=budget_coefficient(n,'Link','trafo',getattr(T._config(),'discount_rate',0.07)); print('N trafo upfront per MVA',k,d)
final_wo=s[-1][0]; full=final_wo+125*k
B=max(s[0][0],final_wo)*1.02
print('N round1 activity',s[0][0],'final without trafo',final_wo,'final true',full,'budget',B)
o,s=go(B); show(f'budget {B:.0f}',o); print('N',s,'true spend/budget',(s[-1][0]+(0 if s[-1][2] else 125*k))/B)
