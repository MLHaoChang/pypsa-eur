"""mutpool.py <src> <target> <out> <timeout> <worktree>...: scripts/coord/mutants.py's own mutants of the lines changed
since origin/master, shared over worktrees; the campus project of the service tests is prebuilt (read only)."""
import importlib.util, os, pathlib, queue, re, signal, subprocess, sys, threading, tempfile, shutil
src, target, out, timeout, *trees = sys.argv[1:]
S = pathlib.Path(__file__).parent
spec = importlib.util.spec_from_file_location("mut", pathlib.Path(trees[0]) / "scripts/coord/mutants.py")
M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)
code = (pathlib.Path(trees[0]) / src).read_text()
gen = next(getattr(M, n) for n in ("mutants", "generate", "make_mutants") if hasattr(M, n))
muts = list(gen(code, M.changed_lines(pathlib.Path(src), "origin/master")))
q = queue.Queue(); [q.put(m) for m in muts]; lock = threading.Lock(); f = open(out, "w"); print(len(muts), "mutants", file=f, flush=True)
def work(tree):
    tree = pathlib.Path(tree)
    env = {**os.environ, "PYTHONPATH": f"{tree}:{tree}/pypsa-gui/backend:{S}", "PYTHONDONTWRITEBYTECODE": "1", "PREBUILT": str(S / "prebuilt")}
    while True:
        try: line, a, b, new = q.get_nowait()
        except queue.Empty: break
        (tree / src).write_text(new)
        pyc = tempfile.mkdtemp(); env["PYTHONPYCACHEPREFIX"] = pyc
        p = subprocess.Popen([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "-p", "prebuilt_plugin", target], cwd=tree, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        try: o, _ = p.communicate(timeout=float(timeout)); st = {0: "SURVIVED", 1: "KILLED"}.get(p.returncode, "ERROR")
        except subprocess.TimeoutExpired: os.killpg(p.pid, signal.SIGKILL); p.communicate(); o = ""; st = "TIMEOUT"
        shutil.rmtree(pyc, ignore_errors=True)
        m = re.search(r"^(?:FAILED|ERROR) (\S+)", o, re.M)
        with lock: print(st, f"{line}  {a} -> {b}"[:330], "[" + (m.group(1).split("::")[-1] if m else "") + "]", file=f, flush=True)
    (tree / src).write_text(code)
ts = [threading.Thread(target=work, args=(t,)) for t in trees]; [t.start() for t in ts]; [t.join() for t in ts]; print("DONE", file=f, flush=True)
