# ruff: noqa
"""Wall time per stage, project open -> results, through the real HTTP routes.
usage: bench.py TEMPLATE [--stages a,b,...] [--profile a,b] [--tag X] [--cap SECONDS]
Holds the bench lock (flock) per stage, releasing between stages."""

import argparse, fcntl, json, os, pathlib, sys, threading, time, cProfile, pstats, io, tempfile, functools

ap = argparse.ArgumentParser()
ap.add_argument("tid")
ap.add_argument("--stages", default="open,solve,mc,study,campus,reads,report,workbook")
ap.add_argument("--profile", default="")
ap.add_argument("--counts", action="store_true")
ap.add_argument("--patch", default="")
ap.add_argument("--lphash", action="store_true")
ap.add_argument("--poll", type=float, default=2.0)
ap.add_argument("--tag", default="base")
ap.add_argument("--cap", type=float, default=570)
a = ap.parse_args()
HERE = pathlib.Path(__file__).parent
(HERE / "out").mkdir(exist_ok=True)
os.environ["TMPDIR"] = tempfile.tempdir = str(HERE / "tmp")
B = "/home/user/pypsa-eur/pypsa-gui/backend"
sys.path.insert(0, B)
os.chdir(B)
sys.dont_write_bytecode = True
t_imp = time.time()
from tests import qa_support as qa  # pins DB, app data, projects to throwaway dirs

_w = os.environ.get("BENCH_WORKERS")
os.environ.pop("GRIDSPINE_WORKERS", None)
if _w:
    os.environ["GRIDSPINE_WORKERS"] = _w
#     # conftest pins 1; the app's default is used here
t_imp = time.time() - t_imp
import linopy, pypsa, highspy
from routers import projects as P

P._PROJECT_TEMPLATES_DIR = HERE / "templates"

sys.path.insert(0, str(HERE))
import patches

for _p in filter(None, a.patch.split(",")):
    getattr(patches, _p)()
# --- timers: (name -> [seconds, calls]); outermost call per name only -----------------
T, TL, CUR = {}, threading.local(), {"s": None}


def timed(obj, attr, name):
    f = getattr(obj, attr)

    @functools.wraps(f)
    def w(*x, **k):
        d = getattr(TL, name, 0)
        setattr(TL, name, d + 1)
        t = time.perf_counter()
        try:
            return f(*x, **k)
        finally:
            setattr(TL, name, d)
            if d == 0:
                r = T.setdefault(CUR["s"], {}).setdefault(name, [0.0, 0])
                r[0] += time.perf_counter() - t
                r[1] += 1

    setattr(obj, attr, w)


timed(highspy.Highs, "run", "highs_run")
if a.lphash:
    _os = linopy.Model.solve

    def _hs(self, *x, **k):
        import hashlib

        M = self.matrices
        A = M.A.tocsr()
        A.sort_indices()
        h = hashlib.sha256()
        for v in (A.indptr, A.indices, A.data, M.b, M.c, M.lb, M.ub, M.sense, M.vtypes):
            h.update(__import__("numpy").asarray(v).tobytes())
        RES.setdefault("lp", []).append([A.shape, A.nnz, h.hexdigest()[:16]])
        return _os(self, *x, **k)

    linopy.Model.solve = _hs
timed(linopy.Model, "solve", "linopy_solve")
from pypsa.optimization import optimize as _po

for c in (_po.OptimizationAccessor,):
    timed(c, "create_model", "create_model")
    timed(c, "assign_solution", "assign")
    timed(c, "assign_duals", "assign")
    timed(c, "post_processing", "assign")
timed(pypsa.Network, "import_from_netcdf", "nc_read")
timed(pypsa.Network, "export_to_netcdf", "nc_write")
timed(pypsa.Network, "copy", "n_copy")
from services.solver import island as _isl

timed(_isl, "add_island_rows", "island_rows")
import services.solve_queue as sq

timed(P, "_save_context", "save_context")

LOCK = open("/tmp/perf/bench.lock", "a+")
RES, PROF = (
    {"template": a.tid, "import_s": round(t_imp, 2), "stages": {}, "reads": {}},
    set(filter(None, a.profile.split(","))),
)


def save():
    RES["timers"] = {
        s: {k: [round(v[0], 3), v[1]] for k, v in d.items()} for s, d in T.items()
    }
    (HERE / "out" / f"{a.tid}.{a.tag}.json").write_text(json.dumps(RES, indent=1))


