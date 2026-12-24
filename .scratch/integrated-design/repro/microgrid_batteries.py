# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 38): the microgrids on the plan of the app, with both batteries able to fail, each 1,008 h/yr (GK A2). argv: mg | ms and the engines per type, e.g. "3,2".
import sys,io,contextlib
sys.path.insert(0,__import__('os').path.dirname(__import__('os').path.abspath(__file__))); what=sys.argv[1]; kinds=[int(x) for x in sys.argv[2].split(',')]; sys.argv=['x','none']
with contextlib.redirect_stdout(io.StringIO()): import engine_measures as e
import numpy as np
n=e.T.BUILDERS['eh_microgrid' if what=='mg' else 'eh_microgrid_staged']()
for y,pv,new in ([(None,12.0,[7.519])] if what=='mg' else [(2027,22.0,[6.39]),(2030,32.0,[12.78]),(2035,42.0,[15.43])]):
    L,G=n.loads_t.p_set,n.generators_t.p_max_pu
    if y: L,G=L.loc[y],G.loc[y]
    e.hosp=L['hospital_load'].to_numpy(float)/.98; e.load=L['residential'].to_numpy(float)+e.hosp; e.sun=G['pv_plant'].to_numpy(float)*pv; e.wind=G['wind_turbines'].to_numpy(float)*6
    st=tuple((i,) for i in range(len(kinds))); r={}
    for a in (0,1):
        for b in (0,1):
            P=6*a+new[0]*b; r[a,b]=e.total(kinds,.1231,478.0,e.HIGH,P=max(P,1e-6),E=max(4*P,1e-6),stores=st)[0][3]
    q=1008/8760; w=lambda a,b:(1-q if a else q)*(1-q if b else q)
    print(what,y,kinds,'both %.2f, only old %.2f, only new %.2f, none %.2f, mixed at 1008 h/yr each %.2f'%(r[1,1],r[1,0],r[0,1],r[0,0],sum(w(*k)*v for k,v in r.items())),flush=True)
