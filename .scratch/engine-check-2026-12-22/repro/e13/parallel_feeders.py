# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Two parallel feeders to a 2 MW load that must stay on: the hours a year the hub
study adds for them (``critical_feeders``), beside the count by hand.

    PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/repro/e13/parallel_feeders.py
"""

import pandas as pd
import pypsa
from services.adequacy import critical_feeders as cf
from services.adequacy.eh_stages import _critical_pockets
from services.adequacy.link_supply import loop_scope
from services.adequacy.mc import snapshot_inputs

Q = 0.005


def added(size, active=(True, True)):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8760, freq="h"))
    n.add("Bus", ["hub", "it"], carrier="AC")
    n.add("Generator", "g", bus="hub", p_nom=50.0)
    n.add("Load", "it", bus="it", p_set=2.0)
    n.add("Link", ["a", "b"], bus0="hub", bus1="it", p_nom=size, carrier="AC",
          outage_rate_value=Q, outage_rate_basis="FOR", mttr_hours=72.0)  # fmt: skip
    n.links["active"] = list(active)
    n.buses["eh_critical"] = [False, True]
    pockets = _critical_pockets(
        n, loop_scope(n), inputs := snapshot_inputs(n), cfg=None
    )
    return cf.pocket_terms(pockets, inputs.weights)


for name, args, hand in [
    ("two feeders of 2 MW", (2.0,), Q * Q),
    ("two feeders of 1 MW", (1.0,), 1 - (1 - Q) ** 2),
    ("two feeders of 2 MW, one switched off", (2.0, (True, False)), Q),
]:
    hours, mwh = added(*args)
    print(f"{name}: study {hours:.3g} h, {mwh:.3g} MWh; by hand {hand * 8760:.3g} h")
