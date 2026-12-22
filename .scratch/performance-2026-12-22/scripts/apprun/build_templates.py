# ruff: noqa
"""Build the six real template networks + sidecars into the scratch dir (untracked in git)."""

import sys, pathlib, time, os

B = pathlib.Path("/home/user/pypsa-eur/pypsa-gui/backend")
PT = B / "project_templates"
sys.path[:0] = [str(B), str(PT)]
import eh_templates as T

OUT = pathlib.Path(__file__).parent / "templates"
for f in list(PT.glob("*.py")) + [PT / "business_case_presets"]:
    l = OUT / f.name
    if not l.exists():
        l.symlink_to(f)
for tid in [
    "eh_datacenter",
    "eh_datacenter_staged",
    "eh_h2_hub",
    "eh_h2_hub_staged",
    "eh_microgrid",
    "eh_microgrid_staged",
]:
    d = OUT / tid
    d.mkdir(exist_ok=True)
    t = time.time()
    n = T.BUILDERS[tid]()
    n.export_to_netcdf(str(d / "network.nc"))
    T.write_sidecars(d, tid)
    print(
        tid,
        len(n.snapshots),
        "snapshots",
        {
            c: len(getattr(n, c))
            for c in (
                "buses",
                "generators",
                "links",
                "storage_units",
                "stores",
                "loads",
            )
        },
        round(time.time() - t, 2),
        "s",
        flush=True,
    )
