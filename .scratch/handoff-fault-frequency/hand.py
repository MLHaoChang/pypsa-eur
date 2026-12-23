import sys,math,importlib
from gridspine.ingest.campus import build_campus
from gridspine.static import campus_sc as C, island_sc as I
from tests.gridspine.test_campus import t
from tests.gridspine.test_island_one_solve import cable, diesel
new=sys.argv[1]=="new"
def rad(km,r):
    c={**cable("A","C",km),"r_ohm_per_km":t(r),"x_ohm_per_km":t(0.1)}
    return build_campus({"campus":{"name":"R","f_hz":50,"pcc":{"bus":"A","vn_kv":20.0,"vm_pu":t(1.0),"sk_max_mva":t(2500.0),"sk_min_mva":t(2000.0),"rx_max":t(.1),"rx_min":t(.1)},"buses":{"C":{"vn_kv":20.0}},"cables":{"F":c},"units":{"G":{**diesel(),"bus":"A"}}}})
for km,r in ((2,.0754),(5,.32),(10,.32)):
    d=C.campus_fault_levels(rad(km,r),set(),**({"end_of_fault":True} if new else {})).set_index("bus").loc["C"]
    print(sys.argv[1],km,r,round(d.ikss_max_ka,3),round(d.ikss_min_ka,3),round(d.get("ikss_min_end_ka",float("nan")),3))
from tests.gridspine.test_island_one_solve import one_bus
for km in (5.0,10.0,20.0):
    for tm in ("instantaneous","time_delayed"):
        q=I.relay_check(one_bus(km,1,0,0.1,tm)).iloc[0]; b=I.relay_check(one_bus(km,1,0,5.0,tm)).iloc[0]; print(sys.argv[1],"relay",km,tm,round(q.relay_ka,3),q.verdict,"| blind relay",round(b.relay_ka,3))
