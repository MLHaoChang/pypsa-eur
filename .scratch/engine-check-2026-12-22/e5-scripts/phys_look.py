import pickle,json
o=pickle.load(open("/tmp/e5/e5n/out/ipp_phys.pkl","rb")); r=o["report"]
s=json.dumps(r); import re
print("all flags",[f for f in o["result"].flags]); 
def walk(x,p=""):
    if isinstance(x,dict):
        for k,v in x.items(): walk(v,p+"/"+k)
    elif isinstance(x,list):
        for i,v in enumerate(x): walk(v,p+f"[{i}]")
    elif isinstance(x,str) and re.search(r"ppa|twice|double|contract|market revenue",x,re.I) and len(x)>25: print(p,":",x[:300])
walk(r); print({k:(v if not isinstance(v,(dict,list)) else type(v).__name__) for k,v in o["/api/results/billing"].items()} if isinstance(o["/api/results/billing"],dict) else o["/api/results/billing"])
