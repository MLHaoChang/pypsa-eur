<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Mutant driver for GridSpine 02

Makes the mutants of `scripts/coord/mutants.py` and runs each in a fork of a process that has the libraries loaded: about 2 s per killed mutant, not 20 s. A survivor takes the whole test file.

`OMP_NUM_THREADS=1 python mut.py <worktree> <source> <shard> <shards> <output> <timeout s> <test file> [pytest arguments]`, one worktree per shard. Give an absolute worktree and output path; the test path is relative to the repo root for `tests/gridspine`, to `pypsa-gui/backend` for `tests/test_*.py`. The source must equal HEAD of the worktree.

```python
"""mut.py <worktree> <src rel> <shard> <nshards> <out> <timeout> <targets...>: mutants.py's mutants, each in a fork of a warm process."""
import importlib.util, os, sys, time, signal
W, src, k, n, out, tmo, *targets = sys.argv[1:]
k, n, tmo = int(k), int(n), int(tmo)
sys.dont_write_bytecode = True
sys.pycache_prefix = f"{out}.pyc"
sys.argv = ["pytest"]
spec = importlib.util.spec_from_file_location("mutants", f"{W}/scripts/coord/mutants.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
path = f"{W}/{src}"
orig = open(path, encoding="utf-8").read()
lines = m.changed_lines(src, "origin/master")
if os.environ.get("ONLY"):
    a, b = map(int, os.environ["ONLY"].split("-")); lines &= set(range(a, b + 1))
todo = list(m.mutants(orig, lines))
os.chdir(f"{W}/pypsa-gui/backend" if targets[0].startswith("tests/") and "gridspine" not in targets[0] else W)
sys.path[:0] = [f"{W}/pypsa-gui/backend", W, ""]
os.environ["PYTHONPATH"] = f"{W}/pypsa-gui/backend:{W}"
import pytest, numpy, pandas, scipy.sparse, scipy.optimize, networkx, yaml, xarray, pypsa, pandapower, fastapi, fastapi.testclient, sqlalchemy  # noqa
def run():
    pid = os.fork()
    if pid == 0:
        os.setsid()
        log = os.open(f"{out}.last", os.O_WRONLY | os.O_CREAT | os.O_TRUNC); os.dup2(log, 1); os.dup2(log, 2)
        rc = 99
        try: rc = int(pytest.main(["-x", "-q", "-rf", "-p", "no:cacheprovider", *targets]))
        finally: os._exit(rc)
    t = time.time()
    while time.time() - t < tmo:
        p, st = os.waitpid(pid, os.WNOHANG)
        if p: return os.waitstatus_to_exitcode(st)
        time.sleep(0.1)
    os.killpg(pid, signal.SIGKILL); os.waitpid(pid, 0); return "TIMEOUT"
f = open(out, "a", buffering=1)
t = time.time(); rc = run(); f.write(f"baseline rc={rc} {time.time()-t:.0f}s; {len(todo)} mutants, shard {k}/{n}\n")
if rc != 0: sys.exit(2)
try:
    for i, (ln, a, b, new) in enumerate(todo):
        if i % n != k: continue
        open(path, "w", encoding="utf-8").write(new)
        t = time.time(); rc = run()
        word = {0: "SURVIVED", 1: "KILLED"}.get(rc, f"OTHER({rc})")
        f.write(f"{word} L{ln} {a}  ->  {b}  [{time.time()-t:.0f}s]\n")
finally:
    open(path, "w", encoding="utf-8").write(orig)
f.write("DONE\n")
```
