# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""usage: o2grid.py <tid> <A|A220|B|spare|two|now> <draws>: LOLE with stores full, and with every store of the hub empty in a week that begins with the connection out."""

import logging
import os
import sys
import warnings
from pathlib import Path

R = str(Path(__file__).resolve().parents[2])
B = R + "/pypsa-gui/backend"
sys.path[:0] = [B, B + "/project_templates", B + "/tests", R]
os.chdir(B)
warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
import project_templates.eh_templates as T  # noqa: E402
import test_energy_hub_critical_feeder as H  # noqa: E402
from models import energy_hub as M  # noqa: E402
from services.adequacy import mc, mc_zonal  # noqa: E402
from services.adequacy.bop import series_rate_and_repair, unavailability  # noqa: E402

tid, opt, draws = sys.argv[1], sys.argv[2], int(sys.argv[3])
parts = {
    "A": [(1 / 30, 120.0), (1 / 48, 15.0)],
    "B": [(1 / 65, 1178.5), (1 / 48, 15.0)],
    "A220": [(1 / 20, 180.0), (1 / 48, 15.0)],
    "spare": [(1 / 65, 192.0), (1 / 48, 15.0)],
    # Two transformers, either enough: both out at once is 0.04 h/yr, left out here.
    "two": [(1 / 48, 15.0)],
}
n = T.BUILDERS[tid]()
if opt != "now":
    lam, r = series_rate_and_repair(parts[opt])
    n.links.loc["grid_import", ["outage_rate_value", "mttr_hours"]] = (
        unavailability(lam, r),
        r,
    )
print(
    tid, opt, n.links.loc["grid_import", ["outage_rate_value", "mttr_hours"]].tolist()
)
got = {}
orig = mc_zonal.zonal_mc_adequacy


def cap(z, **k):
    got["z"] = z
    got["k"] = {a: b for a, b in k.items() if a not in ("draws", "seed")}
    return orig(z, **{**k, "draws": 100})


mc_zonal.zonal_mc_adequacy = cap
pack = getattr(M, f"default_{T.TEMPLATE_META[tid]['recommended_archetype']}_pack")()
rep = H._run(n, pack)
if "z" not in got:
    print("not the zonal sampler")
    sys.exit()
z = got["z"]
hub = z.hub
print(
    "stores",
    [(s.name, round(s.p_nom_mw, 1), round(s.e_nom_mwh, 1)) for s in hub.storage],
    "pockets",
    [p.name for p in hub.pockets],
    "ny",
    hub.nyears,
    "periods",
    len(hub.periods),
    got["k"],
)
starts = {a for _, a, _ in hub.periods}
st = {"on": False, "mask": None}
oo = mc_zonal._AreaState.offer
od = mc_zonal._dispatch
pd_ = mc._PocketRun.dispatch


def offer(self, h):
    o = oo(self, h)
    if st["on"] and h in starts:
        m = o[0] <= 0
        st["mask"] = m if st["mask"] is None else st["mask"] & m
    return o


def empty(soc):
    if st["mask"] is not None:
        soc[:, st["mask"]] = 0.0
        st["n"] = st.get("n", 0) + int(st["mask"].sum())
        st["mask"] = None


def d1(deficit, soc, *a):
    empty(soc)
    return od(deficit, soc, *a)


def d2(self, h, deficit, soc, *a):
    empty(soc)
    return pd_(self, h, deficit, soc, *a)


mc_zonal._AreaState.offer = offer
mc_zonal._dispatch = d1
mc._PocketRun.dispatch = d2


def run(on):
    st["on"] = on
    o = mc_zonal.simulate_zonal_blocks(z, draws=draws, seed=11)
    return sum(v[0] for v in o.values()) / hub.nyears


a, b = run(False), run(True)
d = b - a
e = lambda x: x.std(ddof=1) / len(x) ** 0.5  # noqa: E731
print(
    f"RESULT {tid} {opt} full {a.mean():.3f} +- {e(a):.3f} empty {b.mean():.3f} diff {d.mean():.4f} +- {e(d):.4f} weeks-out {st.get('n', 0)}",
    flush=True,
)
