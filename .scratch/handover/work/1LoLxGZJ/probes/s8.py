import sys
src=open(sys.argv[1]).read()
try:
    import services.solver.real_starts
except Exception:
    src=src.replace("from services.solver import real_starts as RS, module_stages as MS","from services.solver import module_stages as MS").replace("og=RS.solved_gap","og=None").replace("RS.solved_gap=sg","")
exec(src.split("for w in(")[0])
def go(tag,n,**kw):
    seen.clear()
    try:
        n,s,_,L=_run(n,**kw); r=V.applied_record_of(n) or {}
        print("Q",tag,kw,(s[0],s[1][:60]),round(n.objective,2) if n.objective else None,{x:r.get(x) for x in("plan_method","plan_why","process_uc_mode","reached_gap")})
    except Exception as e: print("Q",tag,kw,"EXC",repr(e)[:200])
go("unit ramp",net("unit")); go("unit ramp",net("unit"),process_uc="binary")
def noramp():
    n=net("unit"); n.links.loc["hb",["ramp_limit_up","ramp_limit_down"]]=1.; n.links.loc["hb",["min_up_time","min_down_time"]]=0; return n
go("unit no limits",noramp()); go("gas",net("gas"))
if "RS" in dir():
    k=[0]
    def far(n):
        k[0]+=1; g=og(n); return RS.Gap(g.cost,.9*g.cost)
    RS.solved_gap=far; go("unit no limits, stopped 10 % off",noramp())
