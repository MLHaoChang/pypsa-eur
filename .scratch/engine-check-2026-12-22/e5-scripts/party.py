import pickle,json,numpy as np
for t in("eh_h2_hub","eh_h2_hub_staged","eh_datacenter","eh_ammonia_staged"):
    try: o=pickle.load(open(f"/tmp/e5/out/{t}.pkl","rb"))
    except Exception as e: print(t,e); continue
    s=o["report"].get("report",o["report"])["sections"]; p=(s.get("participants") or {}).get("payload") or {}; print(t,p.get("structure"),p.get("owner"),p.get("party_npv"),getattr(o["case"],"party_scope",None), [c.get("type") for c in o["cfg"]["commercial"].get("value_flows",{}).get("flows",[])] if o["cfg"]["commercial"].get("value_flows") else None)
