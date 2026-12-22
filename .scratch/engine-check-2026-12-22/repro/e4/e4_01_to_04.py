# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Findings E4-01 to E4-04: engine figure against enumeration, float64 and LP.

PYTHONPATH=<repo>/pypsa-gui/backend:<repo> python e4_01_to_04.py   (about 1 min)
"""

import itertools
import logging
import threading
import warnings
from math import comb
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa

warnings.filterwarnings("ignore")
logging.disable(logging.ERROR)
from services.adequacy import mc as M  # noqa: E402
from services.adequacy.copt import CoptUnit  # noqa: E402
from services.adequacy.copt_endpoint import build_copt_payload  # noqa: E402
from services.adequacy.eh_study import certification_verdict  # noqa: E402
from services.adequacy.link_supply import sampled_fleet  # noqa: E402

H = 8760


def enum(caps, q, load):
    lole = eens = 0.0
    for s in itertools.product((0, 1), repeat=len(caps)):
        p = np.prod([(1 - q) if b else q for b in s])
        short = max(load - sum(c * b for c, b in zip(caps, s)), 0.0)
        lole += H * p * (short > 1e-9)
        eens += H * p * short
    return lole, eens


def net(caps, q, load, mttr=50.0):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=H, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=load)
    for i, c in enumerate(caps):
        n.add(
            "Generator",
            f"g{i}",
            bus="b",
            p_nom=c,
            carrier="genset",
            outage_rate_value=q,
            outage_rate_basis="FOR",
            mttr_hours=mttr,
        )
    return n


def e4_01():
    print("E4-01 COPT on a 1 MW grid: LOLE h, EENS MWh; engine | enumeration")
    cfg = SimpleNamespace(voll=0, multi_investment_periods=False)
    for caps, load in (
        ([2.5] * 6, 12.5),
        ([37.4] * 3, 74.6),
        ([0.8] * 4, 2.4),
        ([10.5], 10.9),
        ([3.0] * 6, 15.0),
    ):
        m = build_copt_payload(net(caps, 0.05, load), cfg, get_lock=threading.Lock)[
            "metrics"
        ]
        e = enum(caps, 0.05, load)
        print(
            f"  {len(caps)} x {caps[0]} MW, load {load}: {m['lole_hours']:.1f}, {m['eue_mwh']:.1f} | {e[0]:.1f}, {e[1]:.1f}"
        )


def e4_02():
    print(
        "E4-02 Monte Carlo capacity in float32: LOLE h; engine | same paths in float64 | enumeration"
    )
    for caps, q, load in (
        ([33.3] * 4, 0.02, 99.9),
        ([100.1] * 2, 0.01, 100.1),
        ([100.1], 0.0, 100.1),
    ):
        inp = sampled_fleet(net(caps, q, load))
        m = M.mc_adequacy(inp, draws=300, max_draws=300, seed=1)
        st = M.sample_unit_states(
            inp.units, H, 300, np.random.SeedSequence(1).spawn(1)[0]
        )
        f64 = ((load - np.tensordot(np.array(caps), st, axes=1)) > 1e-6).sum(1).mean()
        print(
            f"  {len(caps)} x {caps[0]} MW, load {load}: {m['lole_hours']:.1f} | {f64:.1f} | {enum(caps, q, load)[0]:.1f}"
        )


def e4_03():
    print(
        "E4-03 storage at a 3 h step: 10 MW load, 12 h without sun, 10 MW / 40 MWh battery"
    )
    for freq, w, k in (("h", 1.0, 48), ("3h", 3.0, 16)):
        n = pypsa.Network()
        n.set_snapshots(pd.date_range("2030-01-01", periods=k, freq=freq))
        n.snapshot_weightings.loc[:, :] = w
        hour = np.arange(k) * w
        n.add("Bus", "b", carrier="AC")
        n.add("Load", "l", bus="b", p_set=10.0)
        sun = pd.Series(
            np.where((hour >= 12) & (hour < 24), 0.0, 1.0), index=n.snapshots
        )
        n.add("Generator", "sun", bus="b", p_nom=20.0, carrier="solar", p_max_pu=sun)
        n.add(
            "Generator",
            "tiny",
            bus="b",
            p_nom=0.001,
            carrier="x",
            outage_rate_value=0.01,
            outage_rate_basis="FOR",
            mttr_hours=10.0,
        )
        n.add(
            "StorageUnit",
            "bat",
            bus="b",
            p_nom=10.0,
            max_hours=4.0,
            carrier="x",
            state_of_charge_initial=40.0,
        )
        m = M.mc_adequacy(sampled_fleet(n), draws=100, max_draws=100, seed=1)
        n.add("Generator", "voll", bus="b", p_nom=100.0, marginal_cost=1000.0)
        n.optimize(solver_name="highs", log_to_console=False)
        lp = (n.generators_t.p["voll"] * n.snapshot_weightings.generators).sum()
        print(
            f"  step {freq}: engine LOLE {m['lole_hours']:.1f} h, EENS {m['eue_mwh']:.1f} MWh | by hand 8 h, 80 MWh | LP {lp:.1f} MWh"
        )


def e4_04(runs=150):
    print(
        "E4-04 a run that sees no shortfall is certified (168 h week, weight 52.14, repair 50 h, 500 draws)"
    )
    for q, n, k, goal in ((0.0185, 2, 1, 2.0), (0.0107, 3, 2, 0.5)):
        true = H * sum(comb(n, j) * q ** (n - j) * (1 - q) ** j for j in range(k))
        units = tuple(CoptUnit(f"g{i}", 10.0, q, mttr_hours=50.0) for i in range(n))
        inp = M.MCInputs(
            units=units,
            residual=np.full(168, 10.0 * k),
            weights=np.full(168, H / 168),
            periods=(("ALL", 0, 168),),
            nyears=1.0,
        )
        passes = zero = 0
        for s in range(runs):
            m = M.mc_adequacy(inp, draws=500, seed=s)
            zero += m["lole_hours"] == 0
            passes += (
                certification_verdict(
                    lole_ci=m["lole_ci"],
                    target_h=goal,
                    n_samples=m["n_samples"],
                    resolution_floor_h=m["resolution_floor_h"],
                )[0]
                == "pass"
            )
        print(
            f"  {k} of {n}, true LOLE {true:.2f} h/yr, goal {goal}: certified in {100 * passes / runs:.0f} % of runs "
            f"({100 * zero / runs:.0f} % saw no shortfall and report a 95 % range of 0 to 0)"
        )


if __name__ == "__main__":
    e4_01()
    e4_02()
    e4_03()
    e4_04()
