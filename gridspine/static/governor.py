# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Is a drafted DEGOV1 governor stable on its genset, alone on an island?

The model is the record's own: the electric box ``(1 + T3 s) / (1 + T1 s +
T1 T2 s²)``, the actuator ``K (1 + T4 s) / (s (1 + T5 s) (1 + T6 s))``, the
engine's delay ``TD`` and the speed that multiplies the fuel, on a rotor of
``2 H`` s that carries a constant power at rated output with no load damping.
Constant power and full load are the hardest case for the loop. The droop
(M = 1) reads the electrical power, which the speed does not change here, so
it is outside the loop: a droop and an isochronous governor give one answer.

``check`` looks at small changes only (eigenvalues and phase margin, the delay
as a Padé approximation); ``load_step`` runs one step in time with the
governor's limits. Neither is a PSS/E run.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np

from gridspine.schema.switches import refuse_built

#: DEGOV1 values fitted to measurements on one set: a CAT C15 of 320 kW / 400 kVA, inertia 0.7359 s
#: (C. Shah et al., arXiv 2204.13894, Table I on page 7, "Tabulated", block DEGOV). The paper states neither the
#: base of K, so ``fits`` looks at both of the set's ratings, nor the engine's delay.
MEASURED = {
    "t1": 0.058,
    "t2": 0.021,
    "t3": 0.49,
    "t4": 0.056,
    "t5": 0.0058,
    "t6": 0.017,
    "k": 27.2,
}
MEASURED_SOURCE = "measured on a 400 kVA set (arXiv 2204.13894, Table I), for this size ask the supplier (assumed)"
#: What neither the genset nor the measurement states (assumed): M = 1, the droop on electrical power.
ASSUMED = {"m": 1, "td": 0.024, "tmin": 0.0, "te": 0.1}

#: The least phase margin a drafted governor keeps at its own delay, degrees.
#: Our choice; no standard sets it.
MIN_MARGIN_DEG = 30.0
#: The delay is assumed, so the loop is also stable at this many times it.
DELAY_FACTOR = 2.0
#: A step has settled when the frequency stays this near its last value, Hz, over the last second.
SETTLED_HZ = 0.05


@dataclasses.dataclass(frozen=True)
class Check:
    """
    ``growth`` is the largest real part of the closed loop's eigenvalues, 1/s, and ``margin_deg`` the
    smallest phase margin, both at the governor's own delay; ``growth_slow`` at ``DELAY_FACTOR`` times it.
    """

    ok: bool
    growth: float
    margin_deg: float
    growth_slow: float


def _pade(td):
    """The delay as a fourth-order Padé approximation: ``(numerator, denominator)``."""
    n = 4
    c = [
        math.factorial(2 * n - k)
        * math.factorial(n)
        / (math.factorial(2 * n) * math.factorial(k) * math.factorial(n - k))
        for k in range(n, -1, -1)
    ]
    x = [(td**k) * v for k, v in zip(range(n, -1, -1), c)]
    return [v * (-1) ** k for k, v in zip(range(n, -1, -1), x)], x


def _poly(*factors):
    out = np.array([1.0])
    for f in factors:
        out = np.polymul(out, f)
    return out


def _loop(gov, h, p0, td):
    """The opened loop, ``(growth, phase margin)`` of ``gov`` on a rotor of inertia ``h``."""
    num, den = (
        _poly([gov["t3"], 1.0], [gov["t4"], 1.0]) * gov["k"],
        _poly(
            [gov["t1"] * gov["t2"], gov["t1"], 1.0],
            [gov["t5"], 1.0],
            [gov["t6"], 1.0],
            [1.0, 0.0],
            [2.0 * h, -p0],
        ),
    )
    top, bottom = _pade(td)
    growth = float(np.roots(np.polyadd(_poly(den, bottom), _poly(num, top))).real.max())
    w = np.logspace(-2, 3, 20001)
    s = 1j * w
    gain = np.polyval(num, s) / np.polyval(den, s) * np.exp(-s * td)
    cross = np.flatnonzero((np.abs(gain[:-1]) > 1.0) != (np.abs(gain[1:]) > 1.0))
    # The distance of the loop from -1 along the unit circle, whichever side it is on.
    margins = [
        abs(
            math.degrees(
                math.remainder(float(np.angle(gain[i])) - math.pi, 2.0 * math.pi)
            )
        )
        for i in cross
    ]
    return growth, min(margins, default=180.0)


