# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The minimum fault current with the cables as hot as the fault leaves them (E2-07), and the one voltage factor
(E2-08). Numbers by hand, copper after IEC 60949:

    θ = (90 + 234.5) exp((I / (226 S))² t) − 234.5,   S = 17.241 / R20
"""

import copy
import dataclasses
import math

import pandapower as pp
import pandas as pd
import pytest

from gridspine.static import fault_heat as FH
from gridspine.static import island_sc as ISC
from gridspine.static import island_sc_seq as SEQ
from gridspine.static import voltage_factor as VF
from gridspine.static.campus_ratings import CableAssumptions
from gridspine.static.campus_sc import campus_fault_levels
from tests.gridspine.test_island_one_solve import cable, diesel, one_bus

SQ3 = math.sqrt(3.0)


# ── the temperature ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "i_ka, t_s, r20, theta",
    [
        (0.0, 1.0, 0.32, 90.0),
        (3.35, 1.0, 0.32, 115.45),  # S 53.88 mm2: (3350 / 12176)² = 0.0757
        (3.35, 0.1, 0.32, 92.47),
        (10.0, 1.0, 0.32, 250.0),  # 0.6745, above ln(484.5 / 324.5) = 0.4008
        (7.6, 1.0, 0.32, 244.6),  # 0.3896, just below it
        (0.01, math.inf, 0.32, 250.0),
        (0.0, math.inf, 0.32, 90.0),
    ],
)
def test_the_temperature_a_fault_leaves_a_cable_at(i_ka, t_s, r20, theta):
    assert FH.end_temperature(i_ka, t_s, r20) == pytest.approx(theta, abs=0.1)


def test_copper_is_the_hotter_metal_at_a_given_resistance():
    """Aluminium: K 148, β 228, 28.264 ohm mm2 / km: 88.3 mm2 at 0.32 ohm/km."""
    al = (90.0 + 228.0) * math.exp((3350.0 / (148.0 * 28.264 / 0.32)) ** 2) - 228.0
    assert (
        al == pytest.approx(111.6, abs=0.1) and FH.end_temperature(3.35, 1.0, 0.32) > al
    )


def test_the_clearing_time_is_the_cable_checks():
    assert FH.CLEARING_S == CableAssumptions().t_clear_s


def test_the_temperatures_settle_on_the_current_they_give():
    """20 kV behind 5 km of 0.32 + j0.1 ohm/km: the hotter cable carries less."""

    def currents(theta):
        r = 0.32 * 5 * (1 + 0.004 * (theta["A"] - 20.0))
        return {"A": 20.0 / SQ3 / math.hypot(r, 0.5), "B": 0.0}

    theta, settled = FH.settle(currents, {"A": 0.32, "B": 0.32}, 1.0)
    assert settled and theta["B"] == 90.0
    assert theta["A"] == pytest.approx(
        FH.end_temperature(currents(theta)["A"], 1.0, 0.32), abs=0.2
    )


def test_temperatures_that_do_not_settle_are_the_limit_and_say_so():
    flip = iter(range(10**6))
    theta, settled = FH.settle(
        lambda th: {"A": 8.0 if next(flip) % 2 else 1.0, "B": 0.0},
        {"A": 0.32, "B": 0.32},
        1.0,
    )
    assert (theta, settled) == ({"A": 250.0, "B": 90.0}, False)


# ── the finding's table: a 20 kV bus behind one cable, grid 2,000 MVA minimum ─


def _radial(km, r):
    from gridspine.ingest.campus import build_campus
    from tests.gridspine.test_campus import t

    c = {**cable("A", "C", km), "r_ohm_per_km": t(r), "x_ohm_per_km": t(0.1)}
    return build_campus(
        {
            "campus": {
                "name": "RADIAL",
                "f_hz": 50,
                "pcc": {
                    "bus": "A",
                    "vn_kv": 20.0,
                    "vm_pu": t(1.0),
                    "sk_max_mva": t(2500.0),
                    "sk_min_mva": t(2000.0),
                    "rx_max": t(0.1),
                    "rx_min": t(0.1),
                },
                "buses": {"C": {"vn_kv": 20.0}},
                "cables": {"F": c},
                "units": {"G": {**diesel(), "bus": "A"}},
            }
        }
    )  # not installed: the grid feeds the fault alone


def _hand(km, r, theta):
    zg = 20.0**2 / 2000.0
    xg = zg / math.sqrt(1.01)
    return (
        20.0
        / SQ3
        / abs(complex(0.1 * xg + r * km * (1 + 0.004 * (theta - 20.0)), xg + 0.1 * km))
    )


@pytest.mark.parametrize("km, r", [(2.0, 0.0754), (5.0, 0.32), (10.0, 0.32)])
def test_the_minimum_current_behind_one_cable(km, r):
    levels = campus_fault_levels(_radial(km, r), set(), end_of_fault=True).set_index(
        "bus"
    )
    normal, end = levels.at["C", "ikss_min_ka"], levels.at["C", "ikss_min_end_ka"]
    assert normal == pytest.approx(_hand(km, r, 90.0), rel=2e-3)
    theta = FH.end_temperature(end, FH.CLEARING_S, r)
    assert 90.0 < theta < 250.0 and end == pytest.approx(_hand(km, r, theta), rel=2e-3)
    assert _hand(km, r, 250.0) < end < normal
    # a fault on the grid's own bus heats no cable
    assert levels.at["A", "ikss_min_end_ka"] == pytest.approx(
        levels.at["A", "ikss_min_ka"], rel=1e-9
    )


def test_the_table_is_without_the_column_unless_asked():
    assert (
        "ikss_min_end_ka"
        not in campus_fault_levels(_radial(2.0, 0.0754), set()).columns
    )


# ── the relays ──────────────────────────────────────────────────────────────


def _relay(pickup, timing="instantaneous", **extra):
    return ISC.relay_check(one_bus(20.0, 1, 0, pickup, timing, **extra)).iloc[0]


def _alone(theta, km=20.0):
    """One 12.5 MVA genset (K_G, x''d 0.15) behind ``km`` of 0.2 + j0.12 ohm/km."""
    kg = 1.1 / (1.0 + 0.15 * 0.6)
    zg = kg * complex(0.07 * 0.15, 0.15) * 20.0**2 / 12.5
    return 20.0 / SQ3 / abs(complex(0.2 * (1 + 0.004 * (theta - 20.0)), 0.12) * km + zg)


def test_a_relay_that_clears_its_fault_takes_the_cable_as_hot_as_its_own_time_leaves_it():
    """0.1 s and the breaker's 0.1 s."""
    r = _relay(0.1)
    assert r["verdict"] == "sees the fault"
    assert r["initial_ka"] == pytest.approx(
        _alone(FH.end_temperature(_alone(90.0), 0.2, 0.2)), rel=1e-3
    )


