# ruff: noqa: E402, E731, F403, F405, F811, F841
from common import *

import gridspine.drivers.study as st
import gridspine.drivers.year_study as ys
from gridspine.drivers.freshness import run_inputs

run = D / "run9"
shutil.rmtree(run, ignore_errors=True)
c = StudyConfig(outdir=run, hours=24, window=24, overlap=0, k=1)
n = [0]
real = st.dispatch_year


def counted(*a, **k):
    n[0] += 1
    return real(*a, **k)


st.dispatch_year = counted
rl = ys.run_lf


def boom(net):
    raise RuntimeError("simulated failure after dispatch")


ys.run_lf = boom
try:
    run_study(c)
except RuntimeError as e:
    print(e)
s = stage_status(run, run_inputs(c))
print("status", s["status"], "resumable", s["resumable"], "UC solves", n[0])
try:
    run_study(c)  # what POST /run (the Resume button) calls
except RuntimeError:
    pass
print("after Resume, UC solves", n[0])
