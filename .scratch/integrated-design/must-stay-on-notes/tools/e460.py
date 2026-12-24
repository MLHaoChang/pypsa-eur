# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import numpy as np
from services.adequacy import mc
from services.adequacy.copt import CoptUnit
C=mc.ReliefControl(("grid",),1.0,0.0)
def chain(stream,u,H,draws,blocks,out,step_h=None):
    out[:]=True
    if u.name=="gen": out[int(24/DT):int(48/DT)]=False
mc._unit_chain=chain
def run(dt,cont,controls,order=False,hours=72):
    global DT; DT=dt; H=int(hours/dt)
    st=tuple(mc.StorageSpec(n,5.0,e,1.,1.,control=c) for n,e,c in controls)
    units=(CoptUnit(name="grid",capacity_mw=5.,q=.1,mttr_hours=24.),CoptUnit(name="gen",capacity_mw=3.,q=.1,mttr_hours=24.))
    load=np.full(H,8.0); a,b=int(24/dt),int(48/dt); load[a:b]=13.0
    x=mc.MCInputs(units=units,residual=load,weights=np.full(H,dt),periods=(("ALL",0,H),),storage=st,nyears=hours/8760,import_idx=(0,),step_h=np.full(H,dt) if cont else None)
    l,e=mc.simulate(x,draws=2,seed=0,initial_soc_frac=1.0); return round(l[0],3),round(e[0],2)
for name,cs in {"equal sizes, one with control":[("held",200.,None),("ctl",200.,C)],"control one 150 MWh":[("held",200.,None),("ctl",150.,C)],"control one 200, held 120":[("held",120.,None),("ctl",200.,C)],"both control":[("x",200.,C),("ctl",200.,C)],"both held":[("x",200.,None),("y",200.,None)]}.items():
    print(name); 
    for dt,cont in ((1,False),(1,True),(2,True),(3,True),(4,True),(.5,True)): print("   step",dt,"within" if cont else "whole",run(dt,cont,cs))
