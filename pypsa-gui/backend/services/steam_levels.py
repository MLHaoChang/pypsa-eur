"""Steam at plant header pressures, using the IAPWS-IF97 industrial formulation.

Source: IAPWS R7-97(2012), https://iapws.org/documents/release/IF97-Rev.
The private equations use K, MPa and kJ/kg. Plant flows are metric tonnes/hour
and power is MW. Steam quality is the mass fraction of vapor at saturation.
"""

from dataclasses import dataclass
from math import fsum, isclose, isfinite, log, sqrt
from numbers import Real
from typing import Literal

_R = 0.461526  # kJ/(kg K), IAPWS Eq. (1)
_KELVIN_OFFSET = 273.15
_ATMOSPHERE_BAR = 1.01325
_MAX_LIQUID_SATURATION_K = 623.15
_MAX_SATURATION_K = 647.096
_MAX_REGION_2_K = 1073.15
_MAX_REGION_5_K = 2273.15
_KJ_PER_KG_T_PER_H_PER_MW = 3600.0


# Table 2: region 1 Gibbs energy, Eq. (7); entries are (I, J, n).
_LIQUID_COEFFICIENTS = (
    (0, -2, 0.14632971213167),
    (0, -1, -0.84548187169114),
    (0, 0, -3.7563603672040),
    (0, 1, 3.3855169168385),
    (0, 2, -0.95791963387872),
    (0, 3, 0.15772038513228),
    (0, 4, -0.016616417199501),
    (0, 5, 0.00081214629983568),
    (1, -9, 0.00028319080123804),
    (1, -7, -0.00060706301565874),
    (1, -1, -0.018990068218419),
    (1, 0, -0.032529748770505),
    (1, 1, -0.021841717175414),
    (1, 3, -0.00005283835796993),
    (2, -3, -0.00047184321073267),
    (2, 0, -0.00030001780793026),
    (2, 1, 0.000047661393906987),
    (2, 3, -0.0000044141845330846),
    (2, 17, -7.2694996297594e-16),
    (3, -4, -0.000031679644845054),
    (3, 0, -0.0000028270797985312),
    (3, 6, -8.5205128120103e-10),
    (4, -5, -0.0000022425281908),
    (4, -2, -0.00000065171222895601),
    (4, 10, -1.4341729937924e-13),
    (5, -8, -0.00000040516996860117),
    (8, -11, -1.2734301741641e-9),
    (8, -6, -1.7424871230634e-10),
    (21, -29, -6.8762131295531e-19),
    (23, -31, 1.4478307828521e-20),
    (29, -38, 2.6335781662795e-23),
    (30, -39, -1.1947622640071e-23),
    (31, -40, 1.8228094581404e-24),
    (32, -41, -9.3537087292458e-26),
)

# Table 10: region 2 ideal Gibbs energy, Eq. (16); entries are (J, n).
_VAPOR_IDEAL_COEFFICIENTS = (
    (0, -9.6927686500217),
    (1, 10.086655968018),
    (-5, -0.005608791128302),
    (-4, 0.071452738081455),
    (-3, -0.40710498223928),
    (-2, 1.4240819171444),
    (-1, -4.383951131945),
    (2, -0.28408632460772),
    (3, 0.021268463753307),
)

# Table 11: region 2 residual Gibbs energy, Eq. (17); entries are (I, J, n).
_VAPOR_COEFFICIENTS = (
    (1, 0, -0.0017731742473213),
    (1, 1, -0.017834862292358),
    (1, 2, -0.045996013696365),
    (1, 3, -0.057581259083432),
    (1, 6, -0.050325278727930),
    (2, 1, -0.000033032641670203),
    (2, 2, -0.00018948987516315),
    (2, 4, -0.0039392777243355),
    (2, 7, -0.043797295650573),
    (2, 36, -0.000026674547914087),
    (3, 0, 2.0481737692309e-8),
    (3, 1, 4.3870667284435e-7),
    (3, 3, -0.000032277677238570),
    (3, 6, -0.0015033924542148),
    (3, 35, -0.040668253562649),
    (4, 1, -7.8847309559367e-10),
    (4, 2, 1.2790717852285e-8),
    (4, 3, 4.8225372718507e-7),
    (5, 7, 2.2922076337661e-6),
    (6, 3, -1.6714766451061e-11),
    (6, 16, -0.0021171472321355),
    (6, 35, -23.895741934104),
    (7, 0, -5.9059564324270e-18),
    (7, 11, -1.2621808899101e-6),
    (7, 25, -0.038946842435739),
    (8, 8, 1.1256211360459e-11),
    (8, 36, -8.2311340897998),
    (9, 13, 1.9809712802088e-8),
    (10, 4, 1.0406965210174e-19),
    (10, 10, -1.0234747095929e-13),
    (10, 14, -1.0018179379511e-9),
    (16, 29, -8.0882908646985e-11),
    (16, 50, 0.10693031879409),
    (18, 57, -0.33662250574171),
    (20, 20, 8.9185845355421e-25),
    (20, 35, 3.0629316876232e-13),
    (20, 48, -4.2002467698208e-6),
    (21, 21, -5.9056029685639e-26),
    (22, 53, 3.7826947613457e-6),
    (23, 39, -1.2768608934681e-15),
    (24, 26, 7.3087610595061e-29),
    (24, 40, 5.5414715350778e-17),
    (24, 58, -9.4369707241210e-7),
)

