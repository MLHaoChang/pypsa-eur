"""Verification of the IAPWS R7-97(2012) equations and plant-unit API."""

from math import isclose

import pytest

from services import steam_levels as steam


def test_region_1_gibbs_constant_matches_the_release():
    # Table 2's constant changes entropy below Table 5's printed precision.
    assert (0, 0, -3.7563603672040) in steam._LIQUID_COEFFICIENTS


# Tables 5 and 15: v, h, u, s, cp, w, in the units shown in the release.
@pytest.mark.parametrize(
    "equation,temperature,pressure,expected",
    [
        (
            "_liquid",
            300.0,
            3.0,
            (
                0.00100215168,
                115.331273,
                112.324818,
                0.392294792,
                4.17301218,
                1507.73921,
            ),
        ),
        (
            "_liquid",
            300.0,
            80.0,
            (
                0.000971180894,
                184.142828,
                106.448356,
                0.368563852,
                4.01008987,
                1634.69054,
            ),
        ),
        (
            "_liquid",
            500.0,
            3.0,
            (0.00120241800, 975.542239, 971.934985, 2.58041912, 4.65580682, 1240.71337),
        ),
        (
            "_vapor",
            300.0,
            0.0035,
            (39.4913866, 2549.91145, 2411.69160, 8.52238967, 1.91300162, 427.920172),
        ),
        (
            "_vapor",
            700.0,
            0.0035,
            (92.3015898, 3335.68375, 3012.62819, 10.1749996, 2.08141274, 644.289068),
        ),
        (
            "_vapor",
            700.0,
            30.0,
            (0.00542946619, 2631.49474, 2468.61076, 5.17540298, 10.3505092, 480.386523),
        ),
    ],
)
def test_release_basic_equations(equation, temperature, pressure, expected):
    assert getattr(steam, equation)(temperature, pressure) == pytest.approx(
        expected, rel=5e-9, abs=0
    )


@pytest.mark.parametrize(
    ("t_k", "p_mpa"), [(300, 0.00353658941), (500, 2.63889776), (600, 12.3443146)]
)
def test_release_saturation_pressure(t_k, p_mpa):
    assert steam._saturation_pressure(t_k) == pytest.approx(p_mpa, rel=5e-9, abs=0)


@pytest.mark.parametrize(
    ("p_mpa", "t_k"), [(0.1, 372.755919), (1, 453.035632), (10, 584.149488)]
)
def test_release_saturation_temperature(p_mpa, t_k):
    assert steam._saturation_temperature(p_mpa) == pytest.approx(t_k, rel=5e-9, abs=0)


def test_release_boundary_and_saturation_round_trip():
    assert steam._boundary_pressure(623.15) == pytest.approx(
        16.5291643, rel=5e-9, abs=0
    )
    for index in range(100):
        kelvin = 273.15 + (647.096 - 273.15) * index / 99
        assert steam._saturation_temperature(
            steam._saturation_pressure(kelvin)
        ) == pytest.approx(kelvin, rel=0, abs=1e-6)


def absolute(pressure, **state):
    return steam.State(pressure, pressure_kind="bar_abs", **state)


def test_plant_pressure_and_quality():
    gauge = steam.State(0, pressure_kind="bar_gauge", phase="saturated_steam")
    assert gauge.pressure_bar_abs == 1.01325
    assert gauge.temperature_c == pytest.approx(99.97, abs=0.01)
    assert gauge == absolute(1.01325, phase="saturated_steam")
    custom = steam.State(4, pressure_kind="bar_gauge", atmospheric_bar=0.8, dryness=0.5)
    assert custom == absolute(4.8, dryness=0.5)
    liquid = absolute(4.8, phase="saturated_water")
    vapor = absolute(4.8, phase="saturated_steam")
    assert custom.region == liquid.region == vapor.region == 4
    assert custom.enthalpy_kj_per_kg == pytest.approx(
        (liquid.enthalpy_kj_per_kg + vapor.enthalpy_kj_per_kg) / 2
    )
    assert absolute(4.8, dryness=0) == liquid
    assert absolute(4.8, dryness=1) == vapor
    assert absolute(4.8, temperature_c=liquid.temperature_c - 1).region == 1
    assert absolute(4.8, temperature_c=vapor.temperature_c + 1).region == 2
    assert absolute(0.003, temperature_c=1).region == 2
    assert absolute(5, temperature_c=800).region == 2


@pytest.mark.parametrize(
    ("properties", "error"),
    [
        ({"pressure": 1, "pressure_kind": "bar"}, "pressure kind"),
        ({"pressure": 0, "pressure_kind": "bar_abs"}, "pressure"),
        ({"pressure": 1001, "pressure_kind": "bar_abs"}, "pressure"),
        ({"pressure": float("nan"), "pressure_kind": "bar_abs"}, "pressure"),
        ({"pressure": 10**400, "pressure_kind": "bar_abs"}, "pressure"),
        ({"pressure": -2, "pressure_kind": "bar_gauge"}, "pressure"),
        (
            {"pressure": 1, "pressure_kind": "bar_gauge", "atmospheric_bar": 0},
            "atmospheric",
        ),
        ({"temperature_c": -1}, "temperature"),
        ({"temperature_c": float("inf")}, "temperature"),
        ({"temperature_c": 801}, "region 5"),
        ({"pressure": 510, "temperature_c": 1000}, "range"),
        ({"pressure": 200, "temperature_c": 370}, "region 3"),
        ({"pressure": 200, "temperature_c": None, "dryness": 1}, "region 3"),
        ({"pressure": 230, "temperature_c": None, "dryness": 1}, "saturation"),
        ({"pressure": 0.002, "temperature_c": None, "dryness": 1}, "saturation"),
        ({"temperature_c": None}, "exactly one"),
        ({"temperature_c": None, "phase": "water"}, "phase"),
        ({"temperature_c": None, "dryness": 1.1}, "dryness"),
        ({"dryness": 0.5}, "exactly one"),
    ],
)
def test_invalid_state(properties, error):
    kwargs = {
        "pressure": 5,
        "pressure_kind": "bar_abs",
        "temperature_c": 180,
    } | properties
    with pytest.raises(steam.SteamLevelError, match=error):
        steam.State(**kwargs)