def test_a_relay_that_is_blind_does_not_clear_so_its_cable_reaches_the_limit():
    r = _relay(5.0)
    assert r["verdict"] == "protection blind in island"
    assert r["initial_ka"] == pytest.approx(_alone(250.0), rel=1e-6)


def test_a_relay_between_the_two_temperatures_keeps_its_verdict():
    """A pickup it reaches with the cable at its own clearing time and not at 250 °C: it clears, so it sees."""
    hot, cold = _relay(5.0)["relay_ka"], _relay(0.1)["relay_ka"]
    assert _relay((hot + cold) / 2 / 1.5)["verdict"] == "sees the fault"


def test_a_blind_relay_also_gives_its_current_at_its_own_clearing_time():
    """Blind at 1.5 and not at 1.2: the current that decides at either is the one before the cable heats up."""
    sees = _relay(0.1)["relay_ka"]
    r = _relay(sees / 1.35)
    assert r["verdict"] == "protection blind in island"
    assert r["cleared_ka"] == pytest.approx(sees, rel=1e-9)
    assert r["relay_ka"] < 0.95 * r["cleared_ka"]


@pytest.mark.parametrize(
    "timing, t_min, s",
    [
        ("instantaneous", 0.02, 0.12),
        ("instantaneous", 0.25, 0.35),
        ("time_delayed", 0.02, 1.0),
    ],
)
def test_how_long_a_relay_leaves_the_fault(timing, t_min, s):
    assert SEQ.relay_clearing_s({"timing": timing, "t_min_s": t_min}) == pytest.approx(
        s
    )


