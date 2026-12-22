"""mut.py <worktree-prefix> <workers> <out>: shard the repo tool's mutants over worktrees."""
import random, importlib.util, os, subprocess, sys, tempfile, threading, queue, shutil, re, signal
wt, n, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
spec = importlib.util.spec_from_file_location("m", f"{wt}0/scripts/coord/mutants.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ids = [l.strip() for l in open(sys.argv[4])]
cutoff = next(i for i, t in enumerate(ids) if "test_quiet_elements_reach_manifest" in t)
prod, drv = ids[:cutoff], ids[cutoff:]
rec = ["tests/gridspine/test_freshness_record.py"]; run = ["tests/gridspine/test_run_freshness.py"]
T = {"gridspine/producers/pypsa_nodal.py": prod, "gridspine/drivers/year_study.py": drv, "gridspine/drivers/status.py": drv + run, "gridspine/drivers/freshness.py": rec + drv + run,
     "pypsa-gui/backend/services/gridspine_service.py": ["pypsa-gui/backend/tests/test_gridspine_network_source.py", "-k", "reused_dispatch or raw_network or runs_from"]}
done = {l.split(" ",1)[1].split("  [")[0].strip() for f in (out+".done",) if os.path.exists(f) for l in open(f) if l.startswith(("KILLED","SURVIVED"))}
q = queue.Queue()
os.chdir(f"{wt}0")
m.REPO = m.Path(f"{wt}0")
for src, t in T.items():
    text = open(src).read()
    todo = list(m.mutants(text, m.changed_lines(src, "origin/master")))
    print(src, len(todo), flush=True)
    for x in todo:
        if f"{src}:{x[0]}  {x[1]} → {x[2]}" in done: continue
        q.put((src, t, x))
if len(sys.argv) > 5: sys.exit()
lock = threading.Lock(); log = open(out, "w")
def work(i):
    root = f"{wt}{i}"
    while True:
        try: src, t, (ln, orig, mut, text) = q.get_nowait()
        except queue.Empty: return
        if "-k" not in t: t = random.sample(t, len(t))
        p = os.path.join(root, src); keep = open(p).read(); open(p, "w").write(text)
        pyc = tempfile.mkdtemp(); env = dict(os.environ, PYTHONPATH=f"{root}:{root}/pypsa-gui/backend", OMP_NUM_THREADS="1", PYTHONPYCACHEPREFIX=pyc)
        pr = subprocess.Popen(["/root/.venv-pypsa-gui/bin/python", "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *t], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        try: o, _ = pr.communicate(timeout=600); st = {0: "SURVIVED", 1: "KILLED"}.get(pr.returncode, "ERROR")
        except subprocess.TimeoutExpired: os.killpg(pr.pid, signal.SIGKILL); o = ""; st = "TIMEOUT"
        open(p, "w").write(keep); shutil.rmtree(pyc, ignore_errors=True)
        f = re.search(r"^FAILED (\S+)", o, re.M)
        with lock: log.write(f"{st} {src}:{ln}  {orig} → {mut}  [{f.group(1).split('::')[-1] if f else ''}]\n"); log.flush()
ts = [threading.Thread(target=work, args=(i,)) for i in range(n)]; [t.start() for t in ts]; [t.join() for t in ts]
log.write("END\n"); log.close()
