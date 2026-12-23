# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence for issue 10; see ../../issues/10-planning-study-drops-batteries-and-process-links.md.
exec(open(__file__.replace("t4_app_solves", "base")).read())
import threading, queue, dataclasses
from services import solver_service as ss
from services.solver_service import SolverConfig

print(
    {
        f.name: f.default
        for f in dataclasses.fields(SolverConfig)
        if f.name
        in (
            "solver_name",
            "voll",
            "transmission_losses",
            "run_ac_pf",
            "solve_strategy",
            "ac_pf_enabled",
            "rolling_horizon",
            "rolling_window",
        )
    },
    [
        f.name
        for f in dataclasses.fields(SolverConfig)
        if "ac_pf" in f.name or "roll" in f.name
    ],
)


def run(n, **k):
    q = queue.SimpleQueue()
    s = ss.run_simulation(SolverConfig(**k), n, threading.Lock(), threading.Event(), q)
    print(" app:", s)
    if s[0] != "ok":
        while not q.empty():
            print("   ", str(q.get())[:200])


def ck(t, f):
    try:
        f()
    except Exception as e:
        print(t, "ERR", repr(e)[:300])


n = mk()
bat(n)
run(n)
n.storage_units.loc["BESS", "active"] = False
run(n)
chk("APP battery off+resolved", n)
n = mk()
run(n)
n.generators.loc["G_BUS_30", "active"] = False
run(n)
chk("APP gen off+resolved", n)
n = mk()
n.loads.loc["LD_BUS_16", "active"] = False
run(n)
chk("APP load off", n)
n = mk()
n.transformers["r"] = 0.01
run(n, transmission_losses=True)
chk("APP losses", n)
n = mk()
n.set_investment_periods([2030, 2040])
run(n, multi_investment_periods=True, load_scalers={"2040": 1.1})
chk("APP load growth", n)
n = mk()
run(n)
n.loads_t.p_set *= 1