def check(gov, h, p0) -> Check:
    """Whether the DEGOV1 values ``gov`` (lower-case CON names) hold a rotor of ``h`` s at load ``p0`` pu of MBASE."""
    growth, margin = _loop(gov, h, p0, gov["td"])
    slow, _ = _loop(gov, h, p0, DELAY_FACTOR * gov["td"])
    return Check(
        growth < 0.0 and slow < 0.0 and margin >= MIN_MARGIN_DEG, growth, margin, slow
    )


def drafted(p_n, mbase, droop) -> dict:
    """
    The DEGOV1 values of a genset of ``p_n`` MW on ``mbase`` MVA with ``droop`` (a fraction of ``p_n``; 0:
    isochronous). DEGOV1 reads the droop and the limits on MBASE (NERC governor guide, June 2019, Table 1.4).
    """
    return {**ASSUMED, **MEASURED, "tmax": p_n / mbase, "droop": droop * mbase / p_n}


def fits(gov, h) -> tuple:
    """
    ``(whether the values hold the genset, the worst Check)`` at rated output, with K on MBASE and on the
    rated power.
    """
    checks = [
        check({**gov, "k": k}, h, gov["tmax"])
        for k in (gov["k"], gov["k"] * gov["tmax"])
    ]
    # an unstable loop first: its margin is only a distance, which can be wide
    worst = min(
        checks,
        key=lambda c: (c.ok, c.growth < 0.0, c.growth_slow < 0.0, c.margin_deg),
    )
    return worst.ok, worst


def refusal(c: Check) -> str:
    """Why ``c`` is not ok, in words. A margin is named only when it is the reason."""
    if not c.growth < 0.0:
        return "unstable"
    if not c.growth_slow < 0.0:
        return f"unstable at {DELAY_FACTOR:g} times the engine's delay"
    return f"not stable enough (phase margin {c.margin_deg:.0f}°, at least {MIN_MARGIN_DEG:g}° needed)"


def load_step(gov, h, p0, dp, f0, t_end=20.0, dt=1e-3) -> tuple:
    """
    ``(lowest, final)`` frequency change, Hz, the final one NaN when it does not settle, after the genset, alone at ``p0``, takes ``dp`` more
    (both pu of MBASE). ``dt`` is far below every lag; the actuator holds TMIN..TMAX.
    """
    n, lag = int(round(t_end / dt)), int(round(gov["td"] / dt))
    w, box, rate, act, a5, a6, pe = 0.0, 0.0, 0.0, p0, 0.0, 0.0, p0
    fuel = [p0] * (lag + 1)
    trace = np.empty(n)
    for i in range(n):
        load = p0 + dp
        pe += dt * (load - pe) / gov["te"] if gov["te"] else load - pe
        error = -w - gov["droop"] * (pe - p0)
        # 1 / (1 + T1 s + T1 T2 s²), then (1 + T3 s)
        accel = (error - box - gov["t1"] * rate) / (gov["t1"] * gov["t2"])
        rate += dt * accel
        box += dt * rate
        signal = box + gov["t3"] * rate
        # (1 + T4 s) / (1 + T5 s) / (1 + T6 s), then the limited integrator
        d5 = (signal - a5) / gov["t5"]
        a5 += dt * d5
        lead = a5 + gov["t4"] * d5
        a6 += dt * (lead - a6) / gov["t6"]
        act = min(max(act + dt * gov["k"] * a6, gov["tmin"]), gov["tmax"])
        fuel.append(act)
        power = fuel[-1 - lag] * (1.0 + w)
        w += dt * (power - load) / (1.0 + w) / (2.0 * h)
        trace[i] = w
        if not -0.5 < w < 0.5:
            return float(w * f0), math.nan
    last = trace[-int(1.0 / dt) :]
    return float(trace.min() * f0), float(last[-1] * f0) if np.ptp(
        last
    ) * f0 <= SETTLED_HZ else math.nan


