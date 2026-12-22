import numpy as np
from services.adequacy.critical_feeders import compose
from tests.test_adequacy_critical_feeders_compose import _res, Pocket
w=np.array([10.]*4+[20.]*4); z=lambda:{"lole_hours":0.0,"lole_ci":[0.0,0.0],"eue_mwh":0.0}
for ty in (str,int):
    o=compose(_res(0.0,(0.0,0.0),0.0,{ty(2030):z(),ty(2040):z()}),[Pocket(["h"],["f"],0.5,np.ones(8))],weights=w,periods=((ty(2030),0,4),(ty(2040),4,8)))
    print(ty.__name__,o['lole_hours'],{k:v['lole_hours'] for k,v in o['by_period'].items()})
