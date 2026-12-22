import pandas as pd, sys
sys.path.insert(0,"/home/user/pypsa-eur")
from gridspine.ingest.campus import build_campus
from gridspine.static.campus_flow import solve_cases,size_transformers,SizingCriteria
from tests.gridspine.test_campus import campus_spec
from tests.gridspine.test_campus_flow import rows,HOUR
from tests.gridspine.test_campus_compliance import inputs,report
camp=build_campus(campus_spec())
light=dict(HOUR,DC_LOAD=-20.0); 
for mw in (100,150,200,250,300,350):
    c=solve_cases(camp,rows(hour=dict(HOUR,DC_LOAD=-float(mw)),h=19)); print(mw,{k:v.converged for k,v in c.items()})
heavy=solve_cases(camp,rows(hour=dict(HOUR,DC_LOAD=-350.0),h=19))
s=size_transformers({(2030,7):solve_cases(camp,rows(hour=light)),(2030,19):heavy},camp,SizingCriteria())
print(s[["group","unit_rating_mva","max_s_intact_mva","required_unit_mva","adequate","unconverged_hours"]].to_string())
r=inputs()["reactive"]; r.loc[1,"converged"]=False
bus=inputs()["bus"]; tr=inputs()["trafo"]
row=report(reactive=r,bus=bus[bus.hour==1],trafo=tr[tr.hour==1],sizing=inputs()["sizing"].assign(adequate=True,required_unit_mva=36.,recommended_unit_mva=40.))
print(row[["status_as_is","value","limit","detail"]].to_string())
sc=pd.DataFrame([{"period":2030,"bus":"MV1","vn_kv":33.,"ikss_max_ka":28.,"ip_max_ka":70.,"rated_ka":25.,"adequate":False,"detail":"Ik'' 28 kA above the rated 25 kA"},
 {"period":2030,"bus":"LV1","vn_kv":0.4,"ikss_max_ka":45.,"ip_max_ka":95.,"rated_ka":50.,"adequate":True,"detail":"ok"}])
x=report(short_circuit=sc).loc["switchgear"]; print("switchgear row:",x.status_as_is,x.value,"kA against",x["limit"],"|",x.detail)
for mw in (110,115,120,130,140,150):
    c=solve_cases(camp,rows(hour=dict(HOUR,DC_LOAD=-float(mw)),h=19)); q=size_transformers({(2030,19):c},camp,SizingCriteria()).iloc[0]
    print("N1",mw,{k:v.converged for k,v in c.items()},"max_n1",round(q.max_s_n1_mva,1),"required",round(q.required_unit_mva,1),"recommended",q.recommended_unit_mva,"unconverged_hours",q.unconverged_hours)