def test_the_island_table_has_both_minima():
    levels = ISC.island_fault_levels(one_bus(20.0, 1, 0, 0.1)).set_index("bus")
    assert levels.at["C", "ikss_min_ka"] == pytest.approx(_alone(90.0), rel=1e-3)
    end = levels.at["C", "ikss_min_end_ka"]
    assert end == pytest.approx(
        _alone(FH.end_temperature(end, 1.0, 0.2)), rel=1e-3
    ) and end < _alone(90.0)
    assert levels.at["A", "ikss_min_end_ka"] == pytest.approx(
        levels.at["A", "ikss_min_ka"], rel=1e-9
    )


def test_a_fault_at_the_terminals_of_a_unit_with_its_own_transformer_keeps_its_correction():
    """No cable, so nothing gets hot: both minima are the same, on the unit's own bus as well."""
    from gridspine.ingest.campus import build_campus
    from tests.gridspine.test_island_sc import a_genset_island

    spec = a_genset_island(with_unit_trafo=True)
    spec["campus"]["units"]["H"] = {
        **diesel(),
        "bus": "PCC",
    }  # its share comes through the transformer
    camp = build_campus(spec)
    levels = ISC.island_fault_levels(camp)
    assert "GLV" in SEQ._unit_buses(camp, ISC._sources(camp, None))
    assert levels["ikss_min_end_ka"].tolist() == pytest.approx(
        levels["ikss_min_ka"].tolist(), rel=1e-12
    )


def test_parallel_cables_share_the_current_that_heats_them():
    one = one_bus(20.0, 1, 0, 0.1)
    two = one_bus(20.0, 1, 0, 0.1)
    two.net.line["parallel"] = 2
    two.net.line["length_km"] = 40.0
    at = {}
    for name, c in (("one", one), ("two", two)):
        src = ISC._sources(c, None)
        at[name] = SEQ.hot_net(c, src, True, "drop", "C", "3ph", 1.0, {})[1]["F"]
    assert at["one"] - 90.0 == pytest.approx(4 * (at["two"] - 90.0), rel=0.03)


def test_the_phase_current_of_an_earth_fault_heats_the_cable():
    """In a radial feed the whole fault current, I1 + I2 + I0, is one phase's."""
    c = one_bus(5.0, 1, 0, 0.1)
    c.island["units"]["G0"]["neutral_earthing"] = "solid"
    sn = SEQ.sequence_net(c, ISC._sources(c, None), case="min")
    res = SEQ.solve_fault(sn, "C", "1ph")
    row = res.branch.set_index("branch").loc["F"]
    assert (
        res.ik_ka > 0.1
        and row["i_ka"] == pytest.approx(res.ik_ka, rel=1e-9) == row["i_e_ka"]
    )
    three = SEQ.solve_fault(sn, "C", "3ph")
    assert three.branch.set_index("branch").at["F", "i_ka"] == pytest.approx(
        three.ik_ka, rel=1e-9
    )


def _earth_relay(pickup):
    from gridspine.ingest.campus import build_campus
    from tests.gridspine.test_island_earth import e_relay, genset_feeder

    camp = build_campus(genset_feeder([e_relay("RE", "F2", "C", pickup)]))
    return SEQ.earth_fault_relay_check(camp).iloc[0]


def test_an_earth_relay_that_is_blind_leaves_its_cables_at_the_limit():
    """2 km of cable at 250 °C, 1.92 times their resistance at 20 °C; one that sees the fault clears it sooner."""
    from tests.gridspine.test_island_earth import _zg

    blind, sees = _earth_relay(50.0), _earth_relay(0.1)
    assert (blind["verdict"], sees["verdict"]) == (SEQ.BLIND_E, SEQ.SEES_E)
    f = 1.0 + 0.004 * 230.0
    z1 = complex(0.1 * f, 0.1)
    z0 = complex((0.1 + 3 * SEQ.R_SCREEN_OHM_PER_KM) * f, 0.1)
    z = 2 * _zg(0.15) + _zg(0.06) + 2 * (2 * z1 + z0)
    assert blind["relay_e_ka"] == pytest.approx(SQ3 * 20.0 / abs(z), rel=1e-9)
    assert sees["relay_e_ka"] > 1.01 * blind["relay_e_ka"]


