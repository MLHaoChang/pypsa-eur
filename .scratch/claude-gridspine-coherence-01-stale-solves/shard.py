"""shard.py <worktree> <i>: take jobs from the shared list (claim files), mutate in this worktree, run the target."""
import sys, os, json, time
from pathlib import Path
wt, S = Path(sys.argv[1]).resolve(), Path(__file__).parent
sys.path.insert(0, str(wt/'scripts/coord')); os.chdir(wt)
import mutants as m
assert m.REPO == wt
B='pypsa-gui/backend/'; RUN=B+'tests/test_saved_run_state.py'; GATE=B+'tests/test_saved_solve_gates.py'
auto=[(B+'services/provenance_graph/runs.py',RUN),(B+'services/solver/partial_dispatch.py',RUN),(B+'services/solver/objective.py',RUN),
 (B+'services/gridspine_service.py',GATE),(B+'services/saved_solve.py',GATE),(B+'services/campus_electrical_service.py',GATE),
 (B+'services/campus_island_cuts.py',GATE),(B+'harness/edit_card_campus.py',GATE),('gridspine/drivers/year_study.py',GATE)]
SS=B+'services/solver_service.py'; OP=B+'services/solver/operational.py'
hand=[(SS,'                _writes.note()\n','',RUN),(SS,'                _writes.remember_sizes()\n','',RUN),
 (SS,'                    _writes.keep_sizes()\n','',RUN),(SS,'                _writes.complete()\n','',RUN),(SS,'        _writes.close()\n','',RUN),
 (SS,'with _operational.keep_initial_state(network):','if True:',RUN),
 (OP,'            partial_dispatch.note_write(\n                n\n            )','            (\n                n\n            )',RUN),
 (OP,"n.components[comp].static[INITIAL_ATTR[comp]] = values",'pass',RUN),
 (B+'services/dispatch_status.py','        n.meta.pop(partial_dispatch.KEY, None)\n','',RUN),
 (B+'services/solve_queue.py','                error = saved_solve.sentence(exc)\n                log_queue.put(f"gridspine','                error = str(exc.__class__)\n                log_queue.put(f"gridspine',GATE),
 (B+'services/solve_queue.py','                error = saved_solve.sentence(exc)\n                log_queue.put(f"campus','                error = str(exc.__class__)\n                log_queue.put(f"campus',GATE)]
jobs=[]
for f,t in auto:
    src=(wt/f).read_text()
    for ln,o,mu,text in m.mutants(src, m.changed_lines(f,'origin/master')): jobs.append((f"{f}:{ln}  {o} → {mu}",f,text,t))
for f,o,n,t in hand:
    src=(wt/f).read_text(); assert src.count(o)==1,(f,o,src.count(o))
    jobs.append((f"HAND {f}: {o.strip()[:70]!r} → {n.strip()[:50]!r}",f,src.replace(o,n),t))
if len(sys.argv)>2 and sys.argv[2]=='list': print(len(jobs)); sys.exit()
order=sorted(range(len(jobs)),key=lambda i:(i*37)%len(jobs))
C=S/'claims'; C.mkdir(exist_ok=True)
for i in order:
    try: os.close(os.open(C/str(i),os.O_CREAT|os.O_EXCL))
    except FileExistsError: continue
    label,f,text,t=jobs[i]; orig=(wt/f).read_text(); t0=time.time()
    try:
        (wt/f).write_text(text); st,first=m.run_target(t,420)
    finally: (wt/f).write_text(orig)
    st={'FAIL':'KILLED','PASS':'SURVIVED'}.get(st,st)
    with open(S/'mut.log','a') as h: h.write(f"{st:<9} {label}  [{first[-90:]}] {time.time()-t0:.0f}s\n")
