"""
Engine check E2: fault levels against an IEC 60909-0 calculation written out
here in ohm, without pandapower: the voltage factor c, the transformer
correction K_T = 0.95 c_max / (1 + 0.6 x_T), the generator correction
K_G = c_max / (1 + x''d sin phi), the peak factor by the equivalent frequency
(method c: 20 Hz at 50 Hz, 24 Hz at 60 Hz), and converters as current sources.
"""

import copy
import math

import numpy as np
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static.campus_sc import campus_fault_levels
from gridspine.static.island_sc_seq import unbalanced_fault_levels
from tests.gridspine.test_campus import campus_spec
from tests.gridspine.test_island_sc import a_genset_island, gfm_bess, t

#: The buses of ``campus_spec`` in the order the matrices use.
KV = {"PCC": 110.0, "MV1": 20.0, "MV2": 20.0}
UNITS = {"BESS1", "PV1", "GEN1"}


def _trafo(x_scale=1.0):
    """One 40 MVA 110/21 kV transformer in ohm at 21 kV, with K_T (c_max 1.1)."""
    z, r = 0.12 * 21.0**2 / 40.0, 0.004 * 21.0**2 / 40.0
    x = math.sqrt(z * z - r * r)
    k = 0.95 * 1.1 / (1.0 + 0.6 * x * 40.0 / 21.0**2)
    return k * complex(r, x * x_scale)


def _matrix(units, case, x_scale=1.0):
    """The impedance matrix (ohm) and the converters' currents (kA)."""
    y = np.zeros((3, 3), dtype=complex)
    c, sk, rx = (1.1, 3000.0, 0.1) if case == "max" else (1.0, 2000.0, 0.12)
    x = c * 110.0**2 / sk / math.sqrt(1.0 + rx * rx)
    y[0, 0] += 1.0 / complex(rx * x, x * x_scale)
    ratio = 110.0 / 21.0
    yt = 2.0 / _trafo(x_scale)
    y[:2, :2] += yt * np.array([[1.0 / ratio**2, -1.0 / ratio], [-1.0 / ratio, 1.0]])
    warm = 1.0 if case == "max" else 1.0 + 0.004 * (80.0 - 20.0)
    yc = 1.0 / complex(2.0 * 0.0754 * warm, 2.0 * 0.11 * x_scale)
    y[1:, 1:] += yc * np.array([[1.0, -1.0], [-1.0, 1.0]])
    if "GEN1" in units:
        xd = 0.15 * 20.0**2 / 12.5 * 1.1 / (1.0 + 0.15 * 0.6)
        y[2, 2] += 1.0 / complex(0.07 * xd, xd * x_scale)
    source = np.zeros(3)
    if case == "max":  # the minimum case leaves the converters out
        source[1] = sum(
            k * s / (math.sqrt(3) * 20.0)
            for uid, k, s in (("BESS1", 1.2, 22.0), ("PV1", 1.1, 16.5))
            if uid in units
        )
    return np.linalg.inv(y), source


def _by_hand(units, case, f_hz):
    z, source = _matrix(units, case)
    z_low, _ = _matrix(units, case, x_scale=0.4)  # 20/50 = 24/60
    out = {}
    for i, (bus, kv) in enumerate(KV.items()):
        rotating = (1.1 if case == "max" else 1.0) * kv / math.sqrt(3) / abs(z[i, i])
        converters = abs(z[i] @ source) / abs(z[i, i])
        kappa = 1.02 + 0.98 * math.exp(-3.0 * z_low[i, i].real / z_low[i, i].imag * 0.4)
        out[bus] = (
            rotating + converters,
            math.sqrt(2) * (kappa * rotating + converters),
        )
    return out