# Table 34: saturation line coefficient order n1 through n10, Eqs. (29)–(31).
_SATURATION_COEFFICIENTS = (
    1167.0521452767,
    -724213.16703206,
    -17.073846940092,
    12020.82470247,
    -3232555.0322333,
    14.91510861353,
    -4823.2657361591,
    405113.40542057,
    -0.23855557567849,
    650.17534844798,
)


def _boundary_pressure(kelvin: float) -> float:
    # Table 1, Eq. (5): the B23 pressure in MPa.
    return 348.05185628969 - 1.1671859879975 * kelvin + 0.0010192970039326 * kelvin**2


def _saturation_pressure(kelvin: float) -> float:
    n1, n2, n3, n4, n5, n6, n7, n8, n9, n10 = _SATURATION_COEFFICIENTS
    theta = kelvin + n9 / (kelvin - n10)
    a = theta**2 + n1 * theta + n2
    b = n3 * theta**2 + n4 * theta + n5
    c = n6 * theta**2 + n7 * theta + n8
    return (2 * c / (-b + sqrt(b**2 - 4 * a * c))) ** 4


def _saturation_temperature(mpa: float) -> float:
    n1, n2, n3, n4, n5, n6, n7, n8, n9, n10 = _SATURATION_COEFFICIENTS
    beta = mpa**0.25
    e = beta**2 + n3 * beta + n6
    f = n1 * beta**2 + n4 * beta + n7
    g = n2 * beta**2 + n5 * beta + n8
    d = 2 * g / (-f - sqrt(f**2 - 4 * e * g))
    return (n10 + d - sqrt((n10 + d) ** 2 - 4 * (n9 + n10 * d))) / 2


_MIN_SATURATION_MPA = _saturation_pressure(_KELVIN_OFFSET)
_MAX_SATURATION_MPA = _saturation_pressure(_MAX_SATURATION_K)
_MAX_LIQUID_SATURATION_MPA = _saturation_pressure(_MAX_LIQUID_SATURATION_K)


def _polynomial(terms, x: float, y: float) -> tuple[float, ...]:
    """Return Gibbs polynomial and its x, y, xx, xy, yy partial derivatives."""
    return (
        fsum(n * x**i * y**j for i, j, n in terms),
        fsum(n * i * x ** (i - 1) * y**j for i, j, n in terms if i),
        fsum(n * j * x**i * y ** (j - 1) for i, j, n in terms if j),
        fsum(n * i * (i - 1) * x ** (i - 2) * y**j for i, j, n in terms if i >= 2),
        fsum(n * i * j * x ** (i - 1) * y ** (j - 1) for i, j, n in terms if i and j),
        fsum(
            n * j * (j - 1) * x**i * y ** (j - 2)
            for i, j, n in terms
            if j not in (0, 1)
        ),
    )


def _properties(
    kelvin: float,
    mpa: float,
    tau: float,
    gamma: float,
    gamma_t: float,
    gamma_tt: float,
    p_gamma_p: float,
    p2_gamma_pp: float,
    p_gamma_pt: float,
) -> tuple[float, ...]:
    """Tables 3 and 12 in terms of the full Gibbs function and scaled derivatives."""
    rt = _R * kelvin
    enthalpy = rt * tau * gamma_t
    heat_capacity = -_R * tau**2 * gamma_tt
    sound_denominator = (p_gamma_p - tau * p_gamma_pt) ** 2 / (
        tau**2 * gamma_tt
    ) - p2_gamma_pp
    return (
        rt * p_gamma_p / (1000 * mpa),
        enthalpy,
        enthalpy - rt * p_gamma_p,
        _R * (tau * gamma_t - gamma),
        heat_capacity,
        sqrt(1000 * rt * p_gamma_p**2 / sound_denominator),
    )


