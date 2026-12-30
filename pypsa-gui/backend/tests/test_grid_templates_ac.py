# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The shipped grid templates carry the case they are named after (engine check E2-01, E2-04).

Each published operating point is written out here: IEEE 14-bus from MATPOWER's ``case14``, New England from its
``case39``. The flow is PyPSA's.
"""

from __future__ import annotations

import queue
import warnings

import pandas as pd
import pytest

from project_templates import _build
from services.ac_pf_service import run_ac_pf_stage
from services.solver_service import SolverConfig

#: Voltage (pu) and angle (degrees) of buses 1 to 14.
CASE14 = [
    (1.060, 0.00), (1.045, -4.98), (1.010, -12.72), (1.019, -10.33), (1.020, -8.78), (1.070, -14.22), (1.062, -13.37),
    (1.090, -13.36), (1.056, -14.94), (1.051, -15.10), (1.057, -14.79), (1.055, -15.07), (1.050, -15.16), (1.036, -16.04),
]  # fmt: skip
CASE14_LOAD, CASE14_LOSS = 259.0, 13.393
CASE39_DISPATCH = {
    "G_BUS_30": 250, "G_BUS_32": 650, "G_BUS_33": 632, "G_BUS_34": 508, "G_BUS_35": 650, "G_BUS_36": 560,
    "G_BUS_37": 540, "G_BUS_38": 830, "G_BUS_39": 1000,
}  # fmt: skip
CASE39_LOAD, CASE39_SLACK, CASE39_LOSS = 6254.23, 677.87, 43.64
CASE39_V = {
    "BUS_01": 1.0394,
    "BUS_08": 0.9979,
    "BUS_16": 1.0325,
    "BUS_20": 0.9910,
    "BUS_28": 1.0504,
}


def _at(n, load_mw, dispatch):
    """One hour of the template at the published load and dispatch."""
    n.set_snapshots(n.snapshots[:1])
    scale = load_mw / n.loads_t.p_set.iloc[0].sum()
    n.loads_t.p_set *= scale
    n.loads_t.q_set *= scale
    n.generators_t.p_set = pd.DataFrame(
        0.0, index=n.snapshots, columns=n.generators.index
    )
    for name, p in dispatch.items():
        n.generators_t.p_set[name] = float(p)
    assert n.pf().converged.all(axis=None)
    return n


def _loss(n):
    return sum(
        float((t.p0 + t.p1).sum(axis=1).iloc[0])
        for t in (n.lines_t, n.transformers_t)
        if not t.p0.empty
    )


def _solved(n):
    n.set_snapshots(n.snapshots[:24])
    n.optimize(solver_name="highs")
    return run_ac_pf_stage(n, SolverConfig(), queue.Queue())


def _losses(out):
    r = out["ac_pf_results"]
    parts = [r[f"{t}.p0"] + r[f"{t}.p1"] for t in ("lines_t", "transformers_t")]
    return sum(p.sum(axis=1) for p in parts if not p.empty)


def test_the_14_bus_template_gives_the_published_operating_point():
    n = _at(_build.build_ieee14(), CASE14_LOAD, {"Gas 2": 40.0})
    assert _loss(n) == pytest.approx(CASE14_LOSS, abs=0.05)
    assert n.generators_t.p["Coal 1"].iloc[0] == pytest.approx(232.4, abs=0.1)
    for i, (v, angle) in enumerate(CASE14, start=1):
        assert n.buses_t.v_mag_pu[f"Bus {i}"].iloc[0] == pytest.approx(v, abs=0.002)
        assert n.buses_t.v_ang[f"Bus {i}"].iloc[0] * 57.29578 == pytest.approx(
            angle, abs=0.05
        )


def test_the_39_bus_template_gives_the_published_operating_point():
    n = _at(_build.build_ieee39(), CASE39_LOAD, CASE39_DISPATCH)
    assert _loss(n) == pytest.approx(CASE39_LOSS, abs=0.05)
    assert n.generators_t.p["SLK_BUS_31"].iloc[0] == pytest.approx(
        CASE39_SLACK, abs=0.1
    )
    for bus, v in CASE39_V.items():
        assert n.buses_t.v_mag_pu[bus].iloc[0] == pytest.approx(v, abs=0.0005)


@pytest.mark.parametrize(
    "build", [_build.build_3bus, _build.build_ieee14, _build.build_ieee39]
)
def test_every_hour_of_the_shipped_day_has_a_solution(build):
    n = build()
    out = _solved(n)
    assert (out["ac_pf_converged_count"], out["ac_pf_total_snapshots"]) == (24, 24)
    volts = out["ac_pf_results"]["buses_t.v_mag_pu"]
    outside = (volts <= 0.9) | (volts >= 1.1)
    assert out["ac_pf_notes"]["reactive"]["unsettled"] == 0
    left = {
        hour.hour: set(volts.columns[row])
        for hour, row in outside.iterrows()
        if row.any()
    }
    if build is _build.build_ieee39:
        # With the published limits kept (E2-21), the lightest hour leaves the band, with machines at their minimum of
        # 140 and 150 Mvar. Two unit commitments, 2,060,069 and 2,060,146, lie within the solver's gap of 0.01 %, and
        # the number of threads decides between them (HiGHS 1.16.1: 2,060,146 with one or two). BUS_27 is at 1.1011 in
        # the first and at 1.0997 in the second; the rest holds for both.
        assert set(left) == {3} and {"BUS_02", "BUS_25", "BUS_26"} <= left[3]
        assert volts.min(axis=None) > 0.9 and volts.max(axis=None) < 1.11
    else:
        assert left == {}
    share = _losses(out).sum() / n.loads_t.p.to_numpy().sum()
    assert 0.003 < share < 0.06


@pytest.mark.parametrize("build", [_build.build_ieee14, _build.build_ieee39])
def test_without_the_limits_every_voltage_of_the_day_stays_in_the_band(build):
    n = build()
    n.generators[["q_max_mvar", "q_min_mvar"]] = float("nan")
    volts = _solved(n)["ac_pf_results"]["buses_t.v_mag_pu"]
    assert 0.9 < volts.min(axis=None) and volts.max(axis=None) < 1.1


@pytest.mark.parametrize(
    "build", [_build.build_3bus, _build.build_ieee14, _build.build_ieee39]
)
def test_every_impedance_is_plausible_for_its_voltage(build):
    """Per unit on 100 MVA. A per-unit number left in the ohm field is 0.001 or less."""
    n = build()
    x = n.lines["x"] * 100 / n.lines["bus0"].map(n.buses["v_nom"]) ** 2
    assert x.between(0.002, 1.0).all()


def test_the_templates_import_without_a_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for build in (_build.build_3bus, _build.build_ieee14):
            build().consistency_check()
