import pickle,json
for t in("eh_ipp_hybrid","eh_datacenter","eh_microgrid"):
    o=pickle.load(open(f"/tmp/e5/out/{t}.pkl","rb")); f=o["cfg"]["finance"]; a=o["cfg"].get("finance_assumed") or {}
    fa=a if isinstance(a,dict) else {}
    print("==",t); print("  typed or template:",sorted(k for k,v in f.items() if v not in(None,[],{}))); print("  marked assumed:",sorted(fa)[:60]); 
    k=[x for x in f if f[x] not in(None,[],{}) and x not in fa]; print("  set without a mark:",k)
    if fa: x=next(iter(fa.items())); print("  example",str(x)[:300])
    p=o["report"].get("report",o["report"])["sections"]["project"]["payload"]; print("  report payload keys about sources:",[k for k in p if any(s in k for s in("assum","source","input","basis","money"))])
