"""Which shipped templates have a figure that E5-03, 05 or 06 changes."""
import pickle
for t in("eh_ipp_hybrid","eh_datacenter","eh_datacenter_staged","eh_microgrid","eh_microgrid_staged","eh_h2_hub","eh_h2_hub_staged","eh_ammonia_staged","eh_concentrator_staged"):
    o=pickle.load(open(f"/tmp/e5/out/{t}.pkl","rb")); n=o["net"]; c=o["case"]; e=c.inputs.escalation; F=lambda k:e.get(k)
    st={}; 
    for comp in("generators","links"):
        d=n[comp]
        for col in("start_up_cost","shut_down_cost","stand_by_cost","committable"):
            if col in d: 
                h=[a for a in d.index if d.at[a,col] and d.at[a,col]==d.at[a,col]]
                if h: st[comp,col]=h[:4]
    curves=[k for k in o["cfg"] if "fuel" in k and o["cfg"][k]]; meta=[k for k in n["meta"] if "fuel" in k or "curve" in k or "process" in k]
    vom={l.key.split(":")[-1]:round(l.amount) for T in c.templates for l in T.lines if l.stream=="vom" and l.amount}
    print(t,"| growth fuel",F("fuel"),"opex",F("opex"),"| running-cost lines",vom,"| commitment and starts",st,"| curves",curves,meta)