def _liquid(kelvin: float, mpa: float) -> tuple[float, ...]:
    pi, tau = mpa / 16.53, 1386 / kelvin
    gamma, gx, gt, gxx, gxt, gtt = _polynomial(
        _LIQUID_COEFFICIENTS, 7.1 - pi, tau - 1.222
    )
    return _properties(
        kelvin, mpa, tau, gamma, gt, gtt, -pi * gx, pi**2 * gxx, -pi * gxt
    )


def _vapor(kelvin: float, mpa: float) -> tuple[float, ...]:
    pi, tau = mpa, 540 / kelvin
    gr, gp, gt, gpp, gpt, gtt = _polynomial(_VAPOR_COEFFICIENTS, pi, tau - 0.5)
    ideal = log(pi) + fsum(n * tau**j for j, n in _VAPOR_IDEAL_COEFFICIENTS)
    ideal_t = fsum(n * j * tau ** (j - 1) for j, n in _VAPOR_IDEAL_COEFFICIENTS if j)
    ideal_tt = fsum(
        n * j * (j - 1) * tau ** (j - 2)
        for j, n in _VAPOR_IDEAL_COEFFICIENTS
        if j not in (0, 1)
    )
    return _properties(
        kelvin,
        mpa,
        tau,
        ideal + gr,
        ideal_t + gt,
        ideal_tt + gtt,
        1 + pi * gp,
        -1 + pi**2 * gpp,
        pi * gpt,
    )


class SteamLevelError(ValueError):
    """Inputs or thermodynamic states outside the supported plant model."""


