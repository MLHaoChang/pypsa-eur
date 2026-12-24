# ruff: noqa
"""main:app + sampler of the solve dispatcher thread. Every 20 ms: its backend frames; and how late the tick was (GIL held)."""

import sys, threading, time, json, collections, os, traceback
import main
from services.solve_queue import solve_queue

OUT = os.environ["TRACE_OUT"]
R = "/home/user/pypsa-eur/pypsa-gui/backend/"
app = main.app


def run():
    incl = collections.Counter()
    late = collections.Counter()
    n = 0
    tot = 0
    wasrun = False
    worst = []
    last = time.perf_counter()
    while True:
        time.sleep(0.02)
        now = time.perf_counter()
        d = now - last
        last = now
        if not solve_queue._running_ids:
            if wasrun:
                open(OUT, "a").write(
                    json.dumps(
                        dict(
                            total_s=round(tot, 1),
                            incl=[(k, round(v, 2)) for k, v in incl.most_common(60)],
                            late=[(k, round(v, 2)) for k, v in late.most_common(15)],
                            worst=sorted(worst, reverse=True)[:12],
                        )
                    )
                    + "\n"
                )
                incl.clear()
                late.clear()
                tot = 0
                wasrun = False
                worst = []
            continue
        wasrun = True
        tot += d
        fr = sys._current_frames()
        for t in solve_queue._dispatchers:
            f = fr.get(t.ident)
            st = []
            while f:
                st.append(
                    f"{f.f_code.co_filename.replace(R, '').split('site-packages/')[-1]}:{f.f_code.co_name}"
                )
                f = f.f_back
            if not any("_run_job" in x for x in st):
                continue
            for x in set(st):
                incl[x] += d
            if d > 0.1:
                k = " < ".join(st[:7])
                late[k] += d
                worst.append((round(d, 2), k))


threading.Thread(target=run, daemon=True).start()
