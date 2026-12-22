# ruff: noqa: E402, E731, F403, F405, F811, F841
from xl import *


def base():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", ["A", "B"], v_nom=110.0)
    n.add("Line", "L", bus0="A", bus1="B", x=1.0, s_nom=100)
    n.add("Generator", "G", bus="A", p_nom=50, marginal_cost=1)
    n.add("Load", "D", bus="B", p_set=[1, 2.0])
    return n


def go(t, n):
    p = W.prepare(W._write(n, {}, template=False), "p.xlsx", new_project=True)
    b = W.payload(p)
    print(
        "==",
        t,
        b["report"]["unmapped"],
        b["report"]["assumed"],
        b["report"]["warnings"],
        b.get("range_flags_total"),
    )
    try:
        print("  optimize:", p.network.optimize(solver_name="highs", output_flag=False))
    except Exception as e:
        print("  optimize raises", type(e).__name__, str(e)[:200])


go("ok", base())
n = base()
n.loads.loc["D", "bus"] = "Bb"
go("load bus typo", n)
n = base()
n.line_types.loc["MyCable"] = n.line_types.iloc[0]
n.add("Line", "L3", bus0="A", bus1="B", type="MyCable", length=5, s_nom=10)
go("custom type", n)
