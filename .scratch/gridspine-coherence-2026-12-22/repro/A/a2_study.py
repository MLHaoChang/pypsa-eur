# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""Solved ieee39 project (edited like an expansion project) -> planning_dynamics tables + load flow."""

import env, tempfile, pathlib, copy, numpy as np, pandas as pd, pypsa, json
from project_templates._build import build_ieee39
from gridspine.producers.pypsa_nodal import tables_from_network
from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
from gridspine.static.loadflow import apply_snapshot, run_lf
from gridspine.static.shortcircuit import fault_levels
from gridspine.templates.unit_params import load_unit_templates, load_unit_params
from gridspine.ranking.metrics import snapshot_metrics
from gridspine.static.contingency import screen_n1
from gridspine.static.contingency_set import branch_contingencies

H = 6


def base():
    n = build_ieee39()
    n.set_snapshots(n.snapshots[16 : 16 + H])
    n.generators["committable"] = False
    n.generators["p_min_pu"] = 0.0
    return n


def go(lab, edit=None, post=None, hour=2):
    n = base()
    if edit:
        edit(n)
    s = n.optimize(solver_name="highs")
    assert s[1] == "optimal", (lab, s)
    if post:
        post(n)
    p = pathlib.Path(tempfile.mkdtemp()) / "network.nc"
    n.export_to_netcdf(str(p))
    n = pypsa.Network(str(p))
    net = load_case39_res()
    reg = registry_from_net(net)
    try:
        d, l, note = tables_from_network(n, net, reg)
    except Exception as e:
        print(f"[{lab}] REFUSED {type(e).__name__}: {str(e)[:230]}")
        return
    try:
        apply_snapshot(net, d, l, hour, reg)
    except Exception as e:
        print(
            f"[{lab}] tables accepted, REFUSED later {type(e).__name__}: {str(e)[:200]}"
        )
        return
    lf = run_lf(net)
    sn = n.snapshots[hour]
    slk = [g for g in n.generators.index if g.startswith("SLK")]
    bl = lf.branch_loading.loading_percent if lf.converged else pd.Series({"none": 0.0})
    m = snapshot_metrics(d, l, load_unit_params(), reg).loc[hour]
    fl = fault_levels(net, d, l, hour, reg, load_unit_templates(), case="max")
    col = [
        c
        for c in fl.columns
        if "s_k" in c.lower() or "mva" in c.lower() or "ikss" in c.lower()
    ][0]
    print(
        f"[{lab}] net-load(LP)={n.loads_t.p.loc[sn].sum():.0f} table-load={l[l.hour == hour].p_mw.sum():.0f} gen-table={d[d.hour == hour].p_mw.sum():.0f} LP import={n.generators_t.p.loc[sn, slk].sum():.0f} | study LF slack={lf.slack_p_mw:.0f} converged={lf.converged} maxload%={bl.max():.0f}@{bl.idxmax()} inertia={m.inertia_mws:.0f} sum {col}={fl[col].sum():.1f} hours={d.hour.nunique()}"
    )
    return n, net, d, l, reg


go("baseline")


def bat(n):
    n.add(
        "StorageUnit",
        "BESS",
        bus="BUS_16",
        p_nom=800,
        max_hours=4,
        state_of_charge_initial=3200,
        marginal_cost=1,
    )


go("StorageUnit 800 MW at BUS_16", bat)


def bat2(n):
    n.add("Bus", "batt", carrier="battery")
    n.add("Store", "E", bus="batt", e_nom=3200, e_initial=3200)
    n.add("Link", "dis", bus0="batt", bus1="BUS_16", p_nom=800)
    n.add("Link", "chg", bus0="BUS_16", bus1="batt", p_nom=800)


go("Store+Links 800 MW at BUS_16", bat2)


def elz(n):
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "electrolyser", bus0="BUS_16", bus1="h2", p_nom=500, efficiency=0.7)
    n.add("Load", "h2d", bus="h2", p_set=350)


go("process Link + H2 load", elz)


def elz2(n):
    n.add("Bus", "h2", carrier="H2")
    n.add(
        "Link",
        "electrolyser",
        bus0="BUS_16",
        bus1="h2",
        p_nom=500,
        efficiency=0.7,
        p_min_pu=1,
    )
    n.add("Store", "tank", bus="h2", e_nom=1e6)


go("process Link 500 MW, H2 to Store", elz2)


def lines(n):
    n.lines["s_nom_extendable"] = True
    n.lines["s_nom_min"] = n.lines.s_nom * 3
    n.lines["capital_cost"] = 1