class stage:
    since = None

    def __init__(s, name):
        s.n = name

    def __enter__(s):

        if stage.since is None:
            fcntl.flock(LOCK, fcntl.LOCK_EX)
            stage.since = time.time()
        CUR["s"] = s.n
        s.load = os.getloadavg()[0]
        s.t, s.c = time.perf_counter(), time.process_time()
        return s

    def __exit__(s, *e):
        w, c = time.perf_counter() - s.t, time.process_time() - s.c
        CUR["s"] = None
        if time.time() - stage.since > 200:
            fcntl.flock(LOCK, fcntl.LOCK_UN)
            stage.since = None
            time.sleep(0.5)
        RES["stages"][s.n] = dict(
            wall=round(w, 3),
            cpu=round(c, 3),
            load1=round(s.load, 2),
            err=str(e[1])[:300] if e[0] else None,
        )
        save()
        print(
            a.tid,
            s.n,
            RES["stages"][s.n],
            {k: [round(v[0], 2), v[1]] for k, v in T.get(s.n, {}).items()},
            flush=True,
        )
        return False


c = qa.client()
name = f"bench_{a.tid}"
todo = a.stages.split(",")


def ok(r, *codes):
    assert r.status_code in (codes or (200, 201, 202, 204)), (
        f"{r.request.url} {r.status_code} {r.text[:600]}"
    )
    return r


def wait(get, done, abort=None, every=0.1):
    t = time.time()
    while True:
        s = get()
        if done(s):
            return s
        if time.time() - t > a.cap:
            if abort:
                abort()
            raise TimeoutError(f"bounded at {a.cap}s; last {str(s)[:200]}")
        time.sleep(every)


# cProfile on Python 3.12 mixes every thread's events into one call stack, so times are SAMPLED instead
# (sys._current_frames, 5 ms); --profile X --counts adds a cProfile pass used for call counts only.
class Sampler:
    def __init__(s, st):
        s.st, s.on, s.inc, s.lines, s.leaf, s.n = st, False, {}, {}, {}, 0

    def start(s):
        s.on = True
        s.sw = sys.getswitchinterval()
        sys.setswitchinterval(2e-5)
        s.t0 = time.perf_counter()
        s.th = threading.Thread(target=s.loop, daemon=True)
        s.th.start()

    def loop(s):
        me = threading.get_ident()
        last = time.perf_counter()
        while s.on:
            time.sleep(0.005)
            now = time.perf_counter()
            dt = now - last
            last = now
            s.n += 1
            for tid, f in sys._current_frames().items():
                if tid == me:
                    continue
                seen, seenl, leaf = set(), set(), True
                while f is not None:
                    k = (
                        f.f_code.co_filename,
                        f.f_code.co_firstlineno,
                        f.f_code.co_qualname,
                    )
                    if leaf:
                        s.leaf[k] = s.leaf.get(k, 0) + dt
                        leaf = False
                    if k not in seen:
                        seen.add(k)
                        s.inc[k] = s.inc.get(k, 0) + dt
                    l = (k[0], f.f_lineno, k[2])
                    if l not in seenl and "pypsa-eur/.pixi" not in k[0]:
                        seenl.add(l)
                        s.lines[l] = s.lines.get(l, 0) + dt
                    f = f.f_back

    def stop(s):
        s.on = False
        s.th.join()
        sys.setswitchinterval(s.sw)
        import pickle

        pickle.dump(
            dict(
                wall=time.perf_counter() - s.t0,
                n=s.n,
                inc=s.inc,
                lines=s.lines,
                leaf=s.leaf,
            ),
            open(HERE / "out" / f"{a.tid}.{s.st}.{a.tag}.smp", "wb"),
        )


class Prof:
    def __init__(s, st):
        s.st, s.p = st, (cProfile.Profile() if a.counts else None)
        s.s = None if a.counts else Sampler(st)

    def enable(s):
        s.p.enable() if s.p else s.s.start()

    def disable(s):
        s.p.disable() if s.p else s.s.stop()

    def dump_stats(s, f):
        s.p and s.p.dump_stats(f)


