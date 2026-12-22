# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Engine check E2: the app's AC power flow against values it did not make.

* the IEEE 14-bus case: voltages and angles from the University of Washington
  Power Systems Test Case Archive (Common Data Format, solved case), losses
  13.39 MW and slack 232.4 MW from the same case;
* a transformer with a tap on either side and a phase shift, against an
  admittance matrix written out here.
"""

from __future__ import annotations

import logging
import queue
from pathlib import Path

import numpy as np
import pypsa
import pytest

from services.ac_pf_service import run_ac_pf_stage
from services.solver_service import SolverConfig

REPO = Path(__file__).resolve().parents[3]

#: Bus: (pu, degrees), as published.
IEEE14 = {
    1: (1.060, 0.0),
    2: (1.045, -4.98),
    3: (1.010, -12.72),
    4: (1.019, -10.33),
    5: (1.020, -8.78),
    6: (1.070, -14.22),
    7: (1.062, -13.37),
    8: (1.090, -13.36),
    9: (1.056, -14.94),
    10: (1.051, -15.10),
    11: (1.057, -14.79),
    12: (1.055, -15.07),
    13: (1.050, -15.16),
    14: (1.036, -16.04),
}


def _flow(n: pypsa.Network) -> dict:
    logging.disable(logging.CRITICAL)
    try:
        assert n.optimize(solver_name="highs")[0] == "ok"
        out = run_ac_pf_stage(n, SolverConfig(), queue.Queue())
    finally:
        logging.disable(logging.NOTSET)
    assert out["ac_pf_converged_count"] == out["ac_pf_total_snapshots"]
    return out["ac_pf_results"]


def test_ieee_14_bus_matches_the_published_solution():
    from gridspine.ingest.psse_import import read_psse

    raw = REPO / "tests/gridspine/fixtures/psse/case14.raw"
    n = read_psse([raw], {}).network
    # Buses 2, 3, 6 and 8 as published (40, 0, 0, 0 MW); bus 1 takes the rest.
    n.generators["p_nom"] = 1000.0
    n.generators["p_min_pu"] = -1.0
    for gen, mw in zip(n.generators.index[1:], (40.0, 0.0, 0.0, 0.0)):
        n.generators.loc[gen, ["p_min_pu", "p_max_pu"]] = mw / 1000.0
    n.lines["s_nom"] = 1e4
    r = _flow(n)
    v = r["buses_t.v_mag_pu"].iloc[0].to_numpy()
    angle = np.degrees(r["buses_t.v_ang"].iloc[0].to_numpy())
    published = np.array([IEEE14[int(k)] for k in n.buses["psse_number"]])
    assert np.abs(v - published[:, 0]).max() < 2e-3
    assert np.abs(angle - published[:, 1]).max() < 0.03
    slack = r["generators_t.p"].iloc[0].iloc[0]
    assert slack == pytest.approx(232.4, abs=0.1)
    assert slack + 40.0 - n.loads["p_set"].sum() == pytest.approx(13.39, abs=0.01)


@pytest.mark.parametrize("tap_side", [0, 1])
@pytest.mark.parametrize("shift", [0.0, 30.0, -150.0])
def test_transformer_tap_and_phase_shift(tap_side, shift):
    n = pypsa.Network()
    n.add("Bus", "hv", v_nom=110.0)
    n.add("Bus", "lv", v_nom=20.0)
    n.add("Generator", "g", bus="hv", p_nom=500.0, marginal_cost=1.0, control="Slack")
    n.add("Load", "d", bus="lv", p_set=60.0, q_set=15.0)
    n.add(
        "Transformer",
        "t",
        bus0="hv",
        bus1="lv",
        s_nom=80.0,
        r=0.004,
        x=0.12,
        tap_ratio=1.05,
        tap_side=tap_side,
        phase_shift=shift,
        model="pi",
    )
    r = _flow(n)
    # By hand, 1 MVA base: behind the ideal ratio the load sees a source E and
    # the series impedance. A tap on side 0 lowers E; on side 1 it raises the
    # terminal voltage behind the impedance. V1 = E - z conj(S / V1).
    z = complex(0.004, 0.12) / 80.0
    source = 1.0 / 1.05 if tap_side == 0 else 1.0
    inner = complex(source)
    for _ in range(200):
        inner = source - z * np.conj(complex(60.0, 15.0) / inner)
    lv = inner * (1.05 if tap_side == 1 else 1.0)
    lv *= np.exp(-1j * np.radians(shift))
    v = r["buses_t.v_mag_pu"].iloc[0]["lv"]
    angle = r["buses_t.v_ang"].iloc[0]["lv"]
    assert v * np.exp(1j * angle) == pytest.approx(lv, abs=1e-8)
    loss = abs(complex(60.0, 15.0) / inner) ** 2 * z.real
    assert r["generators_t.p"].iloc[0]["g"] == pytest.approx(60.0 + loss, abs=1e-6)
