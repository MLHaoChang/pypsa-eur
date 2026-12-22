# ruff: noqa
"""Overwrite network.nc of x_* projects. usage: mkscale.py DATA. Base = saved p_eh_datacenter inputs from the template builder."""

import sys, pathlib, importlib.util, glob
import numpy as np, pandas as pd, pypsa

S = pathlib.Path("/tmp/perf/api")
data = sys.argv[1]
B = "/home/user/pypsa-eur/pypsa-gui/backend"
sys.path.insert(0, B)
sys.dont_write_bytecode = True
src = S / data / "projects"


def d(n):
    return next(src.glob(f"*/{n}"))


def load():
    return pypsa.Network(str(d("x_snap_168") / "base_copy.nc"))


import shutil

b = d("x_snap_168") / "base_copy.nc"
if not b.exists():
    shutil.copy(d("x_snap_168") / "network.nc", b)
print(
    {c.name: len(c.static) for c in load().components if len(c.static)},
    load().generators.committable.sum() if "committable" in load().generators else None,
    load().generators.p_nom_extendable.sum(),
    load().snapshots.nlevels,
    load().snapshot_weightings.iloc[0].to_dict(),
)
for h in (24, 168, 1344, 8760):
    n = load()
    base = n.snapshots
    t0 = pd.Timestamp("2030-01-01")
    dyn = {
        c.name: {a: df.copy() for a, df in c.dynamic.items() if len(df.columns)}
        for c in n.components
    }
    idx = pd.date_range(t0, periods=h, freq="h", name="snapshot")
    n.set_snapshots(idx)
    n.snapshot_weightings.loc[:, :] = 8760 / h
    k = np.arange(h) % len(base)
    for c, ds in dyn.items():
        for a, df in ds.items():
            n.components[c].dynamic[a] = pd.DataFrame(
                df.values[k], index=idx, columns=df.columns
            )
    n.export_to_netcdf(d(f"x_snap_{h}") / "network.nc")
for m in (1, 10, 40):
    n = load()
    o = pypsa.Network()
    o.set_snapshots(n.snapshots)
    o.snapshot_weightings.loc[:, :] = n.snapshot_weightings.values
    n.carriers.pipe(lambda x: o.add("Carrier", x.index, **{k: v for k, v in x.items()}))
    for i in range(m):
        q = lambda s: s if i == 0 else f"{s} #{i}"
        for cls in ("Bus", "Generator", "Load", "Link", "StorageUnit", "Store", "Line"):
            c = n.components[cls]
            df = c.static
            if not len(df):
                continue
            for nm, row in df.iterrows():
                kw = {
                    k: v
                    for k, v in row.items()
                    if k in c.defaults.index
                    and k not in ("control", "sub_network")
                    and c.defaults.loc[k, "status"].startswith("Input")
                    and not (isinstance(v, float) and np.isnan(v))
                }
                for k in list(kw):
                    if k.startswith("bus") and kw[k]:
                        kw[k] = q(kw[k])
                    if k == "name":
                        kw.pop(k)
                for a, ts in c.dynamic.items():
                    if nm in ts.columns and c.defaults.loc[a, "status"].startswith(
                        "Input"
                    ):
                        kw[a] = ts[nm]
                o.add(cls, q(nm), **kw)
    o.meta = n.meta
    o.export_to_netcdf(d(f"x_ast_{m}") / "network.nc")
    print(
        m,
        len(o.buses),
        len(o.generators) + len(o.links) + len(o.storage_units) + len(o.loads),
    )