def prof_wrap(obj, attr, st):
    if st not in PROF:
        return
    orig = getattr(obj, attr)

    @functools.wraps(orig)
    def w(*x, **k):
        p = Prof(st)
        p.enable()
        try:
            return orig(*x, **k)
        finally:
            p.disable()
            p.dump_stats(str(HERE / "out" / f"{a.tid}.{st}.{a.tag}.prof"))

    setattr(obj, attr, w)


prof_wrap(sq.SolveQueue, "_run_solve_job", "solve")
prof_wrap(sq.SolveQueue, "_run_campus_job", "campus")
import services.adequacy.eh_study as _ehs

prof_wrap(_ehs, "run_eh_study", "study")


def evict():
    from services.pypsa_service import PyPSAService as S

    S.reset_network(allow_during_study=True)
    S._contexts.clear()


def queue_run(post):
    jid = ok(post())
    jid = jid.json()
    jid = jid.get("id") or jid["job"]["id"]
    import uuid

    jid = uuid.UUID(jid)
    j = wait(
        lambda: sq.solve_queue.get_job(jid),
        lambda j: j["status"] not in ("queued", "running"),
        lambda: sq.solve_queue.abort(jid),
    )
    assert j["status"] == "completed", {
        k: j.get(k) for k in ("status", "error", "condition")
    }
    return j


def net_hash():
    import hashlib, pandas as pd
    from services.pypsa_service import PyPSAService as S

    h = hashlib.sha256()
    n = pypsa.Network(str(next(pathlib.Path(qa.project_dir(name)).glob("network.nc"))))
    for k in n.components:
        for fr in (k.static, *(k.dynamic[x] for x in sorted(k.dynamic))):
            h.update(fr.astype(str).to_csv().encode())
    return h.hexdigest()[:16]


def campus_hash():
    import hashlib

    d = pathlib.Path(qa.project_dir(name))
    h = {}
    for f in sorted(d.rglob("*.csv")):
        if "run" in f.parts:
            h[str(f.relative_to(d))] = hashlib.sha256(f.read_bytes()).hexdigest()[:16]
    return hashlib.sha256(json.dumps(h, sort_keys=True).encode()).hexdigest()[:16], h


with stage("create"):
    ok(c.post(f"/api/projects/from_template/{a.tid}", params={"name": name}))
if "open" in todo:
    evict()
    with stage("open_cold"):
        ok(c.post(f"/api/projects/{name}/activate"))
    with stage("open_warm"):
        ok(c.post(f"/api/projects/{name}/activate"))
    for i, u in enumerate(
        [
            f"/api/projects/{name}/flow",
            f"/api/projects/{name}/study-chain",
            f"/api/campus-electrical/{name}",
        ]
    ):
        t = time.perf_counter()
        r = c.get(u)
        RES["reads"]["open:" + u.replace(name, "X")] = [
            round(time.perf_counter() - t, 3),
            r.status_code,
        ]
if "solve" in todo:
    with stage("solve"):
        j = queue_run(
            lambda: c.post("/api/simulation/queue", json={"project_id": name})
        )
    RES["objective"] = j.get("objective")
    RES["solve_hash"] = net_hash()
if "mc" in todo:
    with stage("mc"):
        ok(c.post("/api/results/mc", json={}))
        s = wait(
            lambda: c.get("/api/results/mc").json(),
            lambda s: s["status"] != "running",
            lambda: c.post("/api/results/mc/abort"),
        )
    RES["mc"] = {
        "status": s["status"],
        "error": s.get("error"),
        "metrics": str((s.get("result") or {}).get("metrics"))[:500],
        "draws": str({k: v for k, v in (s.get("result") or {}).items() if "draw" in k})[
            :200
        ],
    }
if "study" in todo:
    m = c.get(f"/api/projects/{name}/eh_template").json()
    body = {"archetype": m["recommended_archetype"]}
    for k in ("pack_overrides", "dtc_attribution"):
        if m.get(k):
            body[k] = m[k]
    if m.get("budget_solves"):
        body["budget_solves"] = m["budget_solves"]
    try:
        with stage("study"):
            ok(c.post("/api/results/eh_study", json=body))
            s = wait(
                lambda: c.get("/api/results/eh_study").json(),
                lambda s: s["status"] != "running",
                lambda: c.post("/api/results/eh_study/abort"),
                a.poll,
            )
        RES["study"] = {
            "status": s["status"],
            "error": str(s.get("error"))[:400],
            "body": body,
            "report_hash": __import__("hashlib")
            .sha256(
                json.dumps(
                    (s.get("report") or {}).get("sections"), sort_keys=True, default=str
                ).encode()
            )
            .hexdigest()[:16],
            "stages": [
                (
                    x["stage"],
                    x["status"],
                    x.get("solves_charged"),
                    x.get("seconds") or x.get("elapsed_s"),
                )
                for x in ((s.get("report") or {}).get("pipeline") or {}).get(
                    "stages", []
                )
            ],
        }
    except TimeoutError as e:
        print(e)
        wait(
            lambda: c.get("/api/results/eh_study").json(),
            lambda s: s["status"] != "running",
        )
