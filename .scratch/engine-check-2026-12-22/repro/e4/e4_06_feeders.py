# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-06: a must-stay-on bus behind feeders that cannot carry it alone.

Each case runs the hub study's own certification. The right figure is an
enumeration of the feeders' states at their solved MW (the hub is never short).
"""

import itertools
import logging

logging.disable(logging.WARNING)
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
)


def second(n, **kw):
    n.add(
        "Link",
        "crit_feeder_2",
        **{
            **dict(
                bus0="island", bus1="crit", p_nom=20.0, efficiency=1.0, carrier="AC"
            ),
            **kw,
        },
    )
    n.links.at["crit_feeder_2", "eh_role"] = ""
    n.links.at["crit_feeder_2", "outage_rate_value"] = 0.01
    n.links.at["crit_feeder_2", "mttr_hours"] = 8.0
    return n


def exact(n, load=10.0):
    f = [x for x in n.links.index if x.startswith("crit_feeder")]
    mw = {
        x: (
            n.links.at[x, "p_nom_opt"]
            if n.links.at[x, "p_nom_extendable"]
            else n.links.at[x, "p_nom"]
        )
        * bool(n.links.at[x, "active"])
        for x in f
    }
    lole = eue = 0.0
    for up in itertools.product((0, 1), repeat=len(f)):
        p = 1.0
        for x, u in zip(f, up):
            q = n.links.at[x, "outage_rate_value"]
            p *= (1 - q) if u else q
        short = max(0.0, load - sum(mw[x] * u for x, u in zip(f, up)))
        lole += 8760 * p * (short > 1e-6)
        eue += 8760 * p * short
    return mw, lole, eue


def case(label, n):
    r = _run(n, _pack())
    s = r.sections["certification"]
    p = s.payload or {}
    mw, l, e = exact(n)
    print(
        f"{label}\n  MW {mw}\n  engine LOLE {r.mc_lole_h} EUE {p.get('eue_mwh')} verdict {p.get('verdict')} | exact {l:.4g} h, {e:.4g} MWh"
    )
    print(
        "  note:",
        (s.note or "")[:200],
        "|",
        (p.get("critical_feeder_note") or "")[:260],
        flush=True,
    )


if __name__ == "__main__":
    case("two 20 MW feeders, 10 MW load", second(_hub_with_one_critical_feeder()))
    n = second(_hub_with_one_critical_feeder(), p_nom=6.0)
    n.links.at["crit_feeder", "p_nom"] = 6.0
    case("two 6 MW feeders, 10 MW load", n)
    case(
        "second feeder extendable, the solve builds 0",
        second(
            _hub_with_one_critical_feeder(),
            p_nom=0.0,
            p_nom_extendable=True,
            p_nom_max=50.0,
            capital_cost=1000.0,
        ),
    )
    case(
        "second feeder switched off",
        second(_hub_with_one_critical_feeder(), active=False),
    )
    # Second route: the dispatch itself with one of the two 6 MW feeders out, and the
    # engine's own simulation of the two feeders as units facing the pocket's load.
    from services.adequacy import mc
    from services.adequacy.copt import CoptUnit as CapacityUnit
    import numpy as np

    n = second(_hub_with_one_critical_feeder(), p_nom=0.0)
    n.links.at["crit_feeder", "p_nom"] = 6.0
    n.add("Generator", "shed", bus="crit", p_nom=1000.0, marginal_cost=1e4)
    n.optimize(solver_name="highs", output_flag=False)
    print(
        "LP, one 6 MW feeder left: shed MW",
        n.generators_t.p["shed"].min(),
        n.generators_t.p["shed"].max(),
    )
    u = tuple(
        CapacityUnit(name=x, capacity_mw=6.0, q=0.01, mttr_hours=8.0) for x in "ab"
    )
    inp = mc.MCInputs(
        units=u,
        residual=np.full(8760, 10.0),
        weights=np.ones(8760),
        periods=(("ALL", 0, 8760),),
        storage=(),
        nyears=1.0,
    )
    r = mc.mc_adequacy(inp, draws=500, seed=1)
    print(
        "simulation of the two feeders as units:",
        r["lole_hours"],
        r["lole_ci"],
        r["eue_mwh"],
    )
