# ruff: noqa
"""main:app with per-request counters (TRACE=1) and cProfile of sync endpoints (PROF=1). Log: $TRACE_OUT jsonl."""

import builtins, io, hashlib, os, json, collections, time, cProfile, pstats, traceback

OUT = os.environ["TRACE_OUT"]
ROOT = "/home/user/pypsa-eur/pypsa-gui/backend/"
cur = None


def caller():
    fr = [
        f
        for f in traceback.extract_stack(limit=30)[:-2]
        if ROOT in f.filename and "/api/traced" not in f.filename
    ]
    return " < ".join(
        f"{f.filename.replace(ROOT, '')}:{f.lineno}:{f.name}" for f in reversed(fr[-4:])
    )


def note(kind, key, n=0):
    if cur is not None:
        cur["ev"].append((kind, str(key), n, caller()))


_open = io.open


def topen(f, mode="r", *a, **k):
    if not isinstance(f, int):
        note("open" if "r" in mode and "+" not in mode else "write", f)
    return _open(f, mode, *a, **k)


io.open = topen
builtins.open = topen


class H:
    def __init__(s, h, n):
        s.h = h
        s.n = n

    def update(s, d):
        s.n += memoryview(d).nbytes
        s.ev[2] = s.n
        s.h.update(d)

    def __getattr__(s, a):
        return getattr(s.h, a)


def wrap(name):
    real = getattr(hashlib, name)

    def f(data=b"", **k):
        if cur is None:
            return real(data, **k)
        h = H(real(data, **k), memoryview(data).nbytes)
        h.ev = ["hash", name, h.n, caller()]
        cur["ev"].append(h.ev)
        return h

    return f


for nm in ("sha256", "sha1", "md5", "blake2b", "blake2s"):
    setattr(hashlib, nm, wrap(nm))
import main
import pypsa, xarray as xr
from services.pypsa_service import PyPSAService


def w(obj, name, kind, argi):
    real = getattr(obj, name)

    def f(*a, **k):
        t = time.perf_counter()
        try:
            return real(*a, **k)
        finally:
            note(
                kind,
                a[argi] if len(a) > argi else k,
                round((time.perf_counter() - t) * 1000, 1),
            )

    setattr(obj, name, f)


w(pypsa.Network, "import_from_netcdf", "nc_import", 1)
w(pypsa.Network, "export_to_netcdf", "nc_export", 1)
w(pypsa.Network, "copy", "net_copy", 9)
w(xr, "open_dataset", "xr_open", 0)
if os.environ.get("PROF"):
    import fastapi.routing as fr

    real = fr.run_in_threadpool

    async def rit(fn, *a, **k):
        def go(*a, **k):
            p = cProfile.Profile()
            try:
                return p.runcall(fn, *a, **k)
            finally:
                st = pstats.Stats(p)
                rows = [
                    (
                        round(v[3] * 1000),
                        v[1],
                        f"{f[0].replace(ROOT, '')}:{f[1]}:{f[2]}",
                    )
                    for f, v in st.stats.items()
                    if ROOT in f[0] or v[2] > 0.03
                ]
                if cur is not None:
                    cur["prof"] = sorted(rows, reverse=True)[:45]

        return await real(go, *a, **k)

    fr.run_in_threadpool = rit
inner = main.app


async def app(scope, receive, send):
    global cur
    if scope["type"] != "http":
        return await inner(scope, receive, send)
    cur = {"path": scope["path"], "ev": []}
    mine = cur
    t = time.perf_counter()
    try:
        await inner(scope, receive, send)
    finally:
        cur = None
        mine["ms"] = round((time.perf_counter() - t) * 1000, 1)
        with _open(OUT, "a") as fh:
            fh.write(json.dumps(mine, default=str) + "\n")
