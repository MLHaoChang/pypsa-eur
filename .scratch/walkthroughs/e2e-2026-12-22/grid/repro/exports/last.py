import warnings,logging; warnings.filterwarnings('ignore'); logging.disable(50)
import rt,pandapower as pp,rawlf
print(rt.base().load.columns.tolist())
n=rt.base(trafo=dict(vn_lv_kv=22.))
for c in n.load.columns:
    if c.startswith('const_z'): n.load[c]=100.
pp.runpp(n); print(n.res_load.values.tolist()); rt.cmp('cz',n,(33,))
from gridspine.producers.campus import TIE_KM,TIE_R,TIE_X,TIE_C
for kv in (110,220,380): zb=kv**2/100; print(kv,TIE_KM*TIE_R/zb,TIE_KM*TIE_X/zb,f'{TIE_KM*TIE_X/zb:.5f}')
