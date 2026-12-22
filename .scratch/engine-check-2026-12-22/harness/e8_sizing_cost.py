# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import sys; sys.argv=sys.argv
from e8_sizing_common import *
import pandas as pd
cc=float(sys.argv[1]); H=24
n=tiny(cc,H)
n.set_snapshots(pd.date_range('2030-01-01',periods=H,freq='h')) if False else None
o=slr.run_sizing(n,T._config(),T._inputs(reduce=(sys.argv[2]=='final')),freeze_after=int(sys.argv[3]))
show(f'cc={cc} {sys.argv[2:]}',o)
S=o['library']['trafo']; f=o['final']
# route 2: same cuts; transformer extendable but pinned p_nom_min=p_nom_max=S: capital cost enters the objective
import types
real=slr._freeze
def pin(n,link,s):
    real(n,link,s); n.links.at[link,'p_nom_extendable']=True; n.links.at[link,'p_nom_min']=s; n.links.at[link,'p_nom_max']=s; n.links.at[link,'p_nom']=0.
slr._freeze=pin
u=[]; st={'round':1,'cuts':dict(f['cuts']),'frozen':{'trafo':S}}
r=slr.solve_once(n,T._config(),T._inputs(),st,reduce=False,undo=u)
m=r['network']
# route 3: hand sum of the lines from the solved network
w=m.snapshot_weightings.objective
opex=sum((c.dynamic.p.mul(m.get_switchable_as_dense(c.name,'marginal_cost')[c.dynamic.p.columns]).mul(w,axis=0)).sum().sum() for c in [m.components.generators])
print('RESULT shown final cost',round(f['cost_eur']),'pinned-with-capex',round(r['cost_eur']),'diff',round(r['cost_eur']-f['cost_eur']),'S*cc',S*cc,'r status',r['status'], 'p_nom_opt',m.links.p_nom_opt['trafo'])
