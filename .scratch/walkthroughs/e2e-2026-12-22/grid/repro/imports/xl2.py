# ruff: noqa: E402, E731, F403, F405, F811, F841
from routers import io as IO
from xl import *


def show(t, r, n=None):
    print("==", t)
    if n is not None:
        for x in diff(n, r.network)[:12]:
            print("  DIFF", x)
    print("  UNM", [(u.source_item, u.reason) for u in r.report.unmapped][:8])
    print(
        "  ASS",
        [str(u) for u in r.report.assumed][:4],
        r.report.warnings,
        r.report.counts,
    )


def base():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", ["A", "B"], v_nom=110.0)
    n.add("Line", "L", bus0="A", bus1="B", x=1.0, s_nom=100)
    n.add("Generator", "G", bus="A", p_nom=50, control="Slack")
    n.add("Load", "D", bus="B", p_set=[1, 2, 3, 4.0])
    return n


# dangling bus
n = base()
n.generators.loc["G", "bus"] = "NOPE"
show("dangling bus", rt(n), n)
n = base()
n.generators.loc["G", "carrier"] = "wind"
show("undeclared carrier", rt(n), n)
# custom type
n = base()
n.line_types.loc["MyCable"] = n.line_types.iloc[0]
n.add("Line", "L3", bus0="A", bus1="B", type="MyCable", length=5, s_nom=10)
n.calculate_dependent_values()
r = rt(n)
show("custom line type", r, n)
try:
    r.network.lpf()
    print("  lpf ok", r.network.lines.loc["L3", ["x_pu", "type"]].to_dict())
except Exception as e:
    print("  lpf fails", type(e).__name__, e)
# results
n = base()
n.lpf()
show("after lpf results", rt(n), n)
# names
n = base()
n.add("Bus", ["1", "007", "1.0", "nan", "TRUE", "#N/A"], v_nom=1.0)
n.add("Load", ["12"], bus="007", p_set=2)
n.add("Load", ["13"], bus="1.0", p_set=2)
show("odd names", rt(n), n)
print(rt(n).network.buses.index.tolist())
# sub-second/leap, float snaps
n = base()
n.set_snapshots([0.0, 0.1, 0.2, 0.30000000000000004])
n.loads_t.p_set = pd.DataFrame({"D": [1, 2, 3, 4.0]}, index=n.snapshots)
show("float snaps", rt(n), n)
n = base()
n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="250ms"))
n.loads_t.p_set = pd.DataFrame({"D": [1, 2, 3, 4.0]}, index=n.snapshots)
show("ms snaps", rt(n), n)


# native
def native(n):
    n = n.copy()
    p = d / "nat.xlsx"
    p.unlink(missing_ok=True)
    IO._write_excel(n, p)
    return read_excel(
        [p], {"custom_columns": W.custom_columns(), "columns": W.catalogue()}
    )


n = base()
n.lines["active"] = [False]
n.generators["note"] = ["x"]
n.add(
    "Transformer",
    "T",
    bus0="A",
    bus1="B",
    x=0.1,
    s_nom=5,
    tap_ratio=1.1,
    phase_shift=30,
    num_parallel=2,
    active=False,
)
show("native", native(n), n)
idx = pd.MultiIndex.from_product(
    [[2030, 2040], pd.date_range("2030-01-01", periods=3, freq="h")],
    names=["period", "timestep"],
)
n = base()
n.set_snapshots(idx)
n.loads_t.p_set = pd.DataFrame({"D": range(6)}, index=idx, dtype=float)
n.investment_period_weightings["years"] = [10, 5.0]
n.investment_period_weightings["objective"] = [7, 2.0]
n.snapshot_weightings["objective"] = 2.5
r = native(n)
show("native periods", r, n)
print(
    r.network.snapshot_weightings.head(1).values,
    r.network.investment_period_weightings.values,
    r.network.snapshots[:1],
)
n = base()
n.line_types.loc["MyCable"] = n.line_types.iloc[0]
n.add("Line", "L3", bus0="A", bus1="B", type="MyCable", length=5, s_nom=10)
show("native custom type", native(n), n)
n = base()
n.add("Bus", ["1", "007"], v_nom=1.0)
n.add("Load", "12", bus="007", p_set=[5, 6, 7, 8.0])
show("native numeric names", native(n), n)
