import json,sys
S="/tmp/claude-0/s/229233188968/scratchpad/rec/"
N={"eh_datacenter":"Data centre","eh_datacenter_staged":"Data centre, staged","eh_microgrid":"Microgrid","eh_microgrid_staged":"Microgrid, staged","eh_h2_hub":"Hydrogen hub","eh_h2_hub_staged":"Hydrogen hub, staged","eh_ammonia_staged":"Ammonia, staged","eh_concentrator_staged":"Concentrator, staged","eh_ipp_hybrid":"Hybrid plant"}
a,b=sys.argv[1:]
def g(w,t):
    r=json.load(open(S+f"{w}-{t}.json")); p=((r["report"]["sections"].get("certification") or {}).get("payload") or {})
    if p.get("lole_ci") is None: return "no figure","no figure"
    y=p.get("horizon_years") or 1; f=lambda x:f"{x:.3g}"
    v={"pass":"pass","fail":"fail","inconclusive":"not decided"}.get(p.get("verdict"),"no goal set")
    return f"{f(p['lole_h_per_year'])} ({f(p['lole_ci'][0]/y)} to {f(p['lole_ci'][1]/y)})",v
print("| Template | Hours short per year, before (95 % range) | After | Verdict |\n|---|---|---|---|")
for t,n in N.items():
    x,v=g(a,t); y,w=g(b,t); print(f"| {n} | {x} | {'the same' if x==y else y} | {v+', before and after' if v==w and v!='no figure' else 'none' if v==w else v+' → **'+w+'**'} |")
