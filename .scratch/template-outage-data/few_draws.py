# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
usage: few_draws.py <draws> <seeds> [assumed]

The single data centre's hub, without the transformer that is added in closed form: hours short per year in
many independent runs of the study's own simulator. "assumed" puts the old connection data (0.2 %, 12 h) back.
"""

import logging
import os
import sys
import warnings
from pathlib import Path

import numpy as np

R = str(Path(__file__).resolve().parents[2])
B = R + "/pypsa-gui/backend"
sys.path[:0] = [B, B + "/project_templates", B + "/tests", R]
os.chdir(B)
warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)


def main():
    import project_templates.eh_templates as T
    import test_energy_hub_critical_feeder as H
    from models.energy_hub import default_weak_flexible_pack
    from services.adequacy import mc_zonal

    draws, seeds = int(sys.argv[1]), int(sys.argv[2])
    got, orig = [], mc_zonal.zonal_mc_adequacy

    def keep(*a, **k):
        got.append((a, k))
        return orig(*a, **k)

    mc_zonal.zonal_mc_adequacy = keep
    n = T.BUILDERS["eh_datacenter"]()
    if "assumed" in sys.argv:
        n.links.loc["grid_import", ["outage_rate_value", "mttr_hours"]] = (0.002, 12.0)
    H._run(n, default_weak_flexible_pack())
    a, k = got[0]
    print({x: v for x, v in k.items() if x in ("draws", "max_draws", "seed")})
    lole, hi = [], []
    for s in range(seeds):
        r = orig(*a, **{**k, "draws": draws, "max_draws": draws, "seed": 1000 + s})
        lole.append(r["lole_hours"])
        hi.append(r["lole_ci"][1])
    lole, hi = np.array(lole), np.array(hi)
    print(
        f"RESULT {'0.2 %, 12 h' if 'assumed' in sys.argv else '0.21 %, 509.2 h'}: {seeds} runs of {draws} draws, "
        f"mean {lole.mean():.2f} +- {lole.std(ddof=1) / seeds**0.5:.2f} h/yr; "
        f"runs below 1 h/yr {np.mean(lole < 1):.0%}; upper end of the range below the mean "
        f"{np.mean(hi < lole.mean()):.0%}"
    )


if __name__ == "__main__":
    main()
