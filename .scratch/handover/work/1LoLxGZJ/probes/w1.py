src=open(__import__("sys").argv[1]).read().split("for k,cap,smin,kw in")[0]; exec(src)
def tight(smax):
    n=net("ring",20.); n.lines.loc["new","s_nom_max"]=smax; return n
for smax in (2.0,2.4,3.0):
  for kw in ({},{"process_uc":"relaxed"},{"process_uc":"real_only"}):
    try:
        n,st,_,L=_run(tight(smax),**kw); r=V.applied_record_of(n) or {}; ok=st[0]=="ok"
        print("Q",smax,kw,st,round(n.objective,1) if ok else None,round(n.lines.s_nom_opt["new"],2) if ok else None,sorted(set(n.links_t.p0.hb.round(1))) if ok else None,{x:r.get(x) for x in("plan_method","plan_why")})
    except Exception as e: print("Q",smax,kw,"EXC",type(e).__name__,str(e)[:300])
    try: print("  L",[l for l in L if "Process units" in l or "FAIL" in l or "rror" in l][-3:])
    except Exception: pass
