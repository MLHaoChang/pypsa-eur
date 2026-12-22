# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""Expansion project -> drafted campus model (the short-circuit / N-1 / frequency studies' network)."""

import env, numpy as np, pandas as pd, pypsa
from gridspine.producers.campus import draft_campus, campus_hourly
from gridspine.ingest.campus import build_campus
from gridspine.static import campus_sc


def net():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030", periods=3, freq="h"))
    n.add("Carrier", "AC")
    n.add("Bus", "POC", v_nom=110, carrier="AC")
    n.add("Bus", "MV", v_nom=20, carrier="AC")
    n.buses["eh_poc"] = [True, False]
    n.add("Generator", "grid", bus="POC", carrier="grid", p_nom=200, marginal_cost=60)
    n.add("Link", "trafo", bus0="POC", bus1="MV", p_nom=80, carrier="AC")
    n.add("Load", "l", bus="MV", p_set=pd.Series([40.0, 60, 50], n.snapshots))
    n.add(
        "Generator",
        "pv",
        bus="MV",
        carrier="solar",
        p_nom=0,
        p_nom_extendable=True,
        capital_cost=1,
        p_nom_max=30,
        p_max_pu=0.8,
    )
    return n


def go(lab, f=lambda n: None):
    n = net()
    f(n)
    s = n.optimize(solver_name="highs")
    assert s[1] == "optimal", (lab, s)
    try:
        d = draft_campus(n)
        c = d.spec["campus"]
        print(
            f"[{lab}] trafos={{ {', '.join(k + ':' + str(v['sn_mva']['value']) for k, v in c['transformers'].items())} }} cables={list(c.get('cables', {}))} units={ {k: (v['kind'], round(v['p_mw']['value'], 1)) for k, v in c['units'].items()} } skipped={d.skipped}"
        )
        h, p = campus_hourly(n, d.spec)
        b = h.groupby("hour").p_mw.sum() + p.groupby("hour").import_mw.sum()
        print("   hourly unit sum + import (should be ~0):", b.round(1).tolist())
        r = build_campus(d.spec)
        print("   build_campus ok")
    except Exception as e:
        print(f"[{lab}] {type(e).__name__}: {str(e)[:260]}")


go("baseline")


def tcomp(n):
    n.remove("Link", "trafo")
    n.add("Transformer", "T1", bus0="POC", bus1="MV", x=0.1, r=0.01, s_nom=80)


go("PyPSA Transformer instead of the Link", tcomp)


def tpar(n):
    n.add("Transformer", "T2", bus0="POC", bus1="MV", x=0.1, r=0.01, s_nom=80)
    n.links.loc["trafo", "p_nom"] = 30


go("30 MW Link + parallel 80 MVA Transformer", tpar)


def lvsub(n):
    n.add("Bus", "LV", v_nom=0.4, carrier="AC")
    n.add("Transformer", "T3", bus0="MV", bus1="LV", x=0.06, r=0.01, s_nom=25)
    n.add("Load", "it", bus="LV", p_set=20)


go("LV bus behind a Transformer", lvsub)


def st(n):
    n.add("Store", "B", bus="MV", carrier="battery", e_nom=40, e_initial=40)


go("Store directly on the AC bus", st)


def bat(n):
    n.add("Bus", "bb", carrier="battery")
    n.add("Store", "B", bus="bb", carrier="battery", e_nom=40, e_initial=40)
    n.add("Link", "chg", bus0="MV", bus1="bb", carrier="battery charger", p_nom=20)
    n.add("Link", "dis", bus0="bb", bus1="MV", carrier="battery discharger", p_nom=20)


go("battery as Store+Links", bat)


def ina(n):
    n.add("Generator", "oldGT", bus="MV", carrier="gas", p_nom=50, active=False)
    n.add("Load", "closed", bus="MV", p_set=25, active=False)


go("inactive generator and load", ina)


def port(n):
    n.add("Bus", "h2", carrier="H2")
    n.add("Bus", "heat", carrier="heat")
    n.add("Store", "tank", bus="h2", e_nom=1e4)
    n.add(
        "Link",
        "elz",
        bus0="MV",
        bus1="h2",
        bus2="heat",
        efficiency=0.7,
        efficiency2=0.2,
        p_nom=20,
        p_min_pu=1,
        carrier="H2 Electrolysis",
    )
    n.add("Store", "hs", bus="heat", e_nom=1e4)
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "gs", bus="gas", p_nom=100, marginal_cost=5, carrier="gas")
    n.add(
        "Link",
        "chp",
        bus0="gas",
        bus1="heat",
        bus2="MV",
        efficiency=0.4,
        efficiency2=0.4,
        p_nom=20,
        carrier="CHP",
    )


go("multi-port: electrolyser + CHP delivering AC at bus2", port)
