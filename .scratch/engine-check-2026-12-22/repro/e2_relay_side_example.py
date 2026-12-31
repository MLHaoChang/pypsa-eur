# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import sys
# E2-24: the 2 MVA example of #3276. Usage: PYTHONPATH=<worktree> python <this file> <worktree> old|new  (old: a worktree without the field `side`)
sys.path.insert(0,sys.argv[1])
from tests.gridspine.test_campus import t
from tests.gridspine.test_island_relays import feeder
from gridspine.ingest.campus import build_campus
from gridspine.static import island_sc as I, island_sc_seq as Q
for side in ([None] if sys.argv[2]=="old" else ["hv","lv",None]):
    s=feeder([],genset_at_a=True,b_unit=None); c=s["campus"]; c["buses"]["LV"]={"vn_kv":0.4}
    c["transformers"]={"T":{"hv_bus":"B","lv_bus":"LV","sn_mva":t(2.0),"vn_hv_kv":t(20.0),"vn_lv_kv":t(0.4),"vk_percent":t(6.0),"vkr_percent":t(1.0),"pfe_kw":t(0.0),"i0_percent":t(0.0),"vector_group":"Dyn5","earthing_lv":"solid"}}
    c["relays"]=[{"name":"R","branch":"T","fault_bus":"LV","timing":"instantaneous","t_min_s":t(0.02),"i_pickup_ka":t(1.0,"datasheet"),"i_pickup_e_ka":t(1.0,"datasheet"),**({"side":side} if side else {})}]
    k=build_campus(s); r=I.relay_check(k).iloc[0]; e=Q.earth_fault_relay_check(k).iloc[0]
    print(side, round(r.relay_ka,4), r.verdict, round(r.grid_to_island,3), "|", round(e.relay_e_ka,3), e.verdict)
