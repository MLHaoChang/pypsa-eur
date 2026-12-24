import json, functools
import services.adequacy.enough_draws as e, services.adequacy.rare_outages as ro
real=e.draw_plan
@functools.wraps(real)
def spy(sim, inputs, target, **k):
    out=real(sim, inputs, target, **k)
    try:
        j=ro.with_joint_line(out, inputs, k.get("areas",()))
        sd=out.get("short_draws"); 
        open("/tmp/claude-0/s/229233188968/scratchpad/plans.log","a").write(json.dumps(dict(target=target,verdict=out["goal"]["verdict"],n=out["n_samples"],mean=out["lole_hours"],range=out["goal"]["range_h"],short=sd and sd["per_period"],with_line=j["lole_ci"],changed=j is not out),default=float)+"\n")
    except Exception as x: open("/tmp/claude-0/s/229233188968/scratchpad/plans.log","a").write("ERR %r\n"%x)
    return out
e.draw_plan=spy