if "campus" in todo:
    ce_t = []
    from services import campus_electrical_service as ce

    with stage("campus_draft"):
        ok(c.post(f"/api/campus-electrical/{name}/draft", json={}))
    f0 = ce.run

    def run(project, settings, *, progress=None, should_stop=None):
        def pr(s, d, t):
            ce_t.append((s, time.perf_counter()))
            progress and progress(s, d, t)

        return f0(project, settings, progress=pr, should_stop=should_stop)

    ce.run = run
    from gridspine.static import parallel

    RES["campus_workers"] = parallel.workers()
    try:
        with stage("campus"):
            queue_run(lambda: c.post(f"/api/campus-electrical/{name}/run", json={}))
    finally:
        RES["campus_steps"] = {
            x[0]: round(y[1] - x[1], 2) for x, y in zip(ce_t, ce_t[1:])
        }
    RES["campus_hash"] = campus_hash()
    RES["calls"] = dict(patches.CALLS)
if "reads" in todo:
    urls = sorted(
        {
            r.path
            for r in qa.main.app.routes
            if getattr(r, "path", "").startswith("/api/results/")
            and "GET" in (getattr(r, "methods", None) or ())
            and "{" not in r.path
            and not r.path.endswith((".xlsx", ".csv"))
        }
    )
    urls += [
        f"/api/projects/{name}/flow",
        f"/api/projects/{name}/results-summary",
        f"/api/projects/{name}/study-chain",
        f"/api/projects/{name}/study-chain/assumptions",
        f"/api/projects/{name}/study-chain/power-quality",
        f"/api/campus-electrical/{name}",
        f"/api/campus-electrical/{name}/grid-readiness",
        f"/api/campus-electrical/{name}/equipment-schedule",
        f"/api/campus-electrical/{name}/owner-assets",
        f"/api/campus-electrical/{name}/judgment",
        f"/api/projects/{name}/reports/evidence_hash",
    ]
    import anyio.to_thread

    for rnd in ("reads", "reads_again"):
        pr = Prof(rnd) if rnd in PROF else None
        with stage(rnd):
            if pr:
                pr.enable()
            for u in urls:
                t = time.perf_counter()
                r = c.get(u)
                RES["reads"][
                    ("1:" if rnd == "reads" else "2:") + u.replace(name, "X")
                ] = [round(time.perf_counter() - t, 3), r.status_code, len(r.content)]
            if pr:
                pr.disable()
                pr.dump_stats(str(HERE / "out" / f"{a.tid}.{rnd}.{a.tag}.prof"))


def simple(st, fn):
    pr = Prof(st) if st in PROF else None
    try:
        with stage(st):
            if pr:
                pr.enable()
            r = fn()
            if pr:
                pr.disable()
                pr.dump_stats(str(HERE / "out" / f"{a.tid}.{st}.{a.tag}.prof"))
        return r
    except AssertionError as e:
        print("FAILED", st, e)


if "report" in todo:
    r = simple(
        "report_build",
        lambda: ok(c.post(f"/api/projects/{name}/reports/generate", json={})),
    )
    if r is not None and r.json().get("report_id"):
        rid = r.json()["report_id"]
        RES["report_mode"] = r.json().get("mode")
        simple(
            "report_docx",
            lambda: ok(c.post(f"/api/projects/{name}/reports/{rid}/export", json={})),
        )
if "workbook" in todo:
    simple(
        "workbook_results",
        lambda: ok(c.get("/api/results/workbook.xlsx", params={"all": True})),
    )
    simple("workbook_network", lambda: ok(c.get("/api/io/export/excel")))
if "open" in todo:
    evict()
    with stage("reopen_solved"):
        ok(c.post(f"/api/projects/{name}/activate"))
save()
print("DONE", flush=True)
os._exit(0)
