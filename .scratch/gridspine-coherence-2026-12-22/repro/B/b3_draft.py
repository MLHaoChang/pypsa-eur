# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""B3: which PyPSA asset kinds / states survive draft_campus -> prepare_campus -> SC. Solved small hub."""

import sys, logging, warnings, tempfile, pathlib, math

warnings.filterwarnings("ignore")
logging.disable(logging.CRITICAL)
import pandas as pd, pypsa
from gridspine.producers.campus import draft_campus
from gridspine.drivers import campus_study as cs


def base():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    for c in ("AC", "grid", "gas", "battery", "electrolyser", "H2"):
        n.add("Carrier", c)
    n.add("Bus", "grid", v_nom=110.0, carrier="AC")
    n.add("Bus", "mv", v_nom=20.0, carrier="AC")
    n.buses["eh_poc"] = False
    n.buses.loc["grid", "eh_poc"] = True
    n.add(
        "Generator",
        "grid_supply",
        bus="grid",
        carrier="grid",
        p_nom=500,
        marginal_cost=50,
    )
    n.add("Link", "imp", bus0="grid", bus1="mv", p_nom=60, carrier="AC")
    n.add("Load", "load", bus="mv", p_set=30.0)
    n.add("Generator", "gs1", bus="mv", carrier="gas", p_nom=10, marginal_cost=90)
    return n


def go(tag, n, solve=True):
    print(f"\n=== {tag}")
    try:
        if solve:
            n.optimize(solver_name="highs", log_to_console=False)
        d = draft_campus(n)
    except Exception as e:
        print("  REFUSED:", type(e).__name__, str(e)[:260])
        return
    c = d.spec["campus"]
    print(
        "  units",
        list(c["units"]),
        "trafos",
        {k: v["sn_mva"]["value"] for k, v in c["transformers"].items()},
        "cables",
        {
            k: (
                round(v["r_ohm_per_km"]["value"] * v["length_km"]["value"], 4),
                round(v["x_ohm_per_km"]["value"] * v["length_km"]["value"], 4),
                round(v["max_i_ka"]["value"], 3),
            )
            for k, v in c.get("cables", {}).items()
        },
    )
    print("  skipped", d.skipped)
    try:
        t = pathlib.Path(tempfile.mkdtemp())
        (t / "c.yaml").write_text(__import__("yaml").safe_dump(d.spec))
        n.export_to_netcdf(str(t / "n.nc"))
        r = t / "run"
        cs.prepare_campus(r, d.spec, t / "n.nc")
        cs.rank_campus(r, k=1)
        cs.size_campus(r)
        s = pd.read_csv(r / "campus_short_circuit.csv")
        t2 = pd.read_csv(r / "campus_sizing_trafo.csv")
        print(
            "  sizing",
            t2[["group", "units", "max_s_intact_mva", "adequate"]].to_dict("records"),
        )
        print("  Ik'' max kA", dict(zip(s.bus, s.ikss_max_ka.round(2))))
        h = pd.read_csv(r / "campus_hourly.csv")
        p = pd.read_csv(r / "campus_pcc.csv")
        b = h.groupby("hour").p_mw.sum() + p.set_index("hour").import_mw
        g = (
            float(n.generators_t.p["grid_supply"].iloc[0])
            if "grid_supply" in n.generators_t.p
            else 0
        )
        print(
            "  hour 0: campus import MW",
            round(float(p.import_mw.iloc[0]), 2),
            "| solved grid supply MW",
            round(g, 2),
            "| units+import",
            round(float(b.iloc[0]), 2),
            "| status",
            h[h.hour == 0].set_index("unit_id")["status"].to_dict(),
        )
    except Exception as e:
        print("  STUDY REFUSED:", type(e).__name__, str(e)[:260])


