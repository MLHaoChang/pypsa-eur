# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""Excel workbook round trip, all component kinds, multi-period, per-hour series, custom columns."""

from common import *
from gridspine.ingest.excel_export import write_workbook
from gridspine.ingest.excel_import import read_excel
from services import excel_workbook as W
import inspect

n = pypsa.Network()
n.set_snapshots(
    pd.MultiIndex.from_product(
        [[2030, 2040], pd.date_range("2030-01-01", periods=6, freq="3h")],
        names=["period", "timestep"],
    )
)
n.investment_periods = [2030, 2040]
n.investment_period_weightings["years"] = [10, 15]
n.investment_period_weightings["objective"] = [8.1, 6.2]
n.snapshot_weightings.loc[:, :] = 3 * 487.0
n.meta = {"f_hz": 60}
for c in ("AC", "DC", "H2", "gas"):
    n.add("Carrier", c, co2_emissions=0.2 if c == "gas" else 0)
n.add("Bus", "a", v_nom=132.0, carrier="AC", v_mag_pu_set=1.03)
n.add("Bus", "b", v_nom=33.0, carrier="AC")
n.add("Bus", "c", v_nom=33.0, carrier="AC")
n.add("Bus", "h", carrier="H2")
n.buses["eh_poc"] = False
n.buses.loc["a", "eh_poc"] = True
n.buses["eh_sk_mva"] = 0.0
n.buses.loc["a", "eh_sk_mva"] = 2500.0
n.add(
    "Transformer",
    "T",
    bus0="a",
    bus1="b",
    s_nom=63,
    x=0.12,
    r=0.004,
    tap_ratio=1.05,
    phase_shift=150.0,
    num_parallel=2,
)
n.add(
    "Transformer",
    "Ts",
    bus0="a",
    bus1="b",
    type="63 MVA 110/20 kV",
    s_nom=63,
    tap_position=2,
    num_parallel=2,
)
n.add(
    "Line",
    "L",
    bus0="b",
    bus1="c",
    r=0.1,
    x=0.3,
    b=1e-4,
    g=1e-6,
    s_nom=50,
    length=3,
    num_parallel=2,
)
n.add("Line", "Loff", bus0="b", bus1="c", r=0.1, x=0.3, s_nom=50, active=False)
n.add(
    "Generator",
    "g",
    bus="a",
    carrier="gas",
    control="Slack",
    p_nom=100,
    marginal_cost=50,
    committable=True,
    min_up_time=2,
    start_up_cost=100,
)
n.add(
    "Generator",
    "g2",
    bus="b",
    carrier="gas",
    p_nom_extendable=True,
    p_nom_max=50,
    capital_cost=1e4,
    build_year=2040,
    lifetime=20,
)
n.generators_t.p_max_pu["g2"] = np.linspace(0, 1, 12)
n.add("Load", "l", bus="c", q_set=3.0)
n.loads_t.p_set["l"] = np.linspace(5, 10, 12)
n.add(
    "StorageUnit",
    "s",
    bus="b",
    p_nom=10,
    max_hours=4,
    efficiency_store=0.95,
    cyclic_state_of_charge=True,
)
n.add("Store", "st", bus="h", e_nom=100, e_cyclic=True)
n.add(
    "Link",
    "ely",
    bus0="b",
    bus1="h",
    bus2="c",
    efficiency=0.7,
    efficiency2=0.1,
    p_nom=10,
)
n.links_t.efficiency["ely"] = np.linspace(0.6, 0.7, 12)
n.add("Link", "hvdc", bus0="a", bus1="c", p_nom=20, p_min_pu=-1, efficiency=0.98)
n.add("ShuntImpedance", "cap", bus="b", b=0.01, g=0.0001)
n.add(
    "GlobalConstraint",
    "co2",
    type="primary_energy",
    carrier_attribute="co2_emissions",
    sense="<=",
    constant=1e5,
)

b = W._write(n, None, template=False)
p = OUT / "x.xlsx"
p.write_bytes(b)
gs = W._gs()
src = inspect.getsource(W.prepare)
r = read_excel([p], {"custom_columns": W.custom_columns()}) if False else None
prep = W.prepare(b, "x.xlsx", new_project=True)
m = [v for v in vars(prep).values() if isinstance(v, pypsa.Network)][0]
rep = [v for v in vars(prep).values() if hasattr(v, "unmapped")]
print(
    "unmapped:",
    [(u.source_item, u.reason[:90]) for u in (rep[0].unmapped if rep else [])],
)
print("warnings", rep[0].warnings if rep else None)
print(
    "meta",
    n.meta,
    m.meta,
    "weights",
    m.snapshot_weightings.equals(n.snapshot_weightings),
    m.investment_period_weightings.equals(n.investment_period_weightings),
)
for c in (
    "buses",
    "lines",
    "transformers",
    "generators",
    "loads",
    "links",
    "storage_units",
    "stores",
    "shunt_impedances",
    "global_constraints",
    "carriers",
):
    a, z = getattr(n, c), getattr(m, c)
    if list(a.index) != list(z.index):
        print(c, "INDEX", set(a.index) ^ set(z.index))
    for col in sorted(set(a) | set(z)):
        if col not in a or col not in z:
            print(
                " ",
                c,
                col,
                "only in",
                "source" if col in a else "import",
                (a if col in a else z)[col].unique()[:3],
            )
            continue
        x, y = a[col], z[col].reindex(a.index)
        if not all(
            (u == v)
            or (pd.isna(u) and pd.isna(v))
            or (isinstance(u, (int, float)) and np.isclose(u, v))
            for u, v in zip(x, y)
        ):
            print("  DIFF", c, col, x.to_dict(), y.to_dict())
for c in ("generators_t", "loads_t", "links_t"):
    for k, v in getattr(n, c).items():
        if len(v.columns):
            print(
                c,
                k,
                np.allclose(
                    v.values, getattr(m, c)[k].reindex(columns=v.columns).values
                ),
            )
print(
    n.investment_period_weightings,
    m.investment_period_weightings,
    n.snapshots.equals(m.snapshots),
)
print(
    m.transformers[
        ["type", "num_parallel", "tap_position", "tap_ratio", "phase_shift"]
    ],
    m.lines.active.to_dict(),
    m.links.filter(like="bus").to_dict("list"),
)
