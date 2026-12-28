# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-13 and E4-14 on one small site, against full enumeration.

Site: engines of 20, 15 and 10 MW (outage rates 0.05, 0.05, 0.1), load 6 to 44 MW, a 12 MW grid link (0.02). Grid: units of 30 and 25 MW (0.04, 0.1), 35 MW of load.
Run from pypsa-gui/backend.
"""

import sys

sys.path[:0] = [".", "tests"]
import tests.conftest  # noqa: E402, F401
from services.adequacy.link_supply import loop_scope, sampled_fleet  # noqa: E402
from services.adequacy.mc import mc_adequacy  # noqa: E402
from tests.test_adequacy_copt_site import DIESELS, _copt, _counted, _site  # noqa: E402

LINK, GRID, TOWN = (12.0, 1.0, 0.02), [(30.0, 0.04), (25.0, 0.1)], 35.0


def turned(p_max_pu):
    """The same link, drawn from the site to the grid."""
    n = _site(DIESELS, link=LINK, supply=GRID, grid_load=TOWN)
    n.links.loc["tie", ["bus0", "bus1", "p_min_pu", "p_max_pu"]] = [
        "hub",
        "grid",
        -1.0,
        p_max_pu,
    ]
    return n


n = _site(DIESELS, link=LINK, supply=GRID, grid_load=TOWN)
print("by enumeration", _counted(DIESELS, LINK, GRID, TOWN)[:2])
print("COPT screening", [_copt(n)["metrics"][k] for k in ("lole_hours", "eue_mwh")])
inputs = sampled_fleet(n, cfg=None)
inputs = inputs[0] if isinstance(inputs, tuple) else inputs
m = mc_adequacy(inputs, draws=20000, max_draws=20000, batch=1000, seed=1)
print(
    "the tab's Monte Carlo",
    {k: v for k, v in m.items() if k.startswith(("lole", "eue"))},
)
for way, p_max_pu in (("both ways", 1.0), ("only towards the site", 0.0)):
    n = turned(p_max_pu)
    print(f"drawn from the site, power {way}:", loop_scope(n).mode, [_copt(n)["metrics"][k] for k in ("lole_hours", "eue_mwh")])  # fmt: skip
