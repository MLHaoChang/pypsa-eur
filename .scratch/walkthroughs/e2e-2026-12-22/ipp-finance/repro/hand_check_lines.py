import pypsa
import glob
import logging

logging.disable(50)
import pandas as pd

pd.set_option("display.width", 250, "display.max_columns", 40)
f = glob.glob(
    "/tmp/claude-0/s/235147101268/scratchpad/projects/**/network.nc", recursive=True
)[0]
n = pypsa.Network(f)
P = n.links_t.p0
print(n.links[["efficiency", "p_nom_opt"]])
for a in ("ic_export_price", "ic_import_price", "ic_energy_price"):
    print(a, (n.links_t[a]).describe().loc[["mean", "min", "max"]].to_dict())
g = n.links_t.p0
exp = (-n.links_t.p1["grid_export"] * n.links_t["ic_export_price"]["grid_export"]).sum()
imp = (g["grid_import"] * n.links_t["ic_energy_price"]["grid_import"]).sum()
print(
    "export rev",
    exp,
    "import wholesale",
    imp,
    "net charge",
    20 * g["grid_import"].sum(),
    (g["grid_import"] * n.links_t["ic_import_price"]["grid_import"]).sum(),
)
px = n.links_t["ic_export_price"]["grid_export"]
gp = n.generators_t.p
for a, k in (("wind_farm", 65), ("pv_plant", 50)):
    print(
        a,
        "ppa settle @70%",
        (0.7 * gp[a] * (k - px)).sum(),
        (0.7 * gp[a]).sum(),
        (px * gp[a]).sum() / gp[a].sum(),
    )
cols = [
    c
    for c in n.generators.columns
    if any(k in c for k in ("cost", "life", "fom", "ic_", "eh_", "invest", "overnight"))
]
print(n.generators[cols].T.to_string())
cols = [
    c
    for c in n.storage_units.columns
    if any(
        k in c
        for k in (
            "cost",
            "life",
            "fom",
            "ic_",
            "eh_",
            "invest",
            "overnight",
            "hours",
            "repl",
        )
    )
]
print(n.storage_units[cols].T.to_string())
print(n.meta.keys() if n.meta else "")
d = n.storage_units_t.p_dispatch["bess"].sum()
print(
    "cycles/yr",
    d / (n.storage_units.p_nom_opt["bess"] * 2),
    "inv neg hours exp at neg",
    ((-n.links_t.p1["grid_export"])[px < 0]).sum(),
)
q = px.where(px >= 0)
t = sum((0.7 * gp[a] * (k - q)).sum() for a, k in (("wind_farm", 65), ("pv_plant", 50)))
print("PPA suspended<0", t)
for y, ds in ((2031, 1), (2039, 9)):
    print(
        y,
        sum(
            (0.7 * gp[a] * (1 - dg) ** ds * (k - q * 1.02**ds)).sum()
            for a, k, dg in (("wind_farm", 65, 0.003), ("pv_plant", 50, 0.005))
        ),
        sum(
            (0.7 * gp[a] * (k - q * 1.02**ds)).sum()
            for a, k in (("wind_farm", 65), ("pv_plant", 50))
        ),
    )
bess = 32.240543


def ann(r, L):
    return r / (1 - (1 + r) ** -L)


b = n.storage_units.p_nom_opt["bess"]
r = 0.07
print(
    "LP cap cost check",
    213927.9 * ann(r, 10) + 2 * 189861 * ann(r, 25) + 722.0066,
    " cells @6y",
    213927.9 * ann(r, 10) + 2 * 189861 * ann(r, 6) + 722,
)