@pytest.mark.parametrize("f_hz", [50, 60])
@pytest.mark.parametrize("units", [set(), {"GEN1"}, UNITS], ids=len)
def test_campus_three_phase_levels(units, f_hz):
    spec = campus_spec()
    spec["campus"]["f_hz"] = f_hz
    got = campus_fault_levels(build_campus(spec), units).set_index("bus")
    high, low = _by_hand(units, "max", f_hz), _by_hand(units, "min", f_hz)
    for bus in KV:
        assert got.at[bus, "ikss_max_ka"] == pytest.approx(high[bus][0], rel=1e-5)
        assert got.at[bus, "ip_max_ka"] == pytest.approx(high[bus][1], rel=1e-5)
        assert got.at[bus, "ikss_min_ka"] == pytest.approx(low[bus][0], rel=1e-5)


def test_campus_earth_and_two_phase_faults():
    """
    Grid alone, Dyn transformers with the 20 kV star solidly earthed: the
    grid's Z0 equals its Z1, a transformer's Z0 its Zk, the cable's R0 is
    R + 3 x 0.727 ohm/km and its X0 is X (the module's drafted values).
    """
    got = unbalanced_fault_levels(
        build_campus(campus_spec()), online={}, island=False
    ).set_index("bus")
    z = np.diag(_matrix(set(), "max")[0])
    star = _trafo() / 2.0
    cable = 2.0 * complex(0.0754 + 3 * 0.727, 0.11)
    for (bus, kv), z1, z0 in zip(KV.items(), z, (z[0], star, star + cable)):
        one = math.sqrt(3) * 1.1 * kv / abs(2 * z1 + z0)
        assert got.at[bus, "ik1_max_ka"] == pytest.approx(one, rel=1e-5)
        two = 1.1 * kv / abs(2 * z1)
        assert got.at[bus, "ik2_max_ka"] == pytest.approx(two, rel=1e-5)


def _island(gensets, battery_mva, length_km):
    """Gensets and a grid-forming battery on one 20 kV bus, and a cable to F."""
    spec = a_genset_island()["campus"]
    spec["pcc"]["vn_kv"] = 20.0
    spec["buses"] = {"F": {"vn_kv": 20.0}}
    cable = {"length_km": length_km, "r_ohm_per_km": 0.2, "x_ohm_per_km": 0.12}
    cable |= {"c_nf_per_km": 0.0, "max_i_ka": 0.4}
    spec["cables"] = {
        "FEED": {
            "from_bus": "PCC",
            "to_bus": "F",
            **{k: t(v) for k, v in cable.items()},
        }
    }
    genset = spec["units"].pop("G")
    for k in range(gensets):
        spec["units"][f"G{k}"] = copy.deepcopy(genset)
    if battery_mva:
        control = gfm_bess()
        control["i_max_pu"], control["k_gfm_min"] = t(1.2), t(1.1)
        ratings = {"p_mw": 20.0, "e_mwh": 20.0, "s_mva": battery_mva, "k_sc": 1.1}
        spec["units"]["B"] = {
            "kind": "bess",
            "bus": "PCC",
            "rx_sc": t(0.1),
            **{k: t(v) for k, v in ratings.items()},
            "island": control,
        }
    return build_campus({"campus": spec})


@pytest.mark.parametrize(
    "gensets, battery_mva, length_km",
    [(1, 0.0, 5.0), (4, 0.0, 5.0), (2, 40.0, 5.0), (2, 40.0, 10.0)],
)
def test_the_islands_sources_share_the_cable_to_the_fault(
    gensets, battery_mva, length_km
):
    x = 0.15 * 20.0**2 / 12.5 * 1.1 / (1.0 + 0.15 * 0.6)
    machines = complex(0.07 * x, x) / gensets
    cable = length_km * complex(0.2 * (1.0 + 0.004 * 60.0), 0.12)
    battery = 1.1 * battery_mva / math.sqrt(3) / 20.0
    # the battery's current divides between the cable and the gensets
    expected = 20.0 / math.sqrt(3) / abs(machines + cable)
    expected += battery * abs(machines / (machines + cable))
    row = unbalanced_fault_levels(_island(gensets, battery_mva, length_km)).set_index(
        "bus"
    )
    assert row.at["F", "ik3_min_ka"] == pytest.approx(expected, rel=1e-6)