def _finite(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise SteamLevelError(f"{name} must be a finite number.")
    try:
        number = float(value)
    except OverflowError as exc:
        raise SteamLevelError(f"{name} must be a finite number.") from exc
    if not isfinite(number):
        raise SteamLevelError(f"{name} must be a finite number.")
    return number


def _absolute_pressure(pressure: float, kind: str, atmospheric_bar: float) -> float:
    pressure = _finite(pressure, "pressure")
    if kind not in ("bar_abs", "bar_gauge"):
        raise SteamLevelError("pressure kind must be bar_abs or bar_gauge.")
    atmospheric_bar = _finite(atmospheric_bar, "atmospheric pressure")
    if atmospheric_bar <= 0:
        raise SteamLevelError("atmospheric pressure must be positive.")
    absolute = pressure + atmospheric_bar if kind == "bar_gauge" else pressure
    if not 0 < absolute / 10 <= 100:
        raise SteamLevelError("absolute pressure must be above 0 and at most 1000 bar.")
    return absolute


def _single_phase(kelvin: float, mpa: float) -> int:
    if not _KELVIN_OFFSET <= kelvin <= _MAX_REGION_5_K:
        raise SteamLevelError("temperature is outside the IAPWS-IF97 range.")
    if kelvin > _MAX_REGION_2_K:
        if mpa <= 50:
            raise SteamLevelError("IAPWS-IF97 region 5 is not supported.")
        raise SteamLevelError(
            "pressure and temperature are outside the IAPWS-IF97 range."
        )
    if kelvin <= _MAX_LIQUID_SATURATION_K:
        saturation_mpa = _saturation_pressure(kelvin)
        if isclose(mpa, saturation_mpa, rel_tol=1e-10, abs_tol=0):
            raise SteamLevelError(
                "Specify a saturated phase or dryness at the saturation temperature."
            )
        return 1 if mpa > saturation_mpa else 2
    if kelvin < 863.15 and mpa > _boundary_pressure(kelvin):
        raise SteamLevelError("IAPWS-IF97 region 3 is not supported.")
    return 2


@dataclass(frozen=True, init=False)
class State:
    """Water or steam at explicit plant pressure and temperature or saturation quality.

    At a saturated state, dryness 0 and 1 are saturated water and saturated
    steam respectively. Their phase enthalpies come from regions 1 and 2.
    """

    pressure_bar_abs: float
    temperature_c: float
    enthalpy_kj_per_kg: float
    region: int
    dryness: float | None

    def __init__(
        self,
        pressure: float,
        *,
        pressure_kind: Literal["bar_gauge", "bar_abs"],
        temperature_c: float | None = None,
        phase: Literal["saturated_steam", "saturated_water"] | None = None,
        dryness: float | None = None,
        atmospheric_bar: float = _ATMOSPHERE_BAR,
    ):
        absolute = _absolute_pressure(pressure, pressure_kind, atmospheric_bar)
        mpa = absolute / 10
        if sum(value is not None for value in (temperature_c, phase, dryness)) != 1:
            raise SteamLevelError(
                "Specify exactly one of temperature, saturated phase or dryness."
            )
        if temperature_c is not None:
            kelvin = _finite(temperature_c, "temperature") + _KELVIN_OFFSET
            region = _single_phase(kelvin, mpa)
            enthalpy = (_liquid if region == 1 else _vapor)(kelvin, mpa)[1]
        else:
            if phase is not None:
                if phase not in ("saturated_water", "saturated_steam"):
                    raise SteamLevelError(
                        "phase must be saturated_water or saturated_steam."
                    )
                dryness = float(phase == "saturated_steam")
            dryness = _finite(dryness, "dryness")
            if not 0 <= dryness <= 1:
                raise SteamLevelError("dryness must be between 0 and 1.")
            if not _MIN_SATURATION_MPA <= mpa <= _MAX_SATURATION_MPA:
                raise SteamLevelError(
                    "pressure is outside the IAPWS-IF97 saturation range."
                )
            if mpa > _MAX_LIQUID_SATURATION_MPA:
                raise SteamLevelError(
                    "saturated enthalpy in IAPWS-IF97 region 3 is not supported."
                )
            kelvin = _saturation_temperature(mpa)
            water_h = _liquid(kelvin, mpa)[1]
            steam_h = _vapor(kelvin, mpa)[1]
            enthalpy = (1 - dryness) * water_h + dryness * steam_h
            region = 4
        object.__setattr__(self, "pressure_bar_abs", absolute)
        object.__setattr__(self, "temperature_c", kelvin - _KELVIN_OFFSET)
        object.__setattr__(self, "enthalpy_kj_per_kg", enthalpy)
        object.__setattr__(self, "region", region)
        object.__setattr__(self, "dryness", dryness)


def _nonnegative(value: float, name: str) -> float:
    value = _finite(value, name)
    if value < 0:
        raise SteamLevelError(f"{name} must be nonnegative.")
    return value


def _steam_heat(steam: State, water: State) -> float:
    if not isinstance(water, State) or not (water.region == 1 or water.dryness == 0):
        raise SteamLevelError("An explicit liquid water state is required.")
    if not isinstance(steam, State) or steam.region == 1 or steam.dryness == 0:
        raise SteamLevelError("The steam state must contain vapor.")
    difference = steam.enthalpy_kj_per_kg - water.enthalpy_kj_per_kg
    if difference <= 0:
        raise SteamLevelError(
            "Steam must have higher enthalpy than the reference water."
        )
    return difference


def steam_mw(tonnes_per_h: float, steam: State, water_back: State) -> float:
    """Heat in MW above the enthalpy of the specified liquid return or feed."""
    flow = _nonnegative(tonnes_per_h, "mass flow")
    return _finite(
        (flow / _KJ_PER_KG_T_PER_H_PER_MW) * _steam_heat(steam, water_back),
        "steam power",
    )


def steam_t_per_h(mw: float, steam: State, water_back: State) -> float:
    """Metric tonnes/hour needed to deliver heat above the liquid water reference."""
    power = _nonnegative(mw, "steam power")
    return _finite(
        power * (_KJ_PER_KG_T_PER_H_PER_MW / _steam_heat(steam, water_back)),
        "mass flow",
    )


@dataclass(frozen=True)
class LetDown:
    """Steady flows in t/h and power in MW against the spray-water reference."""

    in_t_per_h: float
    out_t_per_h: float
    spray_t_per_h: float
    mw: float


def let_down(
    high: State,
    low: State,
    spray_water: State,
    *,
    out_t_per_h: float | None = None,
    in_t_per_h: float | None = None,
) -> LetDown:
    """Mix steam and liquid water across a let-down with no external heat input."""
    if not isinstance(high, State) or not isinstance(low, State):
        raise SteamLevelError("Both pressure levels require a steam state.")
    if low.pressure_bar_abs >= high.pressure_bar_abs:
        raise SteamLevelError("The outlet needs a lower pressure than the inlet.")
    if low.region != 2 and low.dryness != 1:
        raise SteamLevelError(
            "The outlet must be saturated steam or superheated steam."
        )
    if (out_t_per_h is None) == (in_t_per_h is None):
        raise SteamLevelError("Specify exactly one of outlet or inlet mass flow.")
    high_heat = _steam_heat(high, spray_water)
    low_heat = _steam_heat(low, spray_water)
    if high_heat < low_heat:
        raise SteamLevelError(
            "The outlet needs hotter steam than the inlet can supply without spray."
        )
    if out_t_per_h is not None:
        outlet = _nonnegative(out_t_per_h, "outlet mass flow")
        spray = outlet * ((high_heat - low_heat) / high_heat)
        inlet = outlet * (low_heat / high_heat)
    else:
        inlet = _nonnegative(in_t_per_h, "inlet mass flow")
        spray = _finite(inlet * ((high_heat - low_heat) / low_heat), "spray mass flow")
        outlet = _finite(inlet + spray, "outlet mass flow")
    return LetDown(inlet, outlet, spray, steam_mw(inlet, high, spray_water))
