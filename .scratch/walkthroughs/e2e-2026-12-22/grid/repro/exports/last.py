# ruff: noqa: E402, E731, F403, F405, F811, F841
import logging
import warnings

warnings.filterwarnings("ignore")
logging.disable(50)
import pandapower as pp
import rt

print(rt.base().load.columns.tolist())
n = rt.base(trafo=dict(vn_lv_kv=22.0))
for c in n.load.columns:
    if c.startswith("const_z"):
        n.load[c] = 100.0
pp.runpp(n)
print(n.res_load.values.tolist())
rt.cmp("cz", n, (33,))
from gridspine.producers.campus import TIE_KM, TIE_R, TIE_X

for kv in (110, 220, 380):
    zb = kv**2 / 100
    print(kv, TIE_KM * TIE_R / zb, TIE_KM * TIE_X / zb, f"{TIE_KM * TIE_X / zb:.5f}")