@dataclasses.dataclass(frozen=True)
class Screen:
    """
    One genset alone, its largest allowed load step from no load: the lowest frequency with the drafted
    governor and with the frequency check's one response time, Hz off nominal. ``fits``: the governor may be drafted.
    """

    unit: str
    fits: bool
    step_mw: float
    nadir_hz: float
    check_nadir_hz: float


def droop_of(block) -> float:
    """The droop of a genset's island ``block`` as a fraction of its rated power; 0 when isochronous."""
    return (
        0.0
        if block.get("governor") == "isochronous"
        else float(block["values"]["droop_pct"]) / 100.0
    )


def is_reciprocating(block) -> bool:
    return bool(block) and block.get("prime_mover", "reciprocating") == "reciprocating"


def screen(campus) -> list:
    """A ``Screen`` for every reciprocating genset of ``campus`` with island data."""
    refuse_built(campus, all_periods=True)  # reads the gensets only
    from gridspine.static import frequency as F

    f0, out = float(campus.net.f_hz), []
    for uid, u in campus.units[campus.units["kind"] == "genset"].iterrows():
        block = campus.island["units"].get(uid)
        if not is_reciprocating(block):
            continue
        v, p_n, s_n = block["values"], float(u["p_mw"]), float(u["s_mva"])
        droop, h = droop_of(block), float(v["H_s"])
        gov, step = drafted(p_n, s_n, droop), v["load_step_max_pct"] / 100.0 * p_n
        unit = F.Unit(
            str(uid),
            "genset",
            0.0,
            p_n,
            s_n,
            0.0,
            p_n,
            r=droop or math.nan,
            h=h,
            t_g=v["T_g_s"],
            isochronous=not droop,
            step_mw=step,
            ramp_mw_per_s=v["ramp_pu_per_s"] * p_n,
        )
        trace = F.simulate([unit], F.step(step), f0=f0)
        out.append(
            Screen(
                str(uid),
                fits(gov, h)[0],
                step,
                load_step(gov, h, 0.0, step / s_n, f0)[0],
                float(trace.df.min()),
            )
        )
    return out


def frequency_notes(campus, f_min_hz) -> list:
    """
    What the frequency check's one response time per genset hides, in words: a genset whose drafted governor
    is not stable enough, and one that goes below ``f_min_hz`` with it while the check stays above
    (None: the project states two values for it, so nothing is held to it).
    """
    refuse_built(campus, all_periods=True)  # reads the gensets only
    f0, out = float(campus.net.f_hz), []
    for s in screen(campus):
        if not s.fits:
            out.append(
                f"“{s.unit}”: this check assumes one response time for the engine. The governor that the app can "
                "draft for PSS/E is not stable enough at this genset's inertia, so nothing confirms the frequency "
                "shown here: with the real governor it can be lower or higher. Ask the supplier for the "
                "governor's data."
            )
        elif (
            f_min_hz is not None and f0 + s.nadir_hz < f_min_hz <= f0 + s.check_nadir_hz
        ):
            out.append(
                f"“{s.unit}”: after its largest load step ({s.step_mw:g} MW, alone on the island) the frequency "
                f"falls to {f0 + s.check_nadir_hz:.2f} Hz in this check, but to {f0 + s.nadir_hz:.2f} Hz with the "
                f"governor model for PSS/E. That is below the limit of {f_min_hz:g} Hz, so a pass here is not "
                "certain. Ask the supplier for the governor's data."
            )
    return out
