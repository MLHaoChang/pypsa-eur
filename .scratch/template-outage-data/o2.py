# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""O2: LOLE of the staged data centre when a pocket store is empty at the start of a week in which its feeder is already out. arg: seed"""

import logging
import os
import pathlib
import sys
import warnings

B = str(pathlib.Path.cwd() / "pypsa-gui" / "backend")  # run from the repo root
B = B
sys.path[:0] = [B, B + "/project_templates", B + "/tests"]
os.chdir(B)
warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
import dataclasses  # noqa: E402

import project_templates.eh_templates as T  # noqa: E402
import test_energy_hub_critical_feeder as H  # noqa: E402
from models.energy_hub import default_weak_flexible_pack  # noqa: E402
from services.adequacy import mc, mc_zonal  # noqa: E402

got = {}
orig = mc_zonal.zonal_mc_adequacy


def cap(z, **k):
    got["z"] = z
    return orig(z, **{**k, "draws": 100})


mc_zonal.zonal_mc_adequacy = cap

H._run(T.BUILDERS["eh_datacenter_staged"](), default_weak_flexible_pack())
z = got["z"]
hub = z.hub
print(
    "pocket",
    [(p.name, p.feeders, p.units, p.stores) for p in hub.pockets],
    "H",
    hub.residual.size,
    hub.periods,
    "ny",
    hub.nyears,
)
print("stores", [(s.name, s.p_nom_mw, s.e_nom_mwh) for s in hub.storage])
starts = {a for _, a, _ in hub.periods}
od = mc._PocketRun.dispatch


def patched(self, h, deficit, soc, *a):
    if h in starts:
        for k in range(len(self.pockets)):
            soc[self.in_pocket[k][:, None] & self.cuts[k][h][None, :]] = 0.0
    return od(self, h, deficit, soc, *a)


seed = int(sys.argv[1])


def run(z, f, draws=4000):
    mc._PocketRun.dispatch = f
    o = mc_zonal.simulate_zonal_blocks(z, draws=draws, seed=seed)
    return sum(v[0] for v in o.values()) / hub.nyears


# only the feeder can fail: everything else perfect
q = hub.pockets[0].feeders[0]
for nm, zz in (("shipped", z),):
    a, b = run(zz, od), run(zz, patched)
    d = b - a
    print(
        nm,
        f"full {a.mean():.3f} +- {a.std() / len(a) ** 0.5:.3f}",
        f"empty-if-out {b.mean():.3f}",
        f"diff {d.mean():.4f} +- {d.std() / len(d) ** 0.5:.4f}",
        flush=True,
    )
big = dataclasses.replace(
    z,
    hub=dataclasses.replace(
        hub,
        storage=tuple(
            dataclasses.replace(s, p_nom_mw=60.0, e_nom_mwh=240.0)
            if s.name in hub.pockets[0].stores
            else s
            for s in hub.storage
        ),
    ),
)
a, b = run(big, od, 8000), run(big, patched, 8000)
d = b - a
print(
    "60 MW/240 MWh",
    f"full {a.mean():.3f} +- {a.std() / len(a) ** 0.5:.3f}",
    f"empty-if-out {b.mean():.3f}",
    f"diff {d.mean():.4f} +- {d.std() / len(d) ** 0.5:.4f}",
    flush=True,
)