def test_region_boundaries_select_only_supported_equations():
    kelvin = 700.0
    boundary_bar = 10 * steam._boundary_pressure(kelvin)
    assert absolute(boundary_bar - 0.001, temperature_c=kelvin - 273.15).region == 2
    with pytest.raises(steam.SteamLevelError, match="region 3"):
        absolute(boundary_bar + 0.001, temperature_c=kelvin - 273.15)
    assert absolute(1000, temperature_c=800).region == 2
    with pytest.raises(steam.SteamLevelError, match="region 5"):
        absolute(500, temperature_c=800.01)
    with pytest.raises(steam.SteamLevelError, match="saturation"):
        absolute(230, dryness=1)


def test_ambiguous_saturation_temperature_requires_quality():
    temperature_c = absolute(5, dryness=0).temperature_c
    with pytest.raises(steam.SteamLevelError, match="dryness"):
        absolute(5, temperature_c=temperature_c)


def test_explicit_water_reference_and_inverse():
    vapor = absolute(3, dryness=1)
    hot_return = absolute(3, temperature_c=100)
    cool_return = absolute(3, temperature_c=15)
    mw = steam.steam_mw(10, vapor, hot_return)
    assert mw == pytest.approx(
        10 * (vapor.enthalpy_kj_per_kg - hot_return.enthalpy_kj_per_kg) / 3600
    )
    assert steam.steam_t_per_h(mw, vapor, hot_return) == pytest.approx(10)
    assert steam.steam_mw(10, vapor, cool_return) > mw
    assert steam.steam_mw(0, vapor, hot_return) == 0
    for bad_water in [None, vapor, absolute(3, dryness=0.25)]:
        with pytest.raises(steam.SteamLevelError, match="water"):
            steam.steam_mw(10, vapor, bad_water)
    with pytest.raises(steam.SteamLevelError, match="steam"):
        steam.steam_mw(10, hot_return, cool_return)
    with pytest.raises(steam.SteamLevelError, match="flow"):
        steam.steam_mw(-1, vapor, hot_return)
    with pytest.raises(steam.SteamLevelError, match="power"):
        steam.steam_t_per_h(float("inf"), vapor, hot_return)


def test_let_down_release_example_in_both_directions():
    high = absolute(40, temperature_c=400)
    low = absolute(5, temperature_c=171.84)
    water = absolute(45, temperature_c=105)
    assert high.enthalpy_kj_per_kg == pytest.approx(3214.37, abs=0.03)
    assert low.enthalpy_kj_per_kg == pytest.approx(2794.31, abs=0.03)
    assert water.enthalpy_kj_per_kg == pytest.approx(443.45, abs=0.03)
    by_outlet = steam.let_down(high, low, water, out_t_per_h=10)
    assert by_outlet.in_t_per_h == pytest.approx(8.484, abs=0.001)
    assert by_outlet.spray_t_per_h == pytest.approx(1.516, abs=0.001)
    assert by_outlet.mw == pytest.approx(6.530, abs=0.001)
    by_inlet = steam.let_down(high, low, water, in_t_per_h=by_outlet.in_t_per_h)
    for result in (by_outlet, by_inlet):
        assert isclose(result.out_t_per_h, 10, rel_tol=0, abs_tol=1e-9)
        assert isclose(
            result.in_t_per_h + result.spray_t_per_h,
            result.out_t_per_h,
            rel_tol=0,
            abs_tol=1e-9,
        )
        assert isclose(
            result.in_t_per_h * high.enthalpy_kj_per_kg
            + result.spray_t_per_h * water.enthalpy_kj_per_kg,
            result.out_t_per_h * low.enthalpy_kj_per_kg,
            rel_tol=0,
            abs_tol=1e-9,
        )
        assert result.mw == pytest.approx(
            steam.steam_mw(result.in_t_per_h, high, water), rel=0, abs=1e-9
        )
        assert result.mw == pytest.approx(
            steam.steam_mw(result.out_t_per_h, low, water), rel=0, abs=1e-9
        )


def test_let_down_refusals_and_zero_flow():
    high = absolute(40, temperature_c=400)
    low = absolute(5, temperature_c=171.84)
    water = absolute(45, temperature_c=105)
    assert steam.let_down(high, low, water, in_t_per_h=0) == steam.LetDown(0, 0, 0, 0)
    with pytest.raises(steam.SteamLevelError, match="lower pressure"):
        steam.let_down(high, high, water, in_t_per_h=1)
    for target in [absolute(5, temperature_c=105), absolute(5, dryness=0.99)]:
        with pytest.raises(steam.SteamLevelError, match="saturated steam"):
            steam.let_down(high, target, water, in_t_per_h=1)
    with pytest.raises(steam.SteamLevelError, match="hotter"):
        steam.let_down(high, absolute(5, temperature_c=600), water, in_t_per_h=1)
    with pytest.raises(steam.SteamLevelError, match="water"):
        steam.let_down(high, low, absolute(45, dryness=1), in_t_per_h=1)
    for flows in [{}, {"in_t_per_h": 0, "out_t_per_h": 0}]:
        with pytest.raises(steam.SteamLevelError, match="exactly one"):
            steam.let_down(high, low, water, **flows)