def test_the_grid_figure_of_an_earth_relay_is_of_the_site_as_built():
    """One of two gensets is not there: the island figure falls, the grid-connected one stays."""
    from gridspine.ingest.campus import build_campus
    from tests.gridspine.test_island_earth import e_relay, genset_feeder

    spec = genset_feeder([e_relay("RE", "F2", "C", 0.1)])
    units = spec["campus"]["units"]
    units["SECOND"] = copy.deepcopy(units["G"])
    built = build_campus(spec)
    one = dataclasses.replace(built, units=built.units.drop("SECOND"))

    def row(campus, **kw):
        return SEQ.earth_fault_relay_check(campus, **kw).iloc[0]

    now, full = row(one, as_built=built), row(built)
    assert now["grid_e_ka"] == pytest.approx(full["grid_e_ka"], rel=1e-9)
    assert row(one)["grid_e_ka"] < 0.99 * full["grid_e_ka"]
    assert now["relay_e_ka"] < 0.99 * full["relay_e_ka"]


# ── the voltage factor (E2-08) ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "kv, case, c",
    [
        (0.4, "min", 0.90),
        (1.0, "min", 0.90),
        (1.001, "min", 1.0),
        (20.0, "min", 1.0),
        (0.4, "max", 1.1),
        (1.0, "max", 1.1),
        (20.0, "max", 1.1),
        (None, "max", 1.1),
    ],
)
def test_the_factor(kv, case, c):
    assert VF.c_factor(kv, case) == c


@pytest.mark.parametrize("kv", [0.4, 1.0, 20.0])
def test_pandapower_takes_the_same_factor(kv):
    """A bus fed by the grid alone: Ik = c Un / (sqrt 3 Z), and Z holds the grid's own c."""
    net = pp.create_empty_network(f_hz=50.0)
    bus = pp.create_bus(net, vn_kv=20.0)
    low = pp.create_bus(net, vn_kv=kv)
    pp.create_ext_grid(
        net, bus, s_sc_max_mva=1e6, s_sc_min_mva=1e6, rx_max=0.1, rx_min=0.1
    )
    pp.create_transformer_from_parameters(
        net,
        bus,
        low,
        sn_mva=1.0,
        vn_hv_kv=20.0,
        vn_lv_kv=kv,
        vkr_percent=0.0,
        vk_percent=5.0,
        pfe_kw=0.0,
        i0_percent=0.0,
    )
    VF.calc_sc(net, case="min")
    ik = net.res_bus_sc.at[low, "ikss_ka"]
    k_t = 0.95 * 1.1 / (1.0 + 0.6 * 0.05)  # the transformer's own correction
    assert net.bus["vn_kv"].tolist() == [20.0, kv]
    assert ik == pytest.approx(
        VF.c_factor(kv, "min") * kv / (SQ3 * k_t * 0.05 * kv**2), rel=2e-3
    )


def _low_voltage_feeder():
    """A 0.4 kV grid of 10 MVA (all reactance) and 10 m of cable to a second bus."""
    net = pp.create_empty_network(f_hz=50.0)
    a, b = (pp.create_bus(net, vn_kv=0.4) for _ in range(2))
    pp.create_ext_grid(
        net, a, s_sc_max_mva=20.0, s_sc_min_mva=10.0, rx_max=0.0, rx_min=0.0,
        x0x_min=1.0, r0x0_min=0.0, x0x_max=1.0, r0x0_max=0.0,
    )  # fmt: skip
    pp.create_line_from_parameters(
        net, a, b, 0.01, 0.0, 0.8, 0.0, 1.0,
        r0_ohm_per_km=0.0, x0_ohm_per_km=2.4, c0_nf_per_km=0.0, endtemp_degree=20.0,
    )  # fmt: skip
    return net, a, b


@pytest.mark.parametrize("fault, share", [("3ph", 1.0), ("2ph", SQ3 / 2.0)])
def test_a_low_voltage_grid_and_its_faults_take_the_factor_of_the_later_editions(
    fault, share
):
    net, a, b = _low_voltage_feeder()
    VF.calc_sc(net, case="min", fault=fault)
    x_grid = 0.90 * 0.4**2 / 10.0  # Z = c Un^2 / Sk, so c cancels at the grid's own bus
    got = net.res_bus_sc["ikss_ka"]
    assert got.at[a] == pytest.approx(share * 10.0 / (SQ3 * 0.4), rel=1e-6)
    assert got.at[b] == pytest.approx(
        share * 0.90 * 0.4 / (SQ3 * (x_grid + 0.008)), rel=1e-6
    )


