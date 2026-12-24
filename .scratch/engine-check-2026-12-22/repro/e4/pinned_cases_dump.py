# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""dump the four pinned cases' arrays; usage: python cmp4.py out.npz (cwd=backend)"""

import json
import sys

sys.path[:0] = [".", "tests"]
import numpy as np  # noqa: E402
import test_adequacy_common_cause as B  # noqa: E402
import test_adequacy_mc_pockets_zonal as D  # noqa: E402
import test_adequacy_profiled_units as C  # noqa: E402
import test_adequacy_rbd as A  # noqa: E402
from services.adequacy import mc  # noqa: E402

o = {}
o["rbd"] = mc.sample_capacity(A._units(), 200, 16, 1234, exclude={2}, periods=A.PERIODS)
o["cc_cap"] = mc.sample_capacity(B._units(), 300, 8, 11)
o["cc_states"] = mc.sample_unit_states(B._units(), 300, 8, 11)
l, e = mc.simulate(B._fleet(H=2000), draws=20, seed=5)
o["cc_lole"], o["cc_eue"] = l, e
o["m2"] = mc.sample_capacity(
    C._units_csv(C.BENCH / "rbts_units.csv"), 8736, 64, 20260828
)
t = {}
z = D._golden_zonal()
bl = D.simulate_zonal_blocks(z, draws=64, seed=11, trace=t)
for k, v in bl.items():
    o[f"b5_{k}_lole"], o[f"b5_{k}_eue"] = v
o["b5_trace"] = json.dumps(t, default=lambda x: np.asarray(x).tolist())
o["b5_res"] = json.dumps(
    D.zonal_mc_adequacy(z, draws=64, seed=11, batch=32, cov_target=1.0, max_draws=64),
    default=lambda x: np.asarray(x).tolist(),
)
np.savez(sys.argv[1], **o)