def rein(k):
    def f(n):
        n.lines["s_nom_extendable"] = True
        n.lines["s_nom_min"] = n.lines.s_nom * k
        n.lines["capital_cost"] = 1
        n.transformers["s_nom_extendable"] = True
        n.transformers["s_nom_min"] = n.transformers.s_nom * k
        n.generators.loc[
            "SLK_BUS_31"
            if "SLK_BUS_31" in n.generators.index
            else [g for g in n.generators.index if g.startswith("SLK")][0],
            "p_min_pu",
        ] = 0.06

    return f


r = go("all branches reinforced x1.5 (s_nom_opt)", rein(1.5))
if r:
    n, net = r[0], r[1]
    print(
        "   T_06: expansion s_nom_opt",
        n.transformers.s_nom_opt["T_06"],
        "| study trafo sn_mva",
        net.trafo.sn_mva[6],
        "; L_11 opt",
        round(n.lines.s_nom_opt["L_11"]),
        "| study rating",
        round(3**0.5 * 345 * net.line.max_i_ka[11] * net.line.parallel[11]),
    )


def newline(n):
    n.lines.loc["L_00", "active"] = False
    n.add("Line", "L_NEW", bus0="BUS_16", bus1="BUS_39", x=5, r=0.5, s_nom=2000)


go("new line + L_00 switched off", newline)


def wind(n):
    w = [g for g in n.generators.index if g.startswith("W_")]
    n.generators.loc[w, "p_nom_extendable"] = True
    n.generators.loc[w, "p_nom_min"] = n.generators.loc[w, "p_nom"] * 4


r = go("wind built x4 (p_nom_opt)", wind)
if r:
    n, net, d = r[:3]
    w = [g for g in n.generators.index if g.startswith("W_")][0]
    from gridspine.static.shortcircuit import set_sc_params

    set_sc_params(net, r[4], load_unit_templates())
    i = net.sgen.index[net.sgen.name == w][0]
    print(
        "  ",
        w,
        "p_nom_opt",
        n.generators.p_nom_opt[w],
        "max dispatch",
        round(d[d.unit_id == w].p_mw.max()),
        "| study short-circuit sn_mva",
        net.sgen.sn_mva[i],
    )


def thermal(n):
    n.generators.loc["G_BUS_38", "p_nom_extendable"] = True
    n.generators.loc["G_BUS_38", "p_nom_min"] = n.generators.p_nom["G_BUS_38"] * 3
    n.generators.loc["G_BUS_38", "marginal_cost"] = 0.1


r = go("thermal G_BUS_38 built x3", thermal)
if r:
    print(
        "   G_BUS_38 p_nom_opt",
        r[0].generators.p_nom_opt["G_BUS_38"],
        "max dispatch",
        round(r[2][r[2].unit_id == "G_BUS_38"].p_mw.max()),
        "| template mbase",
        load_unit_params().mbase_mva["G_BUS_38"],
    )


def stat(n):
    b = n.loads.index[0]
    v = float(n.loads_t.p_set[b].iloc[0])
    n.loads_t.p_set = n.loads_t.p_set.drop(columns=[b])
    n.loads.loc[b, "p_set"] = v
    print("   static load", b, round(v))


go("one load given as static p_set", stat)


def edit_after(n):
    n.loads_t.p_set *= 1.3


go("demand edited +30% after the solve, saved without re-solve", post=edit_after)


def w(n):
    n.snapshot_weightings.loc[:, :] = 1460.0


go("6 representative snapshots x1460 h", w)


def newgen(n):
    n.add("Generator", "NEW_PV", bus="BUS_16", p_nom=100)


go("one added generator", newgen)


def newload(n):
    n.add("Load", "DC", bus="BUS_01", p_set=pd.Series(300.0, n.snapshots))


go("one added load on a bus with no load", newload)


def twoload(n):
    n.add("Load", "DC", bus="BUS_16", p_set=pd.Series(300.0, n.snapshots))


go("a second load on a load bus", twoload)


def mp(n):
    pass


# two investment periods: later-period assets, hours, freshness
n = build_ieee39()
n.generators["committable"] = False
n.generators["p_min_pu"] = 0.0
keep = n.snapshots[16:19]
n.set_snapshots(keep)
n.set_investment_periods([2030, 2040])
for a in ("p_set",):
    print("periods ->", n.snapshots.nlevels, len(n.snapshots))
n.generators["build_year"] = 2020
n.generators["lifetime"] = 100.0
n.generators.loc["G_BUS_38", ["build_year"]] = 2040
s = n.optimize(solver_name="highs", multi_investment_periods=True)
print(s)
net = load_case39_res()
reg = registry_from_net(net)
d, l, note = tables_from_network(n, net, reg)
print(
    "[two periods] table hours",
    sorted(d.hour.unique()),
    "periods recorded in table?",
    "period" in d.columns,
    "G_BUS_38 (built 2040) p by hour",
    d[d.unit_id == "G_BUS_38"].p_mw.round().tolist(),
    "status",
    d[d.unit_id == "G_BUS_38"].status.tolist(),
)