n = base()
go("base", n)
n = base()
n.remove("Generator", "gs1")
go("gs1 removed (what active=False should equal)", n)
n = base()
n.links.loc["imp", "p_nom"] = 20
n.add("Transformer", "T2", bus0="grid", bus1="mv", s_nom=40, x=0.12, r=0.005)
go("parallel PyPSA Transformer beside the import Link", n)
n = base()
n.remove("Link", "imp")
n.add("Transformer", "T1", bus0="grid", bus1="mv", s_nom=63, x=0.12, r=0.005)
go("only a PyPSA Transformer", n)
n = base()
n.generators.loc["gs1", "active"] = False
go("genset gs1 active=False", n)
n = base()
n.add("Link", "imp2", bus0="grid", bus1="mv", p_nom=60, carrier="AC", active=False)
go("second import transformer Link active=False", n)
n = base()
n.add("Store", "st", bus="mv", e_nom=40, e_cyclic=True, carrier="battery")
go("Store directly on the AC bus", n)
n = base()
n.add("Bus", "bb", carrier="battery")
n.add("Store", "st", bus="bb", e_nom=40, e_cyclic=True, carrier="battery")
n.add("Link", "chg", bus0="mv", bus1="bb", p_nom=10, efficiency=0.95, carrier="battery")
n.add("Link", "dis", bus0="bb", bus1="mv", p_nom=10, efficiency=0.95, carrier="battery")
go("battery as Store + charge/discharge Links", n)
n = base()
n.add("Bus", "mv2", v_nom=20.0, carrier="AC")
n.loads.loc["load", "bus"] = "mv2"
n.add(
    "Line",
    "L",
    bus0="mv",
    bus1="mv2",
    s_nom=100,
    length=2.0,
    type="NA2XS2Y 1x240 RM/25 12/20 kV",
    num_parallel=3,
)
go("typed Line, num_parallel 3", n)
print(
    "   network r/x after solve:",
    n.lines.loc["L", ["r", "x", "b", "x_pu_eff"]].to_dict(),
    " expected x for 3 parallel:",
    0.112 * 2 / 3,
)
n = base()
n.add("Bus", "mv2", v_nom=20.0, carrier="AC")
n.loads.loc["load", "bus"] = "mv2"
n.add(
    "Line",
    "L",
    bus0="mv",
    bus1="mv2",
    s_nom=10,
    length=2.0,
    x=0.224,
    r=0.244,
    s_nom_extendable=True,
    capital_cost=1,
    s_nom_max=200,
)
go("Line built from 10 to s_nom_opt", n)
print("   s_nom_opt", n.lines.s_nom_opt.to_dict())
n = base()
n.add("Bus", "h2", carrier="H2")
n.add("Bus", "aux", v_nom=20.0, carrier="AC")
n.add("Link", "aux_l", bus0="mv", bus1="aux", p_nom=20, carrier="AC")
n.add("Bus", "feed", carrier="H2")
n.add("Generator", "feed", bus="feed", p_nom=100)
n.add("Load", "h2d", bus="h2", p_set=20.0)
n.add(
    "Link",
    "comp",
    bus0="feed",
    bus1="h2",
    bus2="mv",
    efficiency=1.0,
    efficiency2=-0.25,
    p_nom=40,
)
go("3-port Link drawing 5 MW from the AC bus at bus2", n)

# PCC joined by a Line, with a process Link also at the PCC: is the Line's import counted?
n = base()
n.remove("Link", "imp")
n.buses.loc["mv", "v_nom"] = 110.0
n.add("Line", "L", bus0="grid", bus1="mv", s_nom=100, length=2.0, x=0.2, r=0.02)
n.add("Bus", "h2", carrier="H2")
n.add("Load", "h2d", bus="h2", p_set=7.0)
n.add(
    "Link",
    "ely",
    bus0="grid",
    bus1="h2",
    p_nom=20,
    efficiency=0.7,
    carrier="electrolyser",
)
go("PCC joined by a Line, electrolyser Link on the PCC bus", n)
print("   grid supply solved MW:", n.generators_t.p["grid_supply"].iloc[0])
