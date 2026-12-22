# ruff: noqa: E402, E731, F403, F405, F811, F841
import logging
import sys
import tempfile
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

logging.disable(50)
from services import excel_workbook as W

from gridspine.ingest.excel_import import read_excel

d = Path(tempfile.mkdtemp())


def rt(n, side=None):
    p = d / "w.xlsx"
    p.write_bytes(W._write(n, side or {}, template=False))
    return read_excel(
        [p], {"custom_columns": W.custom_columns(), "columns": W.catalogue()}
    )


def diff(a, b):
    out = []
    for c in a.components:
        ln = c.list_name
        A = c.static
        B = getattr(b, ln)
        if len(A) != len(B):
            out.append((ln, "rows", len(A), len(B)))
        inp = c.defaults.index[c.defaults.status.str.startswith("Input")]
        for col in A.columns:
            isout = col in c.defaults.index and col not in inp
            if isout:
                continue
            for nm in A.index:
                va = A.at[nm, col]
                vb = B.at[nm, col] if (nm in B.index and col in B) else "<gone>"
                if not (va == vb or (pd.isna(va) and (vb == "<gone>" or pd.isna(vb)))):
                    out.append((ln, nm, col, va, vb))
        for at, f in c.dynamic.items():
            if at not in inp or f.empty:
                continue
            g = getattr(b, ln + "_t")[at]
            for nm in f:
                if nm not in g or not np.allclose(f[nm], g[nm].values, equal_nan=True):
                    out.append((ln, nm, at, "series"))
    return out


if __name__ == "__main__":
    n = pypsa.Network()
    idx = pd.MultiIndex.from_product(
        [[2030, 2040], pd.date_range("2030-01-01", periods=3, freq="h")],
        names=["period", "timestep"],
    )
    n.set_snapshots(idx)
    n.investment_period_weightings["years"] = [10, 5]
    n.investment_period_weightings["objective"] = [7.0, 2.5]
    n.snapshot_weightings["objective"] = 2.0
    n.snapshot_weightings["stores"] = 3.0
    n.add("Carrier", ["AC", "gas"], co2_emissions=[0, 0.2])
    n.add(
        "Bus",
        ["A", "B", "C", "H", "T"],
        v_nom=[110, 110, 20, 1, 1],
        carrier="AC",
        unit=["", "", "", "", "t"],
    )
    n.buses["psse_number"] = range(5)
    n.add(
        "Line",
        "L",
        bus0="A",
        bus1="B",
        type="Al/St 240/40 2-bundle 220.0",
        length=10,
        num_parallel=2.5,
        s_nom=400,
        active=False,
    )
    n.add(
        "Line",
        "L2",
        bus0="A",
        bus1="B",
        x=1.0,
        r=0.1,
        b=1e-5,
        g=1e-6,
        num_parallel=3,
        s_max_pu=0.7,
        terrain_factor=1.2,
        v_ang_min=-30,
    )
    n.add(
        "Transformer",
        "T1",
        bus0="B",
        bus1="C",
        model="pi",
        x=0.1,
        s_nom=40,
        tap_ratio=1.03,
        phase_shift=150,
        tap_side=1,
        tap_position=-2,
        num_parallel=2,
    )
    n.add(
        "Transformer", "T2", bus0="B", bus1="C", type="40 MVA 110/20 kV", tap_position=3
    )
    n.add(
        "Generator",
        "G",
        bus="A",
        control="Slack",
        p_nom=100,
        capital_cost=123.456789,
        marginal_cost=pd.Series(range(6), idx) * 1.1,
        committable=True,
        min_up_time=3,
        start_up_cost=5,
        build_year=2030,
        lifetime=20,
        p_max_pu=pd.Series(np.linspace(0, 1, 6), idx),
        q_set=5,
        p_set=pd.Series(range(6), idx),
        e_sum_max=1000,
        weight=2,
    )
    n.add("Load", "D", bus="C", p_set=pd.Series(range(6), idx) * 3.3, q_set=2, sign=-1)
    n.add(
        "Link",
        "LK",
        bus0="A",
        bus1="H",
        bus2="T",
        efficiency=0.7,
        efficiency2=0.0123,
        p_nom=30,
        p_min_pu=-1,
        ramp_limit_up=0.2,
    )
    n.add(
        "StorageUnit",
        "S",
        bus="A",
        p_nom=5,
        max_hours=4,
        inflow=pd.Series(range(6), idx),
        cyclic_state_of_charge=True,
        state_of_charge_initial=3,
    )
    n.add(
        "Store",
        "ST",
        bus="T",
        e_nom=5,
        e_nom_max=50,
        e_cyclic_per_period=False,
        e_cyclic=True,
        standing_loss=0.001,
    )
    n.add("ShuntImpedance", "SH", bus="A", g=1e-4, b=-2e-3, active=False)
    n.add(
        "GlobalConstraint",
        "co2",
        type="primary_energy",
        carrier_attribute="co2_emissions",
        sense="<=",
        constant=1e5,
        investment_period=2030,
    )
    r = rt(
        n,
        {
            "solver_config.json": {
                "discount_rate": 0.0734,
                "multi_investment_periods": True,
                "investment_periods": [2030, 2040],
            }
        },
    )
    for x in diff(n, r.network):
        print("DIFF", x)
    print(r.network.investment_period_weightings, r.network.snapshot_weightings.head(2))
    for u in r.report.unmapped:
        print("UNM", u)
    for u in r.report.assumed:
        print("ASS", u)
    print(r.report.warnings, r.report.counts, r.sidecars["solver_config.json"])