def test_an_earth_fault_takes_it_too():
    net, _a, b = _low_voltage_feeder()
    VF.calc_sc(net, case="min", fault="1ph")
    x_grid = 0.90 * 0.4**2 / 10.0
    x_sum = 2.0 * (x_grid + 0.008) + x_grid + 0.024
    assert net.res_bus_sc.at[b, "ikss_ka"] == pytest.approx(
        SQ3 * 0.90 * 0.4 / x_sum, rel=1e-6
    )


def test_a_calculation_outside_the_wrapper_stays_pandapowers_own():
    import pandapower.shortcircuit as sc

    net, _a, b = _low_voltage_feeder()
    x_line = 0.008
    for own, c in ((True, 0.90), (False, 0.95), (True, 0.90)):
        VF.calc_sc(net, case="min") if own else sc.calc_sc(net, case="min")
        assert net.res_bus_sc.at[b, "ikss_ka"] == pytest.approx(
            c * 0.4 / (SQ3 * (c * 0.4**2 / 10.0 + x_line)), rel=1e-6
        )
        assert "_gridspine_c_lv" not in net
    VF.calc_sc(net, case="max")
    assert net.res_bus_sc.at[b, "ikss_ka"] == pytest.approx(
        1.1 * 0.4 / (SQ3 * (1.1 * 0.4**2 / 20.0 + x_line)), rel=1e-6
    )


def test_the_voltages_come_back_when_the_calculation_fails():
    net = pp.create_empty_network(f_hz=50.0)
    pp.create_bus(net, vn_kv=1.0)
    with pytest.raises(Exception):
        VF.calc_sc(net, case="min")
    assert net.bus["vn_kv"].tolist() == [1.0] and "_gridspine_c_lv" not in net


def test_cables_that_settle_are_not_named():
    assert SEQ.NOT_SETTLED not in _earth_relay(0.1)["detail"]
    assert SEQ.NOT_SETTLED not in _relay(0.1)["detail"]


def test_the_edition_behind_the_factors_is_named():
    from gridspine.static import island_hours as IH
    from gridspine.static.shortcircuit import FAULT_LEDGER

    empty = {name: pd.DataFrame(columns=cols) for name, cols in IH.TABLES}
    ledger = IH.summary(IH.IslandStatic(**empty), [])["ledger"]
    for lines in (FAULT_LEDGER, ledger):
        (line,) = [x for x in lines if x.startswith("voltage factor c")]
        assert "IEC 60909-0:2016" in line
        assert "Voltage tolerance at low voltage: 10 % (assumed)" in line
    assert any("adiabatic rise" in line for line in ledger)


def test_cables_that_do_not_settle_are_named_in_the_tables(monkeypatch):
    monkeypatch.setattr(
        FH,
        "settle",
        lambda currents, r20, t_s: (dict.fromkeys(r20, FH.THETA_MAX_C), False),
    )
    grid = campus_fault_levels(_radial(2.0, 0.0754), set(), end_of_fault=True)
    assert grid["detail"].str.contains(SEQ.NOT_SETTLED, regex=False).all()
    assert (
        not campus_fault_levels(_radial(2.0, 0.0754), set())["detail"]
        .str.contains(SEQ.NOT_SETTLED, regex=False)
        .any()
    )
    assert SEQ.NOT_SETTLED in _earth_relay(0.1)["detail"]
    assert SEQ.NOT_SETTLED in _relay(0.1)["detail"]
    island = ISC.island_fault_levels(one_bus(20.0, 1, 0, 0.1))
    assert island["method_min"].str.contains(SEQ.NOT_SETTLED, regex=False).all()


def test_a_second_calculation_does_not_wrap_pandapower_again():
    """One more layer per calculation would end a long run at the recursion limit."""
    from pandapower import build_bus

    net = pp.create_empty_network()
    bus = pp.create_bus(net, 0.4)
    pp.create_ext_grid(
        net, bus, s_sc_max_mva=10.0, s_sc_min_mva=8.0, rx_max=0.1, rx_min=0.1
    )
    VF.calc_sc(net, case="min")
    taught, first = build_bus._add_c_to_ppc, net.res_bus_sc["ikss_ka"].at[bus]
    VF.calc_sc(net, case="min")
    assert build_bus._add_c_to_ppc is taught
    assert net.res_bus_sc["ikss_ka"].at[bus] == first
