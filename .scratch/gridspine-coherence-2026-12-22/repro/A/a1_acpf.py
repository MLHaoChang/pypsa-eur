# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""AC PF after expansion: slack choice, transformer base, extendable gens."""

import env, queue, numpy as np, pandas as pd, pypsa
from services.ac_pf_service import run_ac_pf_stage
from services.solver_service import SolverConfig


def solve(n):
    s = n.optimize(solver_name="highs")
    assert s[1] == "optimal", s
    return n


def net():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030", periods=2, freq="h"))
    n.add("Carrier", "AC")
    for b in "ABC":
        n.add("Bus", b, v_nom=110, carrier="AC")
    n.add("Line", "AB", bus0="A", bus1="B", x=4, r=1, s_nom=300)
    n.add("Line", "BC", bus0="B", bus1="C", x=4, r=1, s_nom=300)
    n.add("Generator", "gA", bus="A", p_nom=150, marginal_cost=10)
    n.add("Generator", "gC", bus="C", p_nom=400, marginal_cost=20)
    n.add("Load", "l", bus="B", p_set=200, q_set=60)
    return n


print("== slack")
for sel in ("", "A", "C", "B"):
    n = solve(net())
    n.generators.loc[["gA", "gC"], "control"] = "PQ"
    lp = n.generators_t.p.copy()
    r = run_ac_pf_stage(n, SolverConfig(ac_pf_slack_bus=sel), queue.Queue())
    p = r["ac_pf_results"]["generators_t.p"].iloc[0]
    d = (p - lp.iloc[0]).round(3)
    print(
        f"user picks {sel!r:4}: reported slack={r['ac_pf_slack_bus_used']}, PyPSA slack_bus={list(n.sub_networks.slack_bus)}, dP(PF-LP)={d.to_dict()} V={r['ac_pf_results']['buses_t.v_mag_pu'].iloc[0].round(4).to_dict()}"
    )
print("== extendable generators: slack auto-pick uses p_nom")
n = net()
n.generators["p_nom_extendable"] = True
n.generators.p_nom = [5, 0]
n.generators["capital_cost"] = [50, 1]
n.generators["p_nom_max"] = [20, 1000]
solve(n)
n.generators["control"] = "PQ"
r = run_ac_pf_stage(n, SolverConfig(), queue.Queue())
print(
    n.generators[["p_nom", "p_nom_opt"]].to_dict("index"),
    "reported",
    r["ac_pf_slack_bus_used"],
    "used",
    list(n.sub_networks.slack_bus),
)
print("== transformer expansion")


def tn(s_nom, ext):
    n = pypsa.Network()
    n.set_snapshots([0])
    n.add("Carrier", "AC")
    n.add("Bus", "HV", v_nom=110, carrier="AC")
    n.add("Bus", "MV", v_nom=20, carrier="AC")
    n.add("Generator", "g", bus="HV", p_nom=500, marginal_cost=10, control="Slack")
    n.add("Load", "l", bus="MV", p_set=95, q_set=30)
    n.add(
        "Transformer",
        "T",
        bus0="HV",
        bus1="MV",
        x=0.12,
        r=0.004,
        s_nom=s_nom,
        s_nom_extendable=ext,
        capital_cost=1,
    )
    return n


for lab, s, ext in (
    ("expansion s_nom=30 -> opt", 30, True),
    ("same size stated as built", 100, False),
):
    n = solve(tn(s, ext))
    try:
        r = run_ac_pf_stage(n, SolverConfig(), queue.Queue())
        a = r["ac_pf_results"]
        print(
            lab,
            "s_nom_opt",
            float(n.transformers.s_nom_opt.iloc[0]),
            "converged",
            r["ac_pf_converged_count"],
            "V_MV",
            round(float(a["buses_t.v_mag_pu"]["MV"].iloc[0]), 4),
            "P loss",
            round(
                float((a["transformers_t.p0"] + a["transformers_t.p1"]).iloc[0, 0]), 3
            ),
            "Q loss",
            round(
                float((a["transformers_t.q0"] + a["transformers_t.q1"]).iloc[0, 0]), 2
            ),
        )
    except Exception as e:
        print(lab, "RAISED", e)
print("== transformer expansion that still converges")
for lab, s, ext in (
    ("s_nom=60 extendable", 60, True),
    ("s_nom=0 extendable", 0, True),
    ("stated 95 fixed", 95, False),
):
    try:
        n = solve(tn(s, ext))
        r = run_ac_pf_stage(n, SolverConfig(), queue.Queue())
        a = r["ac_pf_results"]
        print(
            lab,
            "s_nom_opt",
            float(n.transformers.s_nom_opt.iloc[0]),
            "converged",
            r["ac_pf_converged_count"],
            "V_MV",
            round(float(a["buses_t.v_mag_pu"]["MV"].iloc[0]), 4),
            "Q loss",
            round(
                float((a["transformers_t.q0"] + a["transformers_t.q1"]).iloc[0, 0]), 2
            ),
        )
    except BaseException as e:
        print(lab, "RAISED", type(e).__name__, str(e)[:300])
