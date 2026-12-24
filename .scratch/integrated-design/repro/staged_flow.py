# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 43): two lines, the second built in 2040; one flow over all periods against one flow per period.
import pypsa, pandas as pd, logging; logging.disable(50)
def net():
    n=pypsa.Network(); n.set_investment_periods([2030,2040])
    n.set_snapshots(pd.MultiIndex.from_product([[2030,2040],pd.date_range('2030',periods=1,freq='h')],names=['period','timestep']))
    n.add('Bus',['a','b'],v_nom=33.)
    n.add('Generator','g',bus='a',control='Slack',p_nom=100,build_year=2025,lifetime=40)
    n.add('Load','l',bus='b',p_set=40.,q_set=0.)
    n.add('Line','old',bus0='a',bus1='b',r=.1,x=1.,s_nom=60,build_year=2030,lifetime=40)
    n.add('Line','new',bus0='a',bus1='b',r=.1,x=1.,s_nom=60,build_year=2040,lifetime=40)
    return n
n=net(); n.pf(); print('all at once\n',n.lines_t.p0.round(3),n.buses_t.v_mag_pu.round(4))
# one flow per period, only that period's parts
n=net(); act={c.name:c.static.active.copy() for c in n.components if 'active' in c.static}
for p in n.investment_periods:
    for c in n.components:
        if 'active' in c.static and len(c.static): c.static['active']=act[c.name]&c.get_active_assets(int(p)).reindex(c.static.index)
    sn=n.snapshots[n.snapshots.get_level_values(0)==p]
    try: r=n.pf(sn)
    except Exception as e: print(p,type(e),e)
    print(p,n.lines_t.p0.loc[sn].round(3).to_dict('records'),n.buses_t.v_mag_pu.loc[sn].round(4).to_dict('records'),r['converged'].values.ravel())
    for c in n.components:
        if c.name in act and len(c.static): c.static['active']=act[c.name]
print(pypsa.__version__)
