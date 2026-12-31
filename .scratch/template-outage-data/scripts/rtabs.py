# ruff: noqa
import json,glob,sys
for f in sorted(glob.glob(f"/tmp/measure/m/tab/{sys.argv[1]}.*.json")):
    d=json.load(open(f)); print("==",f.split(".",1)[1][:-5])
    for k in ("coupling_loop","margin_loop"):
        v=d.get(k)
        if not v: continue
        if v["code"]!=200: 
            x=v["st"]["detail"]; print("  ",k,v["s"],"s REFUSED",(x.get("message") if isinstance(x,dict) else x)[:330])
        else:
            r=v["st"]; z=r.get("result") or {}
            print("  ",k,v["s"],"s",r["status"],z.get("status"),(z.get("verdict") or z.get("message") or z.get("reason") or str(list(z)[:20])),r.get("error"))
    v=d.get("mc")
    if v and v["code"]!=200: print("  mc",v["st"])
    elif v:
        r=v["st"].get("result") or {}; g=r.get("goal") or {}; a=r.get("assumed_ranges") or {}
        c=lambda k:(a.get(k) or {}).get("lole_h_per_year")
        print("   mc",v["s"],"s",v["st"]["status"],v["st"].get("error"),g.get("verdict"),"good",c("good_case"),"bad",c("bad_case"),"by",a.get("cause"),a.get("deciding"),"n",r.get("metrics",{}).get("n_samples"), (a.get("bad_case") or {}).get("period"))
