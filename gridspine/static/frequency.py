"""First-pass island frequency check: aggregated inertia and droop (plan I6).

Plan: ``docs/superpowers/plans/2026-10-07-campus-island-operation.md``.

**The model**, one bus, every unit at the island's single frequency:

    M(t) dΔf/dt = Σ_i ΔP_i(t) − ΔP_event(t) − D·P_load·Δf/f0

with Δf in Hz, powers in MW and M in MW·s/Hz:

* an online **genset** adds 2·H·S_n/f0 to M once joined, and its governor
  ΔP_m: T_g dΔP_m/dt = −K·Δf − ΔP_m with K = P_n/(R·f0); an
  ``isochronous`` governor adds an integral, −K·(Δf + ∫Δf dt / T_i), so Δf
  settles at 0. ΔP_m is held to the load-acceptance step plus the ramp since
  it joined, and P0 + ΔP_m to [0, P_n]. A cold genset (``seamless``) joins
  at ``start_s`` + ``sync_s`` from P = 0;
* a **droop GFM**, in its native form, filters its measured power
  (τ_f dP_f/dt = P − P_f) and imposes f = f0 − R·f0·(P_f − P0)/P_n. On the
  shared bus that is P = P0 − K·(Δf + τ_f·dΔf/dt), so it adds K·τ_f to M
  and −K·Δf to ΣΔP. ``native_droop_reference`` codes the filter and the
  imposed frequency directly, for the cross-check;
* a **VSM** adds 2·H_v·S_n/f0 to M and −K·Δf (its steady-state gain 1/R
  about ω0 is the droop; no separate damping);
* a GFM beyond its P range or its current limit (i_max·S_n, in MW: a
  frequency screening sees only P) becomes a constant-P source at the limit,
  and its M and K go. With no machine joined and every GFM at a limit the
  result is ``COLLAPSE``, not a number;
* a **frequency-watt** GFL unit: −K_fw·sign(Δf)·max(0, |Δf| − db) after its
  delay, ramp-limited, capped at ``fw_p_limit_mw`` and at its headroom (PV
  only curtails: it has no upward reserve);
* a **PQ** GFL unit does not respond;
* a **UPS** (plan I6b) carries its IT load ``it_mw`` on its battery when it
  is off line: at an islanding if it ``transfers``, and whenever |Δf| leaves
  its input window ``f_window_hz`` (a drop-out, logged). Back inside the
  window it walks its load back in over ``walk_in_s``, up to its rating (``ups_mw``). The IT load on
  the battery is relief to the island balance; its energy is counted against
  the UPS's stored energy (``e_mwh``, e(t−1) from I3a).

The load damping D defaults to 0: a data centre is mostly constant power, so
that is the conservative choice (ledgered).

**Labelled a screening** (``LABEL``): no voltage dynamics, no inter-unit
oscillation, no current-limit dynamics.

The engine is numpy only; no pandapower. ``units_from_campus`` reads I4's
unit plan so both share one P0 and one K = P_n/R (plan N1).

**I6b** adds E4 (``e4_ups_bridged``: the dead-bus pickup and the Q1 bridge
check), E6 (``e6_planned``: the ramp time), the Q8 rerun
(``i_max_sensitivity``), the EMT/RMS flags (``emt_flags``), and the sweeps:
``e1_every_hour`` on I3a's lossless steps and ``campus_frequency_study`` at
every hour given (I4's ΔP_AC, pandapower through I4 and I5).
"""
import dataclasses
import math

import numpy as np

from gridspine.schema.switches import refuse_built
from gridspine.static import parallel
from gridspine.static import every_hour
from gridspine.static.every_hour import alike_hours, judge_hours
from gridspine.static.branch_years import at_period
from gridspine.static.switches import standing

#: Which gensets count in E2, E3 and E5 (owner, 2026-12-22: OFFGRID-DIESEL-1,
#: GRID-DIESEL-RUNNING-1). A stored summary that does not name this rule was
#: judged under an earlier one and is out of date.
RUNNING_RULE = "running-gensets-1"
#: How an event is judged, in the frequency summary only: the steepest rate of
#: change over any window of the event (E3-01), the event run until it has
#: settled (E3-04), what each UPS did in it (E3-03, E3-08), and the energy
#: each battery holds (E3-02), the start from a dead bus with the hour's
#: own critical load, and no pass where the island load flow does not hold.
EVENT_RULE = "settled-event-with-ups-battery-energy-and-dead-bus-7"


def rule_changed(summary):
    """What a stored frequency ``summary`` judged by an earlier rule than the
    ones applied now, as the words after "an earlier rule for"; None when it
    names both rules."""
    if summary.get("running_rule") != RUNNING_RULE:
        return "which gensets count"
    return None if summary.get("event_rule") == EVENT_RULE else "how an event is judged"


LABEL = "frequency screening (single-bus aggregate; no voltage dynamics)"
COLLAPSE = "frequency collapse: no grid-forming headroom"
F0 = 50.0
#: An isochronous governor's integral time and, without its own droop_pct,
#: its proportional droop (assumed, ledgered).
ISO_TI_S = 2.0
ISO_DROOP = 0.04
LEDGER = (
    "frequency: load damping D = 0 by default (a data centre is mostly constant power; conservative)",
    f"frequency: an isochronous governor is a PI on Δf with T_i = {ISO_TI_S:g} s and, without droop_pct, "
    f"a {ISO_DROOP:.0%} proportional droop (assumed)",
    "frequency: a GFM's current limit is i_max · S_n taken as MW; the screening sees active power only",
    "frequency: PV frequency-watt only curtails; it carries no upward reserve",
    "frequency: a UPS walks its IT load back in linearly over walk_in_s, from the islanding or from the "
    "moment the frequency is back inside its window; it drops off again whenever |Δf| leaves the window",
)


@dataclasses.dataclass(frozen=True)
class Unit:
    """One unit of the island, as the frequency model sees it. ``model`` is
    ``genset``, ``gfm_droop``, ``gfm_vsm``, ``gfl_fw``, ``ups``, ``fixed``
    (a battery that keeps its power whatever the frequency, while it has the energy),
    ``inertia`` (H·S alone: no response and no limit; I7's inversion) or
    ``none``. Powers in MW; ``r`` is the droop in pu on P_n; ``h`` H on S_n
    (a genset's H, a VSM's H_v). A genset's ``start_s`` + ``sync_s`` is its
    join time when cold (``ready_s``). A UPS's ``ups`` holds ``it_mw``,
    ``walk_in_s``, ``f_window_hz``, ``transfers`` and ``e_mwh``; it carries
    its rating ``p_n`` at most (``ups_mw``). ``e_out`` and ``e_in`` are the MWh
    a battery can still give and take (``_battery_energy``): inf without
    a limit, NaN not known; at 0 it gives, or takes, no power."""
    name: str
    model: str
    p0: float
    p_n: float
    s_n: float = math.nan
    p_min: float = 0.0
    p_max: float = math.nan
    r: float = math.nan
    h: float = 0.0
    tau_f: float = 0.0
    t_g: float = 0.5
    isochronous: bool = False
    step_mw: float = math.inf
    ramp_mw_per_s: float = math.inf
    join_s: float = 0.0
    i_max_mw: float = math.inf
    fw: dict = dataclasses.field(default_factory=dict)
    start_s: float = 0.0
    sync_s: float = 0.0
    ups: dict = dataclasses.field(default_factory=dict)
    unit_mw: float = math.nan     # a genset of several units: one unit's MW (N+k removes units; NaN: one unit)
    e_out: float = math.inf
    e_in: float = math.inf
    site_gensets: dict = dataclasses.field(default_factory=dict)     # of a battery: ``_site_gensets``

    @property
    def ready_s(self):
        """A cold genset's start plus synchronisation, s: when it can join."""
        return self.start_s + self.sync_s

    def k(self, f0=F0):
        """The droop gain P_n / (R·f0), MW/Hz."""
        return self.p_n / (self.r * f0) if self.r == self.r and self.r else 0.0

    @property
    def hi(self):
        hi = min(self.p_max if self.p_max == self.p_max else self.p_n, self.i_max_mw)
        return min(hi, 0.0) if self.e_out <= 0.0 else hi

    @property
    def lo(self):
        lo = max(self.p_min, -self.i_max_mw)
        return max(lo, 0.0) if self.e_in <= 0.0 else lo


@dataclasses.dataclass
class Trace:
    t: np.ndarray
    df: np.ndarray               # Hz
    dp: dict                     # unit -> ΔP from P0 over t, MW
    saturated: dict              # unit -> first time at a limit, s (absent: never)
    collapse: float | None       # the time of collapse, s, or None
    rocof0: float                # dΔf/dt at 0⁺, Hz/s
    ups: dict = dataclasses.field(default_factory=dict)    # UPS -> UpsLog
    label: str = LABEL
    trip: tuple | None = None    # (t, what): Δf crossed the trip floor or ceiling at t (``TripFloor``)
    settled: bool = True         # False: still moving at the longest run (``settled_run``)
    note: str = ""               # what the run does not show, though it judged the event
    open: str = ""               # why the event is not judged to its end, though it has settled
    batteries: dict = dataclasses.field(default_factory=dict)  # battery -> (t, "empty" | "full"): asked for more
    left: dict = dataclasses.field(default_factory=dict)       # battery -> (e_out, e_in) at the end, MWh
    must_last_s: float = math.nan  # how long a battery has to last (``battery_must_last``); NaN: not settled, or unknown
    lasts_min: float = math.nan  # until the first battery is empty or full (``_lasts_min``)


@dataclasses.dataclass
class UpsLog:
    """What a UPS did in the event: when it dropped off line (window
    violations), the energy its battery gave, and when its IT load was back
    on the island (``None``: still on its battery at the end)."""
    drops: list
    energy_mwh: float
    t_online_s: float | None
    e_mwh: float
    it_mw: float = 0.0
    rating_mw: float = math.inf

    @property
    def autonomy_ok(self):
        """The battery held out, and the load is back on the island."""
        if self.energy_mwh > 0.0 and self.e_mwh != self.e_mwh:
            return None                                  # its stored energy is not known
        return self.t_online_s is not None and not self.energy_mwh > self.e_mwh + 1e-12


def ups_mw(u):
    """What UPS ``u`` carries on its battery: its IT load, at most its rating
    (E3-03), as the hub solve caps its relief."""
    return min(u.ups["it_mw"], u.p_n)


def overloaded(it_mw, rating_mw):
    """Whether an IT load is above the rating of the UPS that must carry it."""
    return it_mw > rating_mw * (1.0 + 1e-6)


def _gfm_m(u, f0):
    if u.model == "gfm_droop":
        return u.p_n * u.tau_f / (u.r * f0)
    return 2.0 * u.h * u.s_n / f0                                      # VSM


def _balance(units, x, t, dp_event, f0, damping):
    """``(dΔf/dt, ΔP of each GFM, saturated GFMs)`` at state ``x``; the
    saturated set is found by iteration (a GFM beyond a limit holds it)."""
    return _Island(units, f0).balance(x, t, dp_event, damping)


class _Island:
    """``units``' constants, worked out once per run so the integrator's
    steps do not recompute them (``simulate``). Each sum is taken in the
    units' order and each constant is the same expression as in the model,
    so a run gives the same numbers, to the bit, as one that recomputes
    them every step."""

    def __init__(self, units, f0):
        self.f0 = f0
        self.plain = []                  # (model, name, M term, join_s) in unit order
        self.gfm = []                    # (name, M term, K, -K, P0, hi, lo)
        self.gensets = []                # (unit, name, integral key, K, T_g, join_s, bounds)
        for u in units:
            if u.model == "genset":
                self.plain.append(("genset", u.name, 2.0 * u.h * u.s_n / f0, u.join_s))
                k = u.p_n / ((u.r if u.r == u.r and u.r else ISO_DROOP) * f0)
                self.gensets.append((u, u.name, f"{u.name}~i" if u.isochronous else None, k, u.t_g, u.join_s,
                                     (u.step_mw, u.ramp_mw_per_s, 0.0 - u.p0, max(0.0, u.p_n - u.p0))))
            elif u.model == "inertia":
                self.plain.append(("inertia", u.name, 2.0 * u.h * u.s_n / f0, 0.0))
            elif u.model in ("gfl_fw", "ups", "fixed"):
                self.plain.append(("p", u.name, 0.0, 0.0))
            elif u.model in ("gfm_droop", "gfm_vsm"):
                self.gfm.append((u.name, _gfm_m(u, f0), u.p_n / (u.r * f0), -u.p_n / (u.r * f0), u.p0, u.hi, u.lo))

    def balance(self, x, t, dp_event, damping):
        """``_balance`` at state ``x``; a GFM's held ΔP at a limit is kept
        in ``lim``, never in ``x``."""
        f0, df = self.f0, x["df"]
        sat, lim = set(), {}
        for _ in range(len(self.gfm) + 1):
            m, p = 0.0, -dp_event(t) - damping * df / f0
            for model, name, mt, join in self.plain:
                if model == "genset":
                    if t >= join:
                        m += mt
                        p += x[name]
                elif model == "inertia":
                    m += mt
                else:
                    p += x[name]
            for name, gm, k, _, _, _, _ in self.gfm:
                if name in sat:
                    p += lim[name]
                else:
                    m += gm
                    p -= k * df
            if m <= 0.0:
                return None, {}, sat
            rocof = p / m
            new, dps = set(), {}
            for name, gm, _, nk, p0, hi, lo in self.gfm:
                dpu = nk * df - gm * rocof
                if name in sat:
                    dps[name] = lim[name]
                    new.add(name)
                elif p0 + dpu > hi + 1e-9 or p0 + dpu < lo - 1e-9:
                    lim[name] = (hi if p0 + dpu > hi else lo) - p0
                    new.add(name)
                else:
                    dps[name] = dpu
            if new == sat:
                return rocof, dps, sat
            sat = new
        raise RuntimeError("the GFM saturation set did not settle")

    def stepper(self, dp_event, damping):
        """``step(x, t, dt, rocof)``: one RK4 step of ``x``, in place, and
        False where the island is lost inside it; ``rocof`` is the balance at
        ``(x, t)``, or None where it has to be taken again. Most of a study's
        time is spent here, so the states are a list and ``balance`` is
        written out (its sums in the same order, so the same numbers)."""
        f0, gfm, held = self.f0, self.gfm, {}
        names, at, gensets = ["df"], {}, []
        for u, name, ikey, k, t_g, join, bounds in self.gensets:
            at[name] = i = len(names)
            names += [name, ikey] if ikey else [name]
            gensets.append((i, u if ikey else None, -k, t_g, join, *bounds))
        plain = [(at.get(name), name if model == "p" else None, mt, join) for model, name, mt, join in self.plain]
        powers = [name for model, name, _, _ in self.plain if model == "p"]

        def balance(v, t):
            df = v[0]
            m0, p0 = 0.0, -dp_event(t) - damping * df / f0
            for i, name, mt, join in plain:
                if i is not None:
                    if t >= join:
                        m0 += mt
                        p0 += v[i]
                elif name is None:
                    m0 += mt
                else:
                    p0 += held[name]
            sat, lim = set(), {}
            for _ in range(len(gfm) + 1):
                m, p = m0, p0
                for name, gm, k, _, _, _, _ in gfm:
                    if name in sat:
                        p += lim[name]
                    else:
                        m += gm
                        p -= k * df
                if m <= 0.0:
                    return None
                rocof = p / m
                new = set()
                for name, gm, _, nk, base, hi, lo in gfm:
                    if name in sat:
                        new.add(name)
                        continue
                    dpu = nk * df - gm * rocof
                    if base + dpu > hi + 1e-9 or base + dpu < lo - 1e-9:
                        lim[name] = (hi if base + dpu > hi else lo) - base
                        new.add(name)
                if new == sat:
                    return rocof
                sat = new
            raise RuntimeError("the GFM saturation set did not settle")

        def deriv(v, t, rocof=None):
            """The time derivatives of the states."""
            if rocof is None:
                rocof = balance(v, t)
                if rocof is None:
                    return None
            out, df = [rocof], v[0]
            for i, iso, nk, t_g, join, step_mw, ramp, z_lo, z_hi in gensets:
                if t < join:
                    out += [0.0, 0.0] if iso else [0.0]
                    continue
                p = v[i]
                dp_dt = (nk * (df + (v[i + 1] / ISO_TI_S if iso else 0.0)) - p) / t_g
                # anti-windup (``_genset_bounds``): a genset at a bound moves no
                # faster outward than the bound does, so the RK4 stages inside a
                # step never count power beyond it (``clamp`` holds it only after)
                elapsed = t - join
                room = step_mw + (ramp * elapsed if elapsed > 0.0 else 0.0)
                if p >= (room if room < z_hi else z_hi) - 1e-12:
                    dp_dt = min(dp_dt, ramp if room < z_hi else 0.0)
                if p <= (-room if -room > z_lo else z_lo) + 1e-12:
                    dp_dt = max(dp_dt, -ramp if -room > z_lo else 0.0)
                out.append(dp_dt)
                if iso:
                    out.append(_hold_integral(iso, p, df, t))
            return out

        def rk4(x, t, dt, rocof):
            for name in powers:
                held[name] = x[name]
            v, half = [x[name] for name in names], dt / 2
            k1 = deriv(v, t, rocof)
            k2 = deriv([a + half * b for a, b in zip(v, k1)], t + half) if k1 else None
            k3 = deriv([a + half * b for a, b in zip(v, k2)], t + half) if k2 else None
            k4 = deriv([a + dt * b for a, b in zip(v, k3)], t + dt) if k3 else None
            if k4 is None:
                return False
            sixth = dt / 6.0
            for name, a, b, c, d, e in zip(names, v, k1, k2, k3, k4):
                x[name] = a + sixth * (b + 2 * c + 2 * d + e)
            for i, join in late:                       # an integral starts with the first whole step
                if t < join:
                    x[names[i]] = v[i]
            return True

        late = [(i + 1, join) for i, iso, _, _, join, *_ in gensets if iso and join > 0.0]
        return rk4

    def clamp(self, x, t):
        """Hold the genset states to their limits after a step."""
        for _, name, _, _, _, join, (step_mw, ramp, z_lo, z_hi) in self.gensets:
            if t >= join:
                elapsed = t - join
                room = step_mw + (ramp * elapsed if elapsed > 0.0 else 0.0)
                x[name] = min(max(x[name], max(-room, z_lo)), min(room, z_hi))


def _hold_integral(u, p, df, t):
    """Anti-windup for the isochronous integral: at a bound it does not
    integrate an error that pushes the genset further out (Δf < 0 at its
    upper bound, > 0 at its lower), so it does not wind up while the genset
    is held and overshoot once released."""
    lo, hi, _, _ = _genset_bounds(u, t)
    if (p >= hi - 1e-12 and df < 0.0) or (p <= lo + 1e-12 and df > 0.0):
        return 0.0
    return df


def _genset_bounds(u, t):
    """``(lo, hi, rate_lo, rate_hi)``: a joined genset's ΔP range at ``t``,
    its step plus ramp since joining within 0..P_n, and how fast each bound
    moves (the ramp while it binds, else 0)."""
    elapsed = t - u.join_s
    room = u.step_mw + (u.ramp_mw_per_s * elapsed if elapsed > 0.0 else 0.0)
    lo, hi = max(-room, 0.0 - u.p0), min(room, max(0.0, u.p_n - u.p0))   # P0 may round above the running units
    ramp = u.ramp_mw_per_s
    return lo, hi, -ramp if -room > 0.0 - u.p0 else 0.0, ramp if room < u.p_n - u.p0 else 0.0


def _fw_step(units, x, t, dt):
    for u in units:
        if u.model == "fixed":
            x[u.name] = _fixed_dp(u)
        if u.model != "gfl_fw" or t < u.fw["delay_s"]:
            continue
        target = min(max(_fw_law(u, x["df"]), u.lo - u.p0), u.hi - u.p0)
        step = u.fw["ramp_mw_per_s"] * dt
        x[u.name] += min(max(target - x[u.name], -step), step)


def _fw_law(u, df):
    """The ΔP the frequency-watt law of ``u`` asks for at Δf ``df``, before its own limits."""
    f = u.fw
    dp = f["k_mw_per_hz"] * max(0.0, abs(df) - f["deadband_hz"])
    return -math.copysign(min(dp, f["p_limit_mw"]), df)


def _fixed_dp(u):
    """The ΔP of a ``fixed`` battery: 0, or all its power once its energy has ended."""
    return min(max(0.0, u.lo - u.p0), u.hi - u.p0)


def _follower_state(u, df):
    """``"empty"`` or ``"full"`` where a battery that follows the grid is
    asked, by its schedule and its law at Δf ``df``, for energy it does not
    have; else None."""
    if u.model not in ("gfl_fw", "fixed") or (u.e_out > 0.0 and u.e_in > 0.0):
        return None
    p = u.p0 + (_fw_law(u, df) if u.model == "gfl_fw" else 0.0)
    if u.e_out <= 0.0 and p > 1e-9:
        return "empty"
    return "full" if u.e_in <= 0.0 and p < -1e-9 else None


def _ups_step(units, x, dt, log, t):
    """A UPS off line, or past its window, carries its IT load; back inside
    the window it walks the load back in. ``log`` gathers the drops and the
    battery energy."""
    for u in units:
        if u.model != "ups":
            continue
        a, rec, before = u.ups, log[u.name], x[u.name]
        if abs(x["df"]) > a["f_window_hz"]:
            if before < ups_mw(u) - 1e-12:
                rec["drops"].append(float(t))
            x[u.name] = ups_mw(u)
            rec["energy_mws"] += before * dt              # on its battery from the end of the step
        elif before > 0.0:
            rate = ups_mw(u) / a["walk_in_s"] if a["walk_in_s"] > 0 else math.inf
            x[u.name] = max(0.0, before - rate * dt)
            rec["energy_mws"] += 0.5 * (before + x[u.name]) * dt if rate * dt <= before else 0.5 * before ** 2 / rate
            if x[u.name] == 0.0:
                rec["t_online"] = float(t)
        if x[u.name] > 0.0:
            rec["t_online"] = None


def simulate(units, dp_event, t_end=20.0, dt=1e-3, f0=F0, damping=0.0, islanding=False, floor=None) -> Trace:
    """Integrate the island frequency after ``dp_event(t)`` (MW, positive a
    deficit: load gained or generation lost) with ``units`` (``Unit``).
    Fixed-step RK4 on Δf and the governors; the frequency-watt ramps, the
    UPS states and the limits are applied after each step. ``islanding``:
    the event opens the PCC, so a UPS that ``transfers`` starts on its
    battery. A ``dp_event`` with an ``advance(t, Δf, RoCoF)`` method is told
    the state after each step and may change itself (E4's pickup).
    ``floor`` (a ``TripFloor``): once Δf crosses it the run stops there, a
    trip (``Trace.trip``), not a number; None runs to ``t_end``."""
    units = list(units)
    left = {u.name: [u.e_out, u.e_in] for u in units if u.e_out != math.inf or u.e_in != math.inf}
    saturated, batteries, collapse, trip = {}, {}, None, None

    def at_a_limit(names, dps, tt):
        """Note the GFMs of ``names``, at a limit at ``tt``: a battery asked
        for energy it does not have apart from those at their power."""
        for u in units:
            if u.name in names:
                state = _energy_state(u, dps.get(u.name))
                if state:
                    batteries.setdefault(u.name, (float(tt), state))
                else:
                    saturated.setdefault(u.name, float(tt))
    x = {"df": 0.0}
    ups_log = {}
    for u in units:
        if u.model in ("genset", "gfl_fw"):
            x[u.name] = 0.0
        if u.model == "fixed":
            x[u.name] = _fixed_dp(u)
        if u.model == "genset" and u.isochronous:
            x[f"{u.name}~i"] = 0.0
        if u.model == "ups":
            x[u.name] = ups_mw(u) if islanding and u.ups["transfers"] else 0.0
            ups_log[u.name] = {"drops": [], "energy_mws": 0.0, "t_online": None if x[u.name] > 0 else 0.0}
    advance = getattr(dp_event, "advance", None)
    n = int(round(t_end / dt)) + 1
    t = np.linspace(0.0, (n - 1) * dt, n)
    df = np.zeros(n)
    dp = {u.name: np.zeros(n) for u in units}
    island = _Island(units, f0)
    rocof0, _, sat = island.balance(x, 0.0, dp_event, damping)
    if rocof0 is None:
        at_a_limit({u.name for u in units if u.name in sat and _energy_state(u, None)}, {}, 0.0)
        return Trace(t[:1], df[:1], {k: v[:1] for k, v in dp.items()}, {}, 0.0, math.nan,
                     _ups_logs(units, ups_log), batteries=batteries)

    rk4 = island.stepper(dp_event, damping)
    for i, tt in enumerate(t.tolist()):                # floats: numpy's scalars are slow to add
        rocof, dps, sat = island.balance(x, tt, dp_event, damping)
        if rocof is not None and advance and advance(float(tt), x["df"], rocof):
            rocof, dps, sat = island.balance(x, tt, dp_event, damping)
        if rocof is None:
            at_a_limit({u.name for u in units if u.name in sat and _energy_state(u, None)}, {}, tt)
            collapse = float(tt)
            t, df = t[:i], df[:i]
            dp = {k: v[:i] for k, v in dp.items()}
            break
        df[i] = x["df"]
        for u in units:
            if u.model in ("gfm_droop", "gfm_vsm"):
                dp[u.name][i] = dps[u.name]
            elif u.model in ("genset", "gfl_fw", "ups", "fixed"):
                dp[u.name][i] = x[u.name] if (u.model != "genset" or tt >= u.join_s) else 0.0
        at_a_limit(sat, dps, tt)
        for u in units if left else ():
            state = _follower_state(u, x["df"])
            if state:
                batteries.setdefault(u.name, (float(tt), state))
        if left and _use_energy(units, left, {u: dp[u][i] for u in left}, dt):
            island = _Island(units, f0)
            rk4 = island.stepper(dp_event, damping)
        crossed = _tripped(floor, x["df"], f0)
        if crossed is not None:
            trip = (float(tt), crossed)
            t, df = t[:i + 1], df[:i + 1]
            dp = {k: v[:i + 1] for k, v in dp.items()}
            break
        if i == n - 1:
            break
        # the step's first slope is the balance just taken at (x, tt); an event
        # with ``advance`` may have changed itself since, so it is taken again
        if not rk4(x, tt, dt, None if advance else rocof):
            collapse = float(tt + dt)
            _, _, sat = island.balance(x, tt, dp_event, damping)
            at_a_limit({u.name for u in units if u.name in sat and _energy_state(u, None)}, {}, collapse)
            t, df = t[:i + 1], df[:i + 1]
            dp = {k: v[:i + 1] for k, v in dp.items()}
            break
        island.clamp(x, tt + dt)
        _fw_step(units, x, tt + dt, dt)
        _ups_step(units, x, dt, ups_log, tt + dt)
    return Trace(t, df, dp, saturated, collapse, float(rocof0), _ups_logs(units, ups_log), trip=trip,
                 batteries=batteries, left={k: tuple(v) for k, v in left.items()})


#: What a battery's own charging gives back within an event: the round trip at
#: the assumed efficiency each way.
BATTERY_ETA = 0.95
#: A battery within this share of its energy capacity of a limit is at it:
#: the solve's own rounding.
ENERGY_TOL = 1e-3


#: The stored energy is the hour's: what a battery lasts is told up to its end.
HOUR_S = 3600.0
#: Said beside a result that a battery's energy decided.
ENERGY_MOMENT = "energy counted at the start or the end of the hour, whichever is less"
#: What an event's ``note`` says when a battery does not last the hour, after its name.
SHORT_BATTERY = "is {} before the hour is over, at the power it settles on"
#: The parts of a ``note`` that leave something open; any other note is information beside a result.
NOT_SIMULATED = "which was not simulated"
START_NOT_CHECKED = "must have started, which is not checked"
#: How a start's ``note`` says what the model takes as given: the same at every start, so it stays in the table.
PARALLELED = "takes every genset unit left as synchronised before the first block"


def leaves_open(note):
    """Whether an event's ``note`` names something that was not judged."""
    return NOT_SIMULATED in note or START_NOT_CHECKED in note


def told_beside(note):
    """The parts of an event's ``note`` to say beside its result: all but how the model works (``PARALLELED``)."""
    return "; ".join(part for part in note.split("; ") if not part.startswith(PARALLELED))


def _energy_state(u, dp):
    """``"empty"`` or ``"full"`` where battery ``u`` is held at 0 MW by its
    energy at ΔP ``dp`` (None: the island is lost), else None."""
    p = 0.0 if dp is None else u.p0 + dp
    if u.e_out <= 0.0 and p >= -1e-9:
        return "empty"
    return "full" if u.e_in <= 0.0 and p <= 1e-9 else None


def _use_energy(units, left, dp, dt):
    """Take a step of ``dt`` s at P0 + ``dp`` from what each battery has
    ``left``; one that reaches 0 gives (or takes) no more for the rest of the
    event. True when a unit of ``units`` changed."""
    changed = False
    for j, u in enumerate(units):
        if u.name not in left:
            continue
        e, room = (u.p0 + dp[u.name]) * dt / 3600.0, left[u.name]
        room[0] -= e if e > 0.0 else e * BATTERY_ETA ** 2
        room[1] += e
        if u.e_out > 0.0 >= room[0]:
            units[j] = u = dataclasses.replace(u, e_out=0.0)
            changed = True
        if u.e_in > 0.0 >= room[1]:
            units[j] = dataclasses.replace(u, e_in=0.0)
            changed = True
    return changed


def _ups_logs(units, log):
    return {u.name: UpsLog(log[u.name]["drops"], log[u.name]["energy_mws"] / 3600.0, log[u.name]["t_online"],
                           u.ups["e_mwh"], u.ups["it_mw"], u.p_n) for u in units if u.model == "ups"}


#: An event is run until every UPS has its load back on the island, every
#: genset has joined and the frequency is steady (E3-04), at most this long.
EVENT_T_MAX = 600.0
EVENT_STEADY_HZ_PER_S = 1e-4
#: The time step (s) of a run beyond its first horizon.
EVENT_LONG_DT = 5e-3
#: Further from f0 than any limit the schema takes (40 to 70 Hz): such an
#: event has failed, so its run is not made longer.
RUNAWAY_HZ = 20.0


def _settled(trace, units):
    """Whether nothing in the event is left to happen: a collapse or a trip,
    or every UPS load back, every genset joined and a steady tail. A genset
    that joins after ``EVENT_T_MAX`` is not waited for."""
    if trace.collapse is not None or trace.trip is not None:
        return True
    return (all(rec.t_online_s is not None for rec in trace.ups.values())
            and all(u.join_s <= trace.t[-1] for u in units if u.model == "genset" and u.join_s <= EVENT_T_MAX)
            and _steady_tail(trace, tol=EVENT_STEADY_HZ_PER_S))


#: The first horizon (s) of an event: the least a battery has to last, also
#: where the event is steady sooner.
FIRST_HORIZON_S = 20.0


def battery_must_last(gensets, settled_s=FIRST_HORIZON_S):
    """``(seconds, for what)`` a battery has to last after an outage (owner,
    RESERVE-TIME-1): the longer of the event's settling time and the slowest
    genset's start plus synchronising. ``gensets`` is ``{name: (start_s,
    sync_s)}`` of the whole site, running or not. NaN where a genset states no
    time. The check and the planning reserve read this one function."""
    seconds, what = settled_s, "the event settles"
    for name, times in gensets.items():
        ready = math.nan if None in times else float(sum(times))
        if ready != ready:
            return math.nan, f"genset {name} has no start or synchronising time"
        if ready > seconds:
            seconds, what = ready, f"genset {name} has started and synchronised"
    return seconds, what


def _must_last(units, settled_s):
    """``battery_must_last`` of an event on ``units``: of the site's gensets
    (``Unit.site_gensets``), with those of ``units``, on their join."""
    times = {u.name: (0.0, max(u.ready_s, u.join_s)) for u in units if u.model == "genset"}
    for u in units:
        times.update(u.site_gensets)
    return battery_must_last(times, settled_s)


def settled_run(units, run, t_end=20.0, dt=1e-3) -> Trace:
    """``run(t_end, dt)``, an event on ``units``, from its first horizon
    doubled until it has settled (``_settled``), at most ``EVENT_T_MAX`` and
    no longer once the frequency has run away (``RUNAWAY_HZ``);
    ``Trace.settled`` False where it still has not. A battery that ends
    before the time it has to last (``_must_last``) is run past that moment;
    one that ends later is named in ``Trace.note`` with the time."""
    trace, settled_s, ends = run(t_end, dt), None, math.inf
    while True:
        done = _settled(trace, units)
        if done:
            settled_s = max(t_end, FIRST_HORIZON_S) if settled_s is None else settled_s
            must, what = _must_last(units, settled_s)
            trace.must_last_s = must
            ends, _ = _next_end(trace, units, t_end)
        if (done and not ends < min(must, EVENT_T_MAX)) or t_end >= EVENT_T_MAX or np.max(np.abs(trace.df)) > RUNAWAY_HZ:
            break
        t_end = min(max(2.0 * t_end, ends + FIRST_HORIZON_S if done else 0.0), EVENT_T_MAX)
        dt = max(dt, EVENT_LONG_DT)
        trace = run(t_end, dt)
    trace.settled = done
    trace.lasts_min, first = _lasts_min(trace, units, t_end)
    late = [f"{u.name} joins after {u.join_s:g} s" for u in units if u.model == "genset" and u.join_s > EVENT_T_MAX]
    if late:
        trace.note = "; ".join(filter(None, [f"judged for the first {t_end:g} s: {', '.join(late)}, {NOT_SIMULATED}",
                                             trace.note]))
    if done and trace.lasts_min == trace.lasts_min:
        rests = ends <= HOUR_S                               # else the island held without the one that ended
        gensets = sorted({n for u in units for n in u.site_gensets}) if rests else []
        trace.note = "; ".join(filter(None, [
            trace.note, first, f"it must last {must:g} s, until {what}" if rests and must == must else "",
            f"when it ends, {', '.join(gensets)} {START_NOT_CHECKED}" if gensets else ""]))
        if rests and not must <= EVENT_T_MAX:                # the time is not known, or longer than what is simulated
            trace.open = (f"the battery must last {must:g} s, until {what}: longer than the {EVENT_T_MAX:g} s that are simulated"
                          if must == must else f"how long the battery must last is not known: {what}")
    return trace


#: How the ``binding`` of a row starts whose event could not be judged to its
#: end: ``ok`` None, neither a pass nor a failure.
NOT_CHECKED = "not checked"


def _ends(name, state):
    return f"battery {name} {SHORT_BATTERY.format(state)}"


def _next_end(trace, units, t_end):
    """``(seconds after the event, words)`` of the next battery that is empty
    or full at the power it has at the end of the run; ``(inf, "")`` where
    none will be, or the island is lost."""
    first = math.inf, ""
    if trace.collapse is not None or trace.trip is not None:
        return first
    for u in units:
        if u.name in trace.left:
            p, (out, room) = u.p0 + trace.dp[u.name][-1], trace.left[u.name]
            e = out if p > 0.0 else room
            if abs(p) > 1e-6 and 0.0 < e < math.inf:
                first = min(first, (t_end + e / abs(p) * 3600.0, _ends(u.name, "empty" if p > 0.0 else "full")))
    return first


def _lasts_min(trace, units, t_end):
    """``(minutes, words)``: how long after the event the first battery is
    empty, or full, at the power it settled on, and which one; ``(NaN, "")``
    where that is not within the hour (``HOUR_S``) or the island is lost."""
    if trace.collapse is not None or trace.trip is not None:
        return math.nan, ""
    first, words = min([*((t, _ends(name, state)) for name, (t, state) in trace.batteries.items()),
                        _next_end(trace, units, t_end)])
    return (first / 60.0, words) if first <= HOUR_S else (math.nan, "")


def ups_findings(trace):
    """``(failures, open questions)`` of the UPSs in an event, as text
    (E3-03, E3-08): a UPS asked for more than its rating or more energy than
    it holds fails; one whose load is still not back, or whose energy is not
    known, leaves the event open. Nothing where the island is lost anyway."""
    fails, open_ = [], []
    if trace.collapse is not None or trace.trip is not None:
        return fails, open_
    for name, rec in trace.ups.items():
        if not rec.energy_mwh > 0.0:
            continue                                     # it stayed on line
        if overloaded(rec.it_mw, rec.rating_mw):
            fails.append(f"UPS {name}: rated {rec.rating_mw:.4g} MW, below its IT load of {rec.it_mw:.4g} MW")
        if rec.energy_mwh > rec.e_mwh + 1e-12:
            fails.append(f"UPS {name}: its battery runs out ({rec.energy_mwh:.3g} MWh needed, it can give {rec.e_mwh:.3g} MWh)")
        elif rec.e_mwh != rec.e_mwh:
            open_.append(f"UPS {name}: its stored energy is not known")
        elif rec.t_online_s is None:
            open_.append(f"UPS {name}: its IT load is not back after {trace.t[-1]:g} s")
    return fails, open_


def native_droop_reference(genset, gfm, dp, t_end=5.0, dt=1e-3, f0=F0):
    """An independently coded genset plus one native droop GFM after a step
    ``dp`` (MW), for the cross-check with ``simulate``'s aggregate form
    (plan I6, D'Arco–Suul). States: the GFM's filtered power P_f, the
    genset's governor ΔP_m. The GFM imposes Δf = −R·f0·ΔP_f/P_n; its
    electrical output and the genset's swing are solved together each step.
    No limits. Returns ``(t, Δf)``."""
    kg = genset.p_n / (genset.r * f0)
    mg = 2.0 * genset.h * genset.s_n / f0
    n = int(round(t_end / dt)) + 1
    t = np.linspace(0.0, (n - 1) * dt, n)
    out = np.zeros(n)

    def rhs(pf, pm):
        df = -gfm.r * f0 * pf / gfm.p_n
        # unknowns: P_gfm (ΔP of the GFM) and dΔf/dt
        #   dΔf/dt = −(R f0 / P_n) (P_gfm − P_f) / τ_f        (the imposed frequency, differentiated)
        #   mg dΔf/dt = ΔP_m + P_gfm − dp                       (the genset swing, the bus balance)
        a = np.array([[gfm.r * f0 / (gfm.p_n * gfm.tau_f), 1.0], [-1.0, mg]])
        b = np.array([gfm.r * f0 * pf / (gfm.p_n * gfm.tau_f), pm - dp])
        p_gfm, rocof = np.linalg.solve(a, b)
        return (p_gfm - pf) / gfm.tau_f, (-kg * df - pm) / genset.t_g, df

    pf = pm = 0.0
    for i in range(n):
        d1f, d1m, out[i] = rhs(pf, pm)
        if i == n - 1:
            break
        d2f, d2m, _ = rhs(pf + dt / 2 * d1f, pm + dt / 2 * d1m)
        d3f, d3m, _ = rhs(pf + dt / 2 * d2f, pm + dt / 2 * d2m)
        d4f, d4m, _ = rhs(pf + dt * d3f, pm + dt * d3m)
        pf += dt / 6 * (d1f + 2 * d2f + 2 * d3f + d4f)
        pm += dt / 6 * (d1m + 2 * d2m + 2 * d3m + d4m)
    return t, out


# ── metrics and limits ──────────────────────────────────────────────────────

@dataclasses.dataclass
class Metrics:
    rocof0_hz_per_s: float
    rocof_window_hz_per_s: float  # the largest change over any ``window_ms`` (signed), as a rate
    window_ms: float
    nadir_hz: float              # the extreme Δf (signed: below 0 for a deficit)
    t_nadir_s: float
    df_qss_hz: float
    t_return_s: float            # the last time |Δf − Δf_qss| leaves the band; 0 if it never does
    saturated: dict
    collapse: float | None
    trip: tuple | None = None    # (t, what), from the ``Trace``
    df_min_hz: float = math.nan  # the lowest and the highest Δf over the event; NaN: read
    df_max_hz: float = math.nan  # ``nadir_hz`` for both (a ``Metrics`` built by hand)


@dataclasses.dataclass(frozen=True)
class TripFloor:
    """Where the island's protection ends the run: Δf below ``lo_hz`` or
    above ``hi_hz`` (absolute Hz; NaN: none on that side), each named by
    what sets it (``trip_floor``)."""
    lo_hz: float = math.nan
    lo_what: str = ""
    hi_hz: float = math.nan
    hi_what: str = ""


def trip_floor(limits, equipment_=(), f0=F0) -> TripFloor:
    """The lowest frequency any limit allows, and the highest: the
    transition and steady-island f_min / f_max and each piece of
    equipment's low and high (``equipment``; an undefined side, NaN, is
    skipped). Beyond it the linear model means nothing (owner,
    2026-10-14), so the event ends as a trip. ``judge`` fails a run that
    reaches either side, since it checks the lowest and the highest Δf, so
    the floor changes the label and the figures, never the verdict. Where
    a UPS window sets it, the run stops before that UPS's transfer is
    modelled; the verdict is the same, the window failed."""
    tr, st = limits["transition"], limits["steady_island"]
    lows = [(tr["f_min_hz"], "transition f_min"), (st["f_min_hz"], "steady-island f_min")]
    highs = [(tr["f_max_hz"], "transition f_max"), (st["f_max_hz"], "steady-island f_max")]
    # A limit with two values is never judged, so a trip must lie beyond both.
    for (set_, field), t in (limits.get(TWO_VALUES) or {}).items():
        label = f"{LIMIT_SET_WORDS[set_]} {field.removesuffix('_hz')}"
        if field == "f_min_hz":
            lows.append((t.settings, label))
        elif field == "f_max_hz":
            highs.append((t.settings, label))
    for label, lo, hi in equipment_:
        if lo == lo:
            lows.append((lo, label))
        if hi == hi:
            highs.append((hi, label))
    lo, lo_what = min(lows, key=lambda c: c[0])
    hi, hi_what = max(highs, key=lambda c: c[0])
    return TripFloor(float(lo), lo_what, float(hi), hi_what)


def _tripped(floor, df, f0):
    """What ``df`` crossed of ``floor``, or None."""
    if floor is None:
        return None
    f = f0 + df
    if f < floor.lo_hz:
        return f"Δf below the {floor.lo_hz:g} Hz floor ({floor.lo_what})"
    if f > floor.hi_hz:
        return f"Δf above the {floor.hi_hz:g} Hz ceiling ({floor.hi_what})"
    return None


def metrics(trace, window_ms=500.0, band_hz=0.1) -> Metrics:
    """The event's frequency figures from a ``Trace``."""
    if trace.collapse is not None:
        return Metrics(trace.rocof0, math.nan, window_ms, math.nan, math.nan, math.nan, math.nan,
                       dict(trace.saturated), trace.collapse)
    if trace.trip is not None:
        return Metrics(trace.rocof0, math.nan, window_ms, math.nan, math.nan, math.nan, math.nan,
                       dict(trace.saturated), None, trace.trip)
    # RoCoF: the steepest window anywhere in the event, Δf 0 before it (E3-01)
    dt = trace.t[1] - trace.t[0]
    iw = max(1, int(round(window_ms / 1000.0 / dt)))
    change = trace.df - np.concatenate([np.zeros(iw), trace.df])[:len(trace.df)]
    rocof_w = change[int(np.argmax(np.abs(change)))] / (iw * dt)
    i_ext = int(np.argmax(np.abs(trace.df)))
    qss = float(trace.df[-1])
    outside = np.flatnonzero(np.abs(trace.df - qss) > band_hz)
    t_ret = float(trace.t[outside[-1]]) if outside.size else 0.0
    return Metrics(trace.rocof0, float(rocof_w), window_ms, float(trace.df[i_ext]), float(trace.t[i_ext]), qss,
                   t_ret, dict(trace.saturated), None, None, float(trace.df.min()), float(trace.df.max()))


#: The key beside ``limits``' sets with the limits that have two values: ``{(set, field): TwoValues}``.
TWO_VALUES = "two_values"
LIMIT_SET_WORDS = {"transition": "transition", "steady_island": "steady island"}
#: What each requirement that may have two values is called (the island settings page's names), and its unit.
_REQUIREMENT_WORDS = {
    "rocof_hz_per_s": ("rate of change", "Hz/s"), "f_min_hz": ("lowest frequency", "Hz"),
    "f_max_hz": ("highest frequency", "Hz"), "qss_band_hz": ("settled band", "Hz"),
    "rocof_window_ms": ("rate-of-change window", "ms"), "pickup_blocks": ("pickup blocks", "MW"),
    "bridge_s": ("UPS bridge", "s"), "genset_redundancy_n": ("genset redundancy", ""),
    "sustained_h": ("sustained ride-through", "h"), "ride_through_storage": ("ride-through storage", ""),
}
#: The same for the relay checks (``island_hours``).
RELAY_REQUIREMENT_WORDS = {
    "relay_sensitivity": ("relay sensitivity", ""),
    "gfl_min_case": ("grid-following units in the minimum fault case", ""),
}
_SCENARIO_WORDS = {"seamless": "Seamless", "ups_bridged": "UPS-bridged", "planned": "Planned"}
#: Requirements that shape E4's pickup and its UPS bridge: with two values, neither is judged.
_PICKUP_REQUIREMENTS = ("pickup_blocks", "bridge_s", "genset_redundancy_n")
#: The same at an hour whose pickup rests on batteries: how long they must last, and which they are.
_RIDE_REQUIREMENTS = ("sustained_h", "ride_through_storage")
#: The limits ``judge`` reads; the sets hold two more that nothing is held to.
_JUDGED_LIMITS = {("transition", "rocof_hz_per_s"), ("transition", "f_min_hz"), ("transition", "f_max_hz"),
                  ("steady_island", "f_min_hz"), ("steady_island", "f_max_hz"), ("steady_island", "qss_band_hz")}
NOT_JUDGED = "not judged"
#: How the reason starts for a scenario only one of the two files holds.
ONE_SIDED = "the scenario"


@dataclasses.dataclass(frozen=True)
class TwoValues:
    """A requirement the island settings and the campus file hold differently: the check held to it is
    not judged, since nobody knows which of the two is meant."""
    name: str
    unit: str
    settings: object
    campus: object

    def __str__(self) -> str:
        def words(v):
            if v is None:
                return "no value"
            if isinstance(v, str):
                return v
            if isinstance(v, (list, tuple)):
                v = " / ".join(x if isinstance(x, str) else f"{x:g}" for x in v) or "none"
            else:
                v = f"{v:g}"
            return f"{v} {self.unit}".rstrip()
        return (f"{NOT_JUDGED}: the island settings and the campus file hold different values for the {self.name}: "
                f"{words(self.settings)} and {words(self.campus)}")


def scenarios_on_one_side(differences) -> list[str]:
    """In words, each scenario only one of the two files holds: its checks do not stand for both."""
    settings, campus = (set(v or ()) for v in differences.get("scenarios", ((), ())))
    here, there = "the island settings", "the campus file"
    return [f"{NOT_JUDGED}: {ONE_SIDED} “{words}” is in {a} and not in {b}" for name, words in _SCENARIO_WORDS.items()
            for a, b, only in ((here, there, settings - campus), (there, here, campus - settings)) if name in only]


def two_values(differences, words=None) -> dict:
    """``{requirement path: TwoValues}`` of the requirements in ``differences``, ``{path: (settings' value,
    campus file's value)}``, that a check here is held to; a path is dotted, as the campus file nests it
    (``frequency_limits.transition.rocof_hz_per_s``). The others are left out. ``words``: the requirements a
    check is held to, by default the frequency check's."""
    words, out = words or _REQUIREMENT_WORDS, {}
    for path, (settings, campus) in differences.items():
        *parents, field = path.split(".")
        if field not in words or parents and (parents[-1], field) not in _JUDGED_LIMITS:
            continue
        name, unit = words[field]
        if parents:
            name = f"{name} ({LIMIT_SET_WORDS[parents[-1]]})"
        out[path] = TwoValues(name, unit, settings, campus)
    return out


@dataclasses.dataclass
class Verdict:
    ok: bool | None              # None: nothing broken, but a limit has two values and is not judged
    binding: str | None          # the most sensitive limit broken, named
    failures: list               # every limit broken, as text
    worst: float = 0.0           # the binding limit's relative exceedance (inf on collapse)
    #: How near a limit the event comes over every value that is judged: the
    #: largest relative exceedance, below 0 where all hold (−0.1: the nearest
    #: value uses 90 % of what its limit allows), inf on a collapse or trip.
    closest: float = -math.inf


def trip_label(trip):
    """``"trip: Δf below the 47.5 Hz floor (transition f_min) at t = 3.21 s"``."""
    t, what = trip
    return f"trip: {what} at t = {t:.2f} s"


def judge(m, limits, f0=F0, equipment=()) -> Verdict:
    """``m`` against the ``transition`` limits during the event and the
    ``steady_island`` ones after it (requirements ``frequency_limits``
    values), and against each piece of ``equipment``: ``(label, f_low_hz,
    f_high_hz)``, e.g. a UPS input window or a chiller's ``f_trip_hz``.
    The binding limit is the broken one exceeded most **relative to what it
    allows** (f0 − f_min, f_max − f0, the RoCoF limit, the band), so limits
    of different kinds compare. The low limits are read on the lowest Δf
    and the high ones on the highest, so a dip that recovers into an
    overshoot is judged on both. A limit with two values (``limits``'
    ``TWO_VALUES``) is not judged: the event still fails on another limit;
    with none broken its ``ok`` is None and ``binding`` says why."""
    unclear = limits.get(TWO_VALUES) or {}
    if m.collapse is not None:
        return Verdict(False, COLLAPSE, [COLLAPSE], math.inf, math.inf)
    if m.trip is not None:
        label = trip_label(m.trip)
        return Verdict(False, label, [label], math.inf, math.inf)
    tr, st = limits["transition"], limits["steady_island"]
    f_qss = f0 + m.df_qss_hz
    f_lo = f0 + (m.nadir_hz if math.isnan(m.df_min_hz) else m.df_min_hz)
    f_hi = f0 + (m.nadir_hz if math.isnan(m.df_max_hz) else m.df_max_hz)

    def low(label, limit, f):
        return label, (limit - f) / (f0 - limit)

    def high(label, limit, f):
        return label, (f - limit) / (limit - f0)

    checks = [] if ("transition", "rocof_hz_per_s") in unclear else [
        (f"transition RoCoF {abs(m.rocof_window_hz_per_s):.2f} Hz/s over {m.window_ms:g} ms against "
         f"{tr['rocof_hz_per_s']:g} Hz/s", (abs(m.rocof_window_hz_per_s) - tr["rocof_hz_per_s"]) / tr["rocof_hz_per_s"])]
    if ("transition", "f_min_hz") not in unclear:
        checks.append(low(f"transition nadir {f_lo:.2f} Hz against {tr['f_min_hz']:g} Hz", tr["f_min_hz"], f_lo))
    if ("transition", "f_max_hz") not in unclear:
        checks.append(high(f"transition peak {f_hi:.2f} Hz against {tr['f_max_hz']:g} Hz", tr["f_max_hz"], f_hi))
    band = f"steady island {f_qss:.2f} Hz against {st['f_min_hz']:g}-{st['f_max_hz']:g} Hz"
    sides = [side(band, st[field], f_qss) for field, side in (("f_min_hz", low), ("f_max_hz", high))
             if ("steady_island", field) not in unclear]
    if sides:
        checks.append(max(sides, key=lambda c: c[1]))
    if ("steady_island", "qss_band_hz") not in unclear:
        checks.append((f"steady island deviation {abs(m.df_qss_hz):.2f} Hz against {st['qss_band_hz']:g} Hz",
                       (abs(m.df_qss_hz) - st["qss_band_hz"]) / st["qss_band_hz"]))
    for label, lo, hi in equipment:
        checks.append(low(f"{label}, nadir {f_lo:.2f} Hz against {lo:g} Hz", lo, f_lo))
        if hi == hi:
            checks.append(high(f"{label}, peak {f_hi:.2f} Hz against {hi:g} Hz", hi, f_hi))
    broken = sorted(((over, label) for label, over in checks if over > 1e-12), reverse=True)
    closest = max((over for _, over in checks), default=-math.inf)
    if unclear and not broken:
        return Verdict(None, "; ".join(dict.fromkeys(str(t) for t in unclear.values())), [], closest=closest)
    return Verdict(not broken, broken[0][1] if broken else None, [label for _, label in broken],
                   broken[0][0] if broken else 0.0, closest)


# ── units and events ───────────────────────────────────────────────────────

def _battery_energy(campus, uid, urow):
    """``{"e_out", "e_in"}``, the MWh battery ``uid`` can give and take at the
    hour, from its I3a row ``urow``: the solve's own figures (its floor and
    efficiencies), else worked out from e(t−1) with ``BATTERY_ETA`` and no
    floor (``energy_assumed``); NaN where not even that is known."""
    size = float(campus.units.at[uid, "e_mwh"])
    out, room = (float(urow[c]) if urow is not None else math.nan for c in ("energy_out_mwh", "energy_in_mwh"))
    if out != out or room != room:
        soc = float(urow["soc_start_mwh"]) if urow is not None else math.nan
        out, room = soc * BATTERY_ETA, (size - soc) / BATTERY_ETA
    return {"e_out": 0.0 if out <= ENERGY_TOL * size else out, "e_in": 0.0 if room <= ENERGY_TOL * size else room}


def energy_assumed(campus, island_unit_hourly) -> list:
    """The batteries whose efficiency and floor, and the UPSs whose
    efficiency, the island table does not give, so they are assumed
    (``_battery_energy``, ``units_from_campus``)."""
    stores = {str(u) for u in campus.units.index[campus.units["kind"].isin(["bess", "ups"])]}
    lacks = island_unit_hourly[island_unit_hourly["energy_out_mwh"].isna() & island_unit_hourly["soc_start_mwh"].notna()]
    return sorted(stores & set(lacks["unit_id"].astype(str)))


def _site_gensets(campus, names):
    """``{genset: (start_s, sync_s)}`` of the gensets among ``names``, the
    units built, whether they run or not."""
    return {uid: tuple(b["values"].get(k) for k in ("start_s", "sync_s")) for uid, b in campus.island["units"].items()
            if b["kind"] == "genset" and uid in names}


def _with_energy(campus, units, urows):
    """``units`` with each battery's energy at the hour (E3-02) and the
    gensets it has to bridge to; without an island table (``urows`` None) no
    battery has a limit."""
    if urows is None:
        return units
    by_unit = {r["unit_id"]: r for _, r in urows.iterrows()}
    site = _site_gensets(campus, {u.name for u in units})
    out = []
    for u in units:
        if campus.units.at[u.name, "kind"] == "bess":
            e = _battery_energy(campus, u.name, by_unit.get(u.name))
            if u.model == "fixed":                       # it only ever gives, or only takes
                e["e_in" if u.p0 > 0.0 else "e_out"] = math.inf
            u = dataclasses.replace(u, **e, site_gensets=site)
        out.append(u)
    return out


def units_from_campus(campus, rows, online=None, cold=(), soc=None):
    """The island's ``Unit`` list at one hour, from I4's unit plan (its P0
    and its references), so ΔP and K are shared with ``island_flow``.
    ``cold`` gensets join at ``start_s`` + ``sync_s`` from P = 0. A UPS
    carries the hour's draw of its ``it_load``; the energy it can give is
    ``soc[uid]`` (e(t−1), I3a) when given, else the campus ``e_mwh``, less
    its discharge loss (``BATTERY_ETA``)."""
    refuse_built(campus)
    from gridspine.static.island_flow import IslandSettings, _build, p_range

    _, plan, _ = _build(campus, rows, online, IslandSettings())
    soc = soc or {}
    out = []
    for uid, r in plan.iterrows():
        if r["role"] in ("offline", "load") or r["block"] is None:
            continue
        v = r["block"]["values"]
        p0, p_n, s_n = float(r["p0_mw"]), float(r["p_n"]), float(r["s_n"])
        if r["kind"] == "ups":
            it = sum(-float(plan.at[lid, "p0_mw"]) for lid in r["block"]["it_load"])
            e = soc.get(uid, campus.units.at[uid, "e_mwh"])
            out.append(Unit(uid, "ups", 0.0, p_n, s_n,
                            ups={"it_mw": it, "walk_in_s": v["walk_in_s"], "f_window_hz": v["f_window_hz"],
                                 "transfers": r["block"]["transfers_on_islanding"], "e_mwh": float(e) * BATTERY_ETA}))
            continue
        if r["kind"] == "genset":
            join = (v["start_s"] + v["sync_s"]) if uid in cold else 0.0
            out.append(Unit(uid, "genset", 0.0 if uid in cold else p0, p_n, s_n, *p_range("genset", p_n, p0),
                            r=v["droop_pct"] / 100.0 if "droop_pct" in v else math.nan, h=v["H_s"], t_g=v["T_g_s"],
                            isochronous=r["block"]["governor"] == "isochronous",
                            step_mw=v["load_step_max_pct"] / 100.0 * p_n, ramp_mw_per_s=v["ramp_pu_per_s"] * p_n,
                            join_s=join, start_s=v["start_s"], sync_s=v["sync_s"],
                            unit_mw=v.get("unit_mw", math.nan)))
            continue
        control = r["block"].get("control")
        lo, hi = p_range(r["kind"], p_n, p0)
        if control in ("gfm_droop", "gfm_vsm"):
            out.append(Unit(uid, control, p0, p_n, s_n, lo, hi,
                            r=v["droop_pct"] / 100.0, h=v.get("H_v_s", 0.0), tau_f=v.get("tau_f_s", 0.0),
                            i_max_mw=v["i_max_pu"] * s_n))
        elif control == "gfl_fw":
            out.append(Unit(uid, "gfl_fw", p0, p_n, s_n, lo, hi,
                            fw={"k_mw_per_hz": v["fw_k_mw_per_hz"], "deadband_hz": v["fw_deadband_hz"],
                                "delay_s": v["fw_delay_s"], "ramp_mw_per_s": v["fw_ramp_mw_per_s"],
                                "p_limit_mw": v["fw_p_limit_mw"]}))
        elif r["kind"] == "bess" and p0:                  # it answers nothing, but its energy can end
            out.append(Unit(uid, "fixed", p0, p_n, s_n, min(p0, 0.0), max(p0, 0.0)))
    return out


def step(dp_mw, at_s=0.0):
    """A step of ``dp_mw`` (positive: a deficit) at ``at_s``."""
    return lambda t: dp_mw if t >= at_s else 0.0


def e1_islanding(units, import_mw, **kw):
    """E1: the PCC opens with ``import_mw`` crossing it (negative when the
    site exports, an over-frequency). Cold gensets join on their own clock;
    a UPS that transfers starts on its battery and walks back in."""
    return simulate(units, step(import_mw), islanding=True, **kw)


def e2_load_step(units, step_mw, **kw):
    """E2: the largest load step (a chiller restart, a UPS walk-in block)."""
    return simulate(units, step(step_mw), **kw)


def e3_unit_trip(units, name, **kw):
    """E3 of a whole source: ``name`` trips, a genset with all its units; its
    P0 is lost and its response goes with it. ``unit_out`` is E3 of a unit."""
    lost = next(u for u in units if u.name == name)
    rest = [u for u in units if u.name != name]
    return simulate(rest, step(lost.p0), **kw)


@dataclasses.dataclass
class UnitTrip:
    """What E3 takes out: ``mw`` lost with ``rating_mw`` of ``name``;
    ``left`` is what stays of its genset (None: nothing); ``trips`` says how
    much of a genset it is (None: no genset)."""
    name: str
    mw: float
    rating_mw: float
    left: Unit | None = None
    trips: str | None = None


#: E3's ``trips`` where a genset's unit size is not stated.
WHOLE_GENSET = "whole genset trips, unit size not stated"


def unit_out(u, all_run):
    """The trip of the largest running unit of ``u`` (owner, 2026-12-22,
    UNIT-TRIP-1), a ``UnitTrip``: one unit of a genset whose unit size is
    known, else the whole source. A unit's output is the genset's, shared in
    proportion to the rating over the units that carry it: those counted
    where only running units are (``all_run``, an open tie), else the fewest
    that can (``_fewest``), since every built one has joined there."""
    if u.model != "genset":
        return UnitTrip(u.name, u.p0, u.p_n)
    if not u.unit_mw > 0:
        return UnitTrip(u.name, u.p0, u.p_n, trips=WHOLE_GENSET)
    if u.unit_mw >= u.p_n * (1.0 - 1e-9):
        return UnitTrip(u.name, u.p0, u.p_n, trips="1 of 1 unit trips")
    n = min(_fewest(u.p_n if all_run else u.p0, u.unit_mw), _fewest(u.p_n, u.unit_mw))
    lost = u.p0 * u.unit_mw / min(u.p_n, n * u.unit_mw)
    left = dataclasses.replace(_scaled(u, 1.0 - u.unit_mw / u.p_n), p0=u.p0 - lost)
    joined = _fewest(u.p_n, u.unit_mw)
    return UnitTrip(u.name, lost, u.unit_mw, left, f"1 of {n} unit" + ("" if n == 1 else "s")
                    + (f" carrying the output trips · {joined} units run in all" if joined > n else " trips"))


def _after_trip(units, trip):
    """``units`` once ``trip`` has happened."""
    return [u if u.name != trip.name else trip.left for u in units if u.name != trip.name or trip.left is not None]


#: The models E3 does not trip: a UPS, a unit that is out, and a source on a
#: fixed power (E5 covers the PV as a whole).
NOT_TRIPPED = ("ups", "none", "fixed")


def unit_trips(units, all_run) -> list:
    """Every trip E3 tries, ``[(UnitTrip, [names])]`` by name: the
    ``unit_out`` of each source of ``units`` (``NOT_TRIPPED`` aside), one that
    gives nothing or charges included. Sources alike in everything but the
    name share one trip, under the first name: losing either leaves the same
    island."""
    alike = {}
    for u in sorted(units, key=lambda u: u.name):
        if u.model not in NOT_TRIPPED:
            alike.setdefault(repr(dataclasses.replace(u, name="")), []).append(u)
    return [(unit_out(us[0], all_run), [u.name for u in us]) for us in alike.values()]


def largest_trip(units, all_run):
    """The ``unit_out`` of ``units`` that loses the most power, the larger
    rating at a tie; None without a source. E3 tries every one (``unit_trips``)."""
    return max((trip for trip, _ in unit_trips(units, all_run)), key=lambda x: (abs(x.mw), x.rating_mw), default=None)


def trip_order(ok, closest, mw, name):
    """The sort key of one trip's outcome, the worst first (owner's reviewers,
    2026-12-31): failed before not judged before passed; within one of these
    the one nearest a limit or furthest past it (``Verdict.closest``), then
    the larger loss, then the name."""
    return (0 if failed(ok) else 2 if passed(ok) else 1, -closest, -abs(mw), name)


def tried_words(rows, counts) -> str:
    """E3's ``tried``: for how many of the sources the trip fails, and for how
    many it is not judged. ``counts``: the sources each row stands for."""
    n = sum(counts)
    fails = sum(k for r, k in zip(rows, counts) if failed(r["ok"]))
    open_ = sum(k for r, k in zip(rows, counts) if not failed(r["ok"]) and not passed(r["ok"]))
    return (f"fails for {fails} of {n} source{'' if n == 1 else 's'}"
            + (f"; not judged for {open_}" if open_ else ""))


def e5_pv_loss(units, lost_mw, **kw):
    """E5: PV output lost in the island (a cloud)."""
    return simulate(units, step(lost_mw), **kw)


# ── I6b: the ups_bridged start, planned islanding, Q8 and the EMT flags ─────

@dataclasses.dataclass
class Bridge:
    """The Q1 bridge check for one UPS under ``ups_bridged``: its stored
    energy at the IT load lasts ``autonomy_s``; it must last ``needed_s`` =
    max(``bridge_s``, the gensets' ready time + the last block's pickup), and
    its rating must carry the load."""
    ups: str
    it_mw: float
    e_mwh: float
    autonomy_s: float
    needed_s: float
    ok: bool | None              # None: its stored energy is not known
    rating_mw: float = math.inf


@dataclasses.dataclass
class BridgedStart:
    """E4. ``trace`` runs from ``ready_s`` (the dead bus until then); the
    blocks are picked up at ``block_times_s`` on that clock; ``blocks``
    holds each block's ``Metrics``, judged from nominal (f0 restored between
    blocks). ``complete``: every block settled within its horizon.
    ``dropped`` names what N+k removed: a genset, or ``"NAME: 1 x U MW"``.
    ``steps`` holds the MW of each block of the hour's load; ``short`` says
    why the units left cannot carry it, "" where they can; ``leans`` names
    the batteries a start rests on, with the MW left to spare, "" without."""
    trace: Trace
    ready_s: float
    block_times_s: list
    blocks: list
    complete: bool
    bridge: list
    dropped: list                # the gensets left out (N+k)
    steps: list = dataclasses.field(default_factory=list)
    short: str = ""
    leans: str = ""


def _scaled(g, f):
    """Genset ``g`` with the share ``f`` of its units: its rating, MVA (and
    with it the inertia), droop gain, load step and ramp scale."""
    return dataclasses.replace(g, p_n=g.p_n * f, s_n=g.s_n * f, p_max=g.hi * f, step_mw=g.step_mw * f,
                               ramp_mw_per_s=g.ramp_mw_per_s * f)


def _remove_units(gens, k):
    """N+k as I2b (owner, 2026-10-14): ``k`` times, the largest unit fails
    to start: a whole genset, or one ``unit_mw`` of a genset that has
    several (its rating, MVA, load step and ramp scale down; H stays on the
    remaining MVA). Returns ``(gensets left, what was removed)``."""
    gens, removed = list(gens), []
    for _ in range(k):
        if not gens:
            break

        def unit(g):
            return g.unit_mw if g.unit_mw == g.unit_mw and 0 < g.unit_mw < g.p_n else g.p_n
        g = max(gens, key=lambda g: (unit(g), g.p_n, g.name))
        u = unit(g)
        if u >= g.p_n - 1e-9:
            gens.remove(g)
            removed.append(g.name)
            continue
        gens[gens.index(g)] = _scaled(g, (g.p_n - u) / g.p_n)
        removed.append(f"{g.name}: 1 x {u:g} MW")
    return gens, removed


def _engines(g) -> int:
    """How many units genset ``g`` has: each is synchronised on its own."""
    several = g.unit_mw == g.unit_mw and 0 < g.unit_mw < g.p_n
    return math.ceil(g.p_n / g.unit_mw - 1e-9) if several else 1


def _longest_ready(gens, k) -> float:
    """The longest time (s) until every unit left has joined, over the sets
    of ``k`` units that can fail to start: the longest start among those
    left, then each one synchronised after the other. It is not always the
    largest units that are out: a quick one missing leaves the slow ones.
    ``inf`` with no unit left."""
    longest = math.inf if sum(map(_engines, gens)) <= k else 0.0
    for slow in gens:
        others = sorted(g.sync_s for g in gens for _ in range(_engines(g) - (g is slow)))
        longest = max(longest, slow.start_s + slow.sync_s + sum(others[k:]))
    return longest


def _load_steps(blocks, load) -> list:
    """The blocks that pick up ``load`` MW: ``blocks`` in their order, the
    last one cut to what is left."""
    out, left = [], float(load)
    for b in blocks:
        if left <= 1e-9:
            break
        out.append(min(float(b), left))
        left -= out[-1]
    return out


def _carried(gens, total, f0) -> dict:
    """What each genset gives once ``total`` MW has settled and the frequency
    is back at f0: the isochronous ones first, by rating, then the others by
    their droop gain; what a unit at its limit cannot take goes to the rest."""
    p = dict.fromkeys((g.name for g in gens), 0.0)
    left = max(0.0, total)
    for group in ([(g, g.p_n) for g in gens if g.isochronous], [(g, g.k(f0)) for g in gens if not g.isochronous]):
        while left > 1e-12 and (room := [(g, w) for g, w in group if g.hi - p[g.name] > 1e-12 and w > 0.0]):
            level = min(left / sum(w for _, w in room), *((g.hi - p[g.name]) / w for g, w in room))
            for g, w in room:
                p[g.name] += level * w
            left -= level * sum(w for _, w in room)
    return p


def _settled_hz(units, step_mw, f0) -> float:
    """The Δf at which ``units`` have taken ``step_mw`` MW: 0 while the
    isochronous gensets can, then along the droops of the others, each up to
    its limit. NaN where all of them together cannot take it."""
    left = step_mw - sum(max(0.0, u.hi - u.p0) for u in units if u.model == "genset" and u.isochronous)
    if left <= 1e-12:
        return 0.0
    droop = sorted((max(0.0, u.hi - u.p0) / u.k(f0), u.k(f0)) for u in units
                   if not (u.model == "genset" and u.isochronous) and u.k(f0) > 0.0)
    k, dev = sum(k for _, k in droop), 0.0
    for limit, gain in droop:                     # each unit stops at its limit, the nearest one first
        if left <= (limit - dev) * k + 1e-12:
            return -(dev + left / k)
        left -= (limit - dev) * k
        dev, k = limit, k - gain
    return math.nan


def _settle_time(trace, settled, band_hz, settle_hz_per_s):
    """The first time after 0 that Δf is within ``band_hz`` of ``settled``
    and |RoCoF| ≤ ``settle_hz_per_s``: the governors have recovered (inf if
    never within the trace)."""
    if trace.collapse is not None or trace.trip is not None or len(trace.t) < 2:
        return math.inf
    rocof = np.gradient(trace.df, trace.t)
    ok = (np.abs(trace.df - settled) <= band_hz) & (np.abs(rocof) <= settle_hz_per_s) & (trace.t > 0)
    hit = np.flatnonzero(ok)
    return float(trace.t[hit[0]]) if hit.size else math.inf


#: E4 runs each block only until its tail is steady: |RoCoF| at most
#: ``E4_STEADY_HZ_PER_S`` over the last ``E4_STEADY_HOLD_S``. The first run is
#: ``E4_FIRST_S`` long, doubled while the tail still moves, up to ``t_end``.
#: The settled value read from the last sample then differs from the full
#: horizon's by at most the tolerance times the slowest time constant.
E4_STEADY_HZ_PER_S = 1e-6
E4_STEADY_HOLD_S = 5.0
E4_FIRST_S = 20.0


def _steady_tail(trace, hold_s=E4_STEADY_HOLD_S, tol=E4_STEADY_HZ_PER_S):
    """True when the last ``hold_s`` of ``trace`` hold |RoCoF| ≤ ``tol``,
    or the island has collapsed (nothing more to see)."""
    if trace.collapse is not None or trace.trip is not None:
        return True
    if trace.t[-1] < hold_s:
        return False
    sel = trace.t >= trace.t[-1] - hold_s - 1e-12
    return float(np.max(np.abs(np.gradient(trace.df[sel], trace.t[sel])))) <= tol


def _block_run(units, block, t_end, dt, f0, first_s=E4_FIRST_S, floor=None):
    """One E4 block, run until its tail is steady (``_steady_tail``): from
    ``first_s``, doubled each time the tail still moves, at most ``t_end``.
    A slow island (an isochronous genset, a ramp-limited one) is extended
    rather than read early."""
    t = min(first_s, t_end)
    while True:
        tr = simulate(units, step(block), t_end=t, dt=dt, f0=f0, floor=floor)
        if t >= t_end or _steady_tail(tr):
            return tr
        t = min(2.0 * t, t_end)


def e4_ups_bridged(gensets, blocks, ups=(), bridge_s=0.0, redundancy_n=0, band_hz=0.1, settle_hz_per_s=0.05,
                   window_ms=500.0, t_end=600.0, dt=5e-3, f0=F0, steady_stop=True, cache=None,
                   floor=None, load=None, batteries=(), shortfall_mw=math.nan, shortfall_mwh=math.nan,
                   ride_through_mwh=math.nan) -> BridgedStart:
    """E4, the ``ups_bridged`` start (plan I6b): the bus is dead, the UPSs
    carry the IT load, the gensets start and, once every one is ready
    (``_longest_ready`` over the units that can fail to start), pick up
    ``load`` MW, the hour's critical load, in the order of ``blocks``, the
    last one cut to what is left (None: all of ``blocks``).
    For the load the ``redundancy_n`` largest units fail to start (N+k as
    I2b's pickup row, ``_remove_units``). ``ups`` is ``(name, it_mw, e_mwh)`` per UPS,
    e_mwh being e(t−1), and its rating (MW) where known; the bridge check
    needs each to last max(``bridge_s``, ready + the last pickup) and to be
    rated for its load.

    **Between blocks** (owner, 2026-10-14; ledgered): once a block has
    settled (Δf within ``band_hz`` of −block/ΣK, or of 0 with an isochronous
    genset, and |RoCoF| ≤ ``settle_hz_per_s``), secondary or load-share
    control restores f0, so the next block starts from nominal with the units
    giving exactly the load picked up so far (``_carried``), their
    load-acceptance step and ramp counted afresh. Each block is
    simulated on its own, until its tail is steady (``_block_run``; at most
    ``t_end``; ``steady_stop`` False runs every block to ``t_end``); ``trace``
    joins them, each up to its settling, the last whole.

    **Batteries.** Where the gensets left cannot carry ``load``, the
    grid-forming ``batteries`` give what is missing, from the first block on,
    by their ratings, and answer each block by their droop on top, within the
    same power limit. ``shortfall_mw`` is what is missing in the hour by the
    solve's count, which knows a genset that is not fully available. They
    must hold ``shortfall_mwh``, what the hours of
    ``sustained_h`` ask of them (the solve's ride-through row), and what they
    give in the blocks, within ``ride_through_mwh``. Elsewhere the gensets
    are judged without their help, the harder case.

    ``cache`` (a dict) holds each block's run: it depends only on the units
    that take part, what they give before it, its MW and the run parameters,
    so hours with the same units share the blocks they have in common. The
    energy and the bridge are checked per call."""
    from gridspine.schema.contracts import ContractError

    if not blocks:
        raise ContractError("E4 needs the pickup blocks")
    all_gens = [g for g in gensets if g.model == "genset"]
    gens, dropped = _remove_units(all_gens, redundancy_n)
    ready = _longest_ready(all_gens, redundancy_n) if gens else 0.0
    listed, load = sum(float(b) for b in blocks), sum(float(b) for b in blocks) if load is None else float(load)
    steps = _load_steps(blocks, load)
    if load <= 1e-9:
        return BridgedStart(None, ready, [], [], True, _bridges(ups, bridge_s, ready), dropped)
    if not gens:
        return BridgedStart(None, math.inf, [], [], False, _bridges(ups, bridge_s, math.inf), dropped, steps,
                            f"no genset is left to start with {', '.join(dropped)} out" if dropped
                            else "there is no genset to start")
    nameplate = sum(g.hi for g in gens)
    # the solve's own shortfall of the hour counts too: it knows a genset that is not fully available
    lacks = max(load - nameplate, shortfall_mw if shortfall_mw == shortfall_mw else 0.0)
    lacks = min(lacks, load) if lacks > LOAD_TOL * load else 0.0
    left = min(nameplate, load - lacks) if lacks else nameplate
    if left < nameplate:
        gens = [_scaled(g, left / nameplate) for g in gens] if left > 0.0 else []
    # what a battery can give is judged on its energy at e(t−1), below, not on the hour's lower end
    batteries = [dataclasses.replace(b, p0=0.0, join_s=0.0, e_out=math.inf, e_in=math.inf) for b in batteries]
    room, reasons = sum(b.hi for b in batteries), []
    if load - listed > LOAD_TOL * load:
        reasons.append(f"the pickup blocks add up to {listed:g} MW, below the {load:.4g} MW of critical load")
    if lacks > room + LOAD_TOL * load:
        reasons.append(f"the gensets left{' and the batteries' if batteries else ''} carry {left + room:.4g} MW of the "
                       f"{load:.4g} MW of critical load")
    elif lacks and not (shortfall_mwh == shortfall_mwh and ride_through_mwh == ride_through_mwh):
        reasons.append(f"the gensets left carry {left:.4g} MW of the {load:.4g} MW of critical load, and the batteries' "
                       "stored energy is not known")
    elif shortfall_mwh > ride_through_mwh * (1.0 + LOAD_TOL) + 1e-9:
        reasons.append(f"the gensets left lack {shortfall_mwh:.3g} MWh of the critical load over the ride-through time, and "
                       f"the batteries hold {ride_through_mwh:.3g} MWh for it")
    share = lacks if not reasons else 0.0
    units = [dataclasses.replace(g, p0=0.0, join_s=0.0) for g in gens] + (batteries if share else [])
    trace, times, per, complete, given = _e4_pickup(units, steps, band_hz, settle_hz_per_s, window_ms, t_end, dt, f0,
                                                    steady_stop, floor, share, cache)
    if share and shortfall_mwh + given > ride_through_mwh:
        reasons.append(f"the batteries' {ride_through_mwh:.3g} MWh cover the {shortfall_mwh:.3g} MWh missing over the "
                       f"ride-through time, but not the {given:.2g} MWh they give in the load steps as well")
    complete = complete and not reasons
    # the spare rounds down: 0.0 is never shown as more
    leans = (f"rests on the {'battery' if len(batteries) == 1 else 'batteries'} {', '.join(b.name for b in batteries)}, "
             f"with {math.floor(10.0 * max(0.0, left + room - load) + 1e-9) / 10.0:.1f} MW to spare"
             if share and complete else "")
    return BridgedStart(trace, ready, times, per, complete,
                        _bridges(ups, bridge_s, ready + times[-1] if complete else math.inf), dropped, steps,
                        "; ".join(reasons), leans)


#: A load within this share of what the units carry is carried: the solve's
#: own rounding.
LOAD_TOL = 1e-6


def _bridges(ups, bridge_s, last_pickup) -> list:
    """The Q1 bridge check of each UPS against the later of ``bridge_s`` and
    the last pickup."""
    out = []
    for name, it, e, *rated in ups:
        autonomy = e * 3600.0 / it if it > 0 else math.inf
        needed = max(bridge_s, last_pickup)
        rating = rated[0] if rated else math.inf
        ok = None if autonomy != autonomy and not overloaded(it, rating) else autonomy >= needed and not overloaded(it, rating)
        out.append(Bridge(name, it, e, autonomy, needed, ok, rating))
    return out


def _e4_pickup(units, blocks, band_hz, settle_hz_per_s, window_ms, t_end, dt, f0, steady_stop, floor=None, share=0.0,
               cache=None):
    """E4's blocks on the reset units: ``(trace, block times, metrics,
    complete, MWh)``, the last what the batteries give in the blocks beyond
    the ``share`` MW they carry throughout."""
    gens, bats = [u for u in units if u.model == "genset"], [u for u in units if u.model != "genset"]
    room, picked, given = sum(b.hi for b in bats), 0.0, 0.0
    times, per, parts, complete, clock = [], [], [], True, 0.0
    for i, block in enumerate(blocks):
        key = (repr(units), block, band_hz, settle_hz_per_s, window_ms, t_end, dt, f0, steady_stop, floor)
        if cache is None or key not in cache:
            tr = (_block_run(units, block, t_end, dt, f0, floor=floor) if steady_stop
                  else simulate(units, step(block), t_end=t_end, dt=dt, f0=f0, floor=floor))
            # units that are exactly full have nothing left to bring the frequency back along their droop:
            # it stays where it has fallen to, and is judged there
            spare = sum(u.hi - u.p0 for u in units) - block
            full = abs(spare) <= LOAD_TOL * (picked + block)
            settled = float(tr.df[-1]) if full else _settled_hz(units, block, f0)
            done = (tr, metrics(tr, window_ms, band_hz), _settle_time(tr, settled, band_hz, settle_hz_per_s))
            if cache is not None:
                cache[key] = done
        else:
            done = cache[key]
        tr, m, t_set = done
        times.append(clock)
        per.append(m)
        last = i == len(blocks) - 1
        cut = tr.t <= (tr.t[-1] if last or t_set == math.inf else t_set) + 1e-12
        if i:                                     # its 0 is the previous block's settling instant
            cut &= tr.t > 0.0
        parts.append((tr.t[cut] + clock, tr.df[cut]))
        if t_set == math.inf:
            complete = False
            break
        clock += t_set
        upto = tr.t <= t_set + 1e-12
        given += sum(float(np.trapezoid(np.maximum(tr.dp[b.name][upto], 0.0), tr.t[upto])) for b in bats) / HOUR_S
        picked += block
        held = min(share, picked)
        p = _carried(gens, picked - held, f0) | {b.name: held * b.hi / room for b in bats}
        units = [dataclasses.replace(u, p0=p[u.name]) for u in units]
    t_all = np.concatenate([a for a, _ in parts])
    df_all = np.concatenate([b for _, b in parts])
    return Trace(t_all, df_all, {}, {}, None, per[0].rocof0_hz_per_s), times, per, complete, given


@dataclasses.dataclass
class PlannedIslanding:
    """E6. ``ramp_s``: the time for the island's units to take over the
    import before the PCC opens (inf, with the ``shortfall_mw``, when they
    cannot); ``p0`` the dispatch at the opening; ``trace`` the opening with
    the ``residual_mw`` left at the PCC (None when not feasible)."""
    feasible: bool
    ramp_s: float
    shortfall_mw: float
    p0: dict
    trace: Trace | None


def _ramp_room(u, tau, up):
    """What ``u`` can take over by ``tau`` s of a planned ramp. Gensets ramp
    at ``ramp_pu_per_s`` from their join; a GFM moves at once (a converter
    ramps in milliseconds; ledgered); a frequency-watt unit at its ramp;
    other units hold their dispatch."""
    room = max(0.0, (u.hi - u.p0) if up else (u.p0 - u.lo))
    if u.model == "genset":
        return min(room, u.ramp_mw_per_s * max(0.0, tau - u.join_s))
    if u.model in ("gfm_droop", "gfm_vsm"):
        return room
    if u.model == "gfl_fw":
        return min(room, u.fw["ramp_mw_per_s"] * tau)
    return 0.0


def e6_planned(units, import_mw, residual_mw=0.0, **kw) -> PlannedIslanding:
    """E6, ``planned`` islanding (plan I6b): the gensets and the storage
    ramp to cover ``import_mw`` (negative: the export is taken back), then
    the PCC opens with ``residual_mw`` left (≈ 0). Cold gensets start on
    their clock and ramp from their join; one that has not joined by then is
    not there yet, and the PCC waits for the first grid former. The take-over
    is shared in proportion to what each unit can give at the ramp time."""
    units = list(units)
    need, up = abs(import_mw), import_mw > 0

    def room(tau):
        return sum(_ramp_room(u, tau, up) for u in units)

    full = max([0.0] + [u.join_s + ((u.hi - u.lo) / u.ramp_mw_per_s if u.ramp_mw_per_s else 0.0)
                        for u in units if u.model == "genset"]
               + [((u.hi - u.lo) / u.fw["ramp_mw_per_s"]) for u in units if u.model == "gfl_fw"])
    if room(full) < need - 1e-9:
        return PlannedIslanding(False, math.inf, need - room(full), {u.name: u.p0 for u in units}, None)
    lo, hi = 0.0, full
    if room(0.0) >= need:
        hi = 0.0
    for _ in range(200):
        if hi - lo <= 1e-9:
            break
        mid = 0.5 * (lo + hi)
        lo, hi = (lo, mid) if room(mid) >= need else (mid, hi)
    formers = [u.join_s for u in units if u.model in ("genset", "gfm_droop", "gfm_vsm")]
    tau = max([hi, *([min(formers)] if formers else [])])      # nothing holds the island before the first has joined
    total = room(tau)
    sign = 1.0 if up else -1.0
    shifted = []
    for u in units:
        share = _ramp_room(u, tau, up) * need / total if total > 0 else 0.0
        shifted.append(dataclasses.replace(u, p0=u.p0 + sign * share, join_s=max(0.0, u.join_s - tau)) if u.model != "ups"
                       else u)
    trace = settled_run(shifted, lambda t, h: simulate(shifted, step(residual_mw), **{**kw, "t_end": t, "dt": h}),
                        kw.get("t_end", 20.0), kw.get("dt", 1e-3))
    return PlannedIslanding(True, tau, 0.0, {u.name: u.p0 for u in shifted}, trace)


def i_max_sensitivity(units, run, values):
    """Q8: ``run(units)`` again with every GFM's current limit at each of
    ``values`` (pu of S_n, the requirements' ``i_max_sensitivity_pu``).
    Returns ``[(i_max_pu, result)]``."""
    out = []
    for v in values:
        varied = [dataclasses.replace(u, i_max_mw=v * u.s_n) if u.model in ("gfm_droop", "gfm_vsm") else u
                  for u in units]
        out.append((v, run(varied)))
    return out


#: The EMT/RMS recommendation thresholds (plan I6; assumed, ledgered).
EMT_NADIR_MARGIN = 0.2       # of the allowed deviation f0 − f_min (or f_max − f0) left at the extreme
EMT_SCR = 3.0                # short-circuit ratio below which the grid or the island is weak
EMT_GFL_SHARE = 0.3          # of the online source MVA, grid-following
EMT_GFM_SHARE = 0.5          # of the online source MVA, grid-forming
LEDGER += (
    f"frequency: EMT/RMS is recommended below a {EMT_NADIR_MARGIN:.0%} nadir margin, on GFM saturation, "
    f"at SCR < {EMT_SCR:g} with a GFL share above {EMT_GFL_SHARE:.0%}, and in an island with SCR < {EMT_SCR:g} "
    f"and a GFM share above {EMT_GFM_SHARE:.0%} (thresholds assumed)",
    "frequency: E4 picks up the next block once the governors have recovered (within the band of the settled "
    "frequency, |RoCoF| ≤ 0.05 Hz/s). Before the first block every genset unit is synchronised, one after the "
    "other: the longest start and the sum of the sync times, with those units out that leave it longest (for the load "
    "the largest are out)",
    "frequency: E4 picks up the hour's own critical load (as the solve counts it, campus losses left out) in the "
    "order of the pickup blocks, the last one cut to what is left; full first blocks are the larger steps, and a load "
    "that rises during a long outage is judged at its own hour",
    "frequency: in E4 the grid-forming ride-through batteries give only what the gensets left cannot carry, if they "
    "hold, together, what the hours of the ride-through time ask of them and what they give in the load steps",
    "frequency: E4 assumes secondary or load-share control restores f0 between pickup blocks, so each block "
    "starts from nominal at the accumulated loading (owner, 2026-10-14); N+k removes the k largest units, a "
    "genset's unit_mw where it has several",
    "frequency: E6 takes a converter's ramp as instantaneous; gensets ramp at ramp_pu_per_s from their join",
    "frequency: E2, E3 and E5 start from I4's island dispatch at the nominal frequency (secondary control "
    "has restored it after the islanding)",
    "frequency: at an hour with the tie open, E2, E3 and E5 count only the gensets that run in that hour; a "
    "stopped one is out of the island and its start during the event is not credited. With the tie closed, "
    "every built genset has joined before them",
    "frequency: at the moment the grid opens (E1, the energy of the grid-forming units, E6) only the running units of a "
    "genset count; its other units, and a stopped genset, start and join on their clock. A genset without a stated unit "
    "size counts whole when it runs",
    "frequency: a genset runs when it is marked as always running or delivers more than 0.1 % of the rating of one of its units (under "
    "linearised unit commitment, from a share of 0.5)",
    "frequency: the solve does not record how many units of a genset run. Where a genset stands for several units "
    "(unit_mw), an hour with the tie open, and the moment the grid opens, count the fewest that can carry its dispatch: the rating, the inertia, the "
    "droop gain, the load step and the ramp are those of that many units",
    "frequency: E3 trips every source in turn and the worst outcome decides: a failed trip before one that is not judged "
    "before one that passes, then the one nearest a limit. A trip is one unit of a genset whose unit size (unit_mw) is known, "
    "a whole battery, or the whole genset where no unit size is stated, which the row says. One unit loses its share of "
    "the output over the fewest units that can carry it; the genset's other units stay. A source on a fixed power (a battery, "
    "PV or wind that does not answer the frequency) is not tried as the one that trips; E5 covers the PV as a whole",
    f"frequency: an event runs until every UPS has its load back, every genset has joined and the frequency is steady, at "
    f"most {EVENT_T_MAX:g} s; one that has not settled by then is not checked, unless it broke a limit",
    "frequency: a UPS carries its rating at most. An event fails when a UPS on its battery is rated below its IT load "
    "or runs out of energy. What it can give is its energy at the start of the hour less the discharge loss the solve "
    f"counts; {BATTERY_ETA:g} is assumed where the solve does not record it",
    f"frequency: a battery gives and takes what it has stored at the start or the end of the hour, whichever is less (within {ENERGY_TOL:.1%} of its "
    f"capacity it counts as empty or full). An empty one gives no power, a full one takes none, in the events and in the "
    f"island dispatch they start from; its scheduled power counts as well, whatever its control. Where the solve does not record its "
    f"efficiency and floor, {BATTERY_ETA:g} each way and no floor are assumed, and the energy at the start of the hour counts",
    f"frequency: a battery has to last for the longer of the event's settling time (at least {FIRST_HORIZON_S:g} s) and the start plus "
    "synchronising of the site's slowest genset; one that ends before is run to its end, one that ends later passes and is named "
    "with the minutes",
    "frequency: the loss of a whole genset of several units at once is a separate, harder case: it is shown and "
    "decides nothing",
)


def emt_flags(m, limits, f0=F0, scr_pcc=math.nan, gfl_share=math.nan, island_scr=math.nan,
              gfm_share=math.nan) -> list:
    """Why a screened event should go to an EMT or RMS study (plan I6): a
    nadir margin below ``EMT_NADIR_MARGIN`` of the transition limit's
    allowed deviation, GFM saturation, SCR < 3 at the PCC with a large GFL
    share, a high GFM share in a weak island. An island strength that is not a
    number, beside such a GFM share, is named as not calculated (E2-13); other
    NaN inputs are not judged."""
    flags = []
    if m.collapse is not None:
        flags.append(f"{COLLAPSE} at {m.collapse:.3f} s")
    else:
        tr = limits["transition"]
        f = f0 + m.nadir_hz
        margin = ((f - tr["f_min_hz"]) / (f0 - tr["f_min_hz"]) if m.nadir_hz < 0
                  else (tr["f_max_hz"] - f) / (tr["f_max_hz"] - f0))
        if margin < EMT_NADIR_MARGIN - 1e-9:
            flags.append(f"nadir margin {margin:.0%} of the allowed deviation, below {EMT_NADIR_MARGIN:.0%}")
    if m.saturated:
        flags.append("grid-forming units saturate in the event: " + ", ".join(sorted(m.saturated)))
    if scr_pcc < EMT_SCR and gfl_share > EMT_GFL_SHARE:
        flags.append(f"SCR {scr_pcc:.2f} at the PCC with {gfl_share:.0%} grid-following")
    if island_scr < EMT_SCR and gfm_share > EMT_GFM_SHARE:
        flags.append(f"island SCR {island_scr:.2f} with {gfm_share:.0%} grid-forming")
    if math.isnan(island_scr) and gfm_share > EMT_GFM_SHARE:
        flags.append(f"island SCR not calculated, with {gfm_share:.0%} grid-forming")
    return flags


# ── the campus: its equipment, the EMT inputs and the hour sweeps ───────────

def equipment(campus, f0=F0):
    """The island's frequency-sensitive equipment for ``judge``: each UPS's
    input window, f0 ± ``f_window_hz``, and each load's ``f_trip_hz`` (an
    under-frequency trip below f0, an over-frequency trip above it)."""
    out = []
    for uid, b in sorted(campus.island["units"].items()):
        v = b["values"]
        if b["kind"] == "ups":
            out.append((f"UPS window {uid}", f0 - v["f_window_hz"], f0 + v["f_window_hz"]))
        elif b["kind"] == "load" and "f_trip_hz" in v:
            f = v["f_trip_hz"]
            out.append((f"{uid} trip", f, math.nan) if f < f0 else (f"{uid} trip", math.nan, f))
    return out


def emt_inputs(campus, rows):
    """The inputs of ``emt_flags`` at one hour: the PCC's SCR on the
    grid-following MVA, the grid-following and grid-forming shares of the
    online source MVA, and the island's SCR (I5's minimum fault level at the
    weakest converter bus over the converter MVA). The online sources are
    those built in the hour's period (``status`` 1), running or not: a
    genset with island data starts on islanding."""
    refuse_built(campus)
    from gridspine.schema.island import CONVERTER_KINDS, GFM_CONTROLS
    from gridspine.static.island_sc import island_fault_levels

    status = rows.set_index("unit_id")["status"]
    s = {"gfl": 0.0, "gfm": 0.0, "gen": 0.0}
    sources, conv_buses = set(), set()
    for uid, u in campus.units.iterrows():
        if u["kind"] not in (*CONVERTER_KINDS, "genset"):
            continue
        block = campus.island["units"].get(uid)
        if int(status.get(uid, 0)) != 1:              # not built in the period
            continue
        sources.add(uid)
        if u["kind"] == "genset":
            s["gen"] += float(u["s_mva"])
            continue
        conv_buses.add(u["bus"])
        s["gfm" if block and block.get("control") in GFM_CONTROLS else "gfl"] += float(u["s_mva"])
    total = sum(s.values())
    conv = s["gfl"] + s["gfm"]
    sk_min = float(campus.net.ext_grid["s_sc_min_mva"].iloc[0])
    island_scr = math.nan
    if conv and sources:
        levels = island_fault_levels(campus, online=sources).set_index("bus")
        vn = dict(zip(campus.net.bus["name"].astype(str), campus.net.bus["vn_kv"]))
        # np.min keeps the NaN of a minimum that is not calculated; min() may drop it
        island_scr = float(np.min([math.sqrt(3.0) * vn[b] * float(levels.at[b, "ikss_min_ka"])
                                   for b in conv_buses])) / conv
    return {"scr_pcc": sk_min / s["gfl"] if s["gfl"] else math.inf,
            "gfl_share": s["gfl"] / total if total else 0.0,
            "island_scr": island_scr,
            "gfm_share": s["gfm"] / total if total else 0.0}


def _limits(campus, unclear=None):
    """The frequency limits and the requirements. ``unclear`` (``two_values``) marks the limits that have
    two values; a RoCoF window with two leaves the RoCoF limit without a figure to judge."""
    req = campus.island["requirements"]
    if req is None:
        from gridspine.schema.contracts import ContractError
        raise ContractError("the frequency check needs the campus island requirements (campus.island)")
    limits = {k: v["values"] for k, v in req["frequency_limits"].items()}
    marked = {tuple(path.split(".")[1:]): t for path, t in (unclear or {}).items() if "." in path}
    if "rocof_window_ms" in (unclear or {}):
        marked.setdefault(("transition", "rocof_hz_per_s"), unclear["rocof_window_ms"])
    return ({**limits, TWO_VALUES: marked} if marked else limits), req


def _hour_rows(campus, hourly, period, hour):
    """The hour's rows for ``campus`` in its period (``switches.standing``)."""
    sel = hourly[(hourly["period"] == period) & (hourly["hour"] == hour)]
    return standing(campus, sel[["unit_id", "p_mw", "status"]].reset_index(drop=True))


def built(rows):
    """The units that exist in the hour's period (``status`` 1 in the campus
    hourly table): the island holds these and no others."""
    return {str(u) for u, st in zip(rows["unit_id"], rows["status"]) if int(st) == 1}


#: A genset delivers power in an hour from this share of one of its units'
#: rating up: a solved dispatch's zero is not exactly 0.
RUNNING_MIN_PU = 1e-3


def _unit_size(campus, uid):
    """``(MW of one unit of genset uid, how many it has)``: its ``unit_mw``,
    the last unit the smaller one where the rating is no multiple of it;
    its rating and 1 where no size is stated."""
    rating = float(campus.units.at[uid, "p_mw"])
    unit = campus.island["units"][uid]["values"].get("unit_mw", math.nan)
    return (unit, _fewest(rating, unit)) if 0 < unit < rating else (rating, 1)


def _size_stated(campus, uid):
    return campus.island["units"][uid]["values"].get("unit_mw", 0.0) > 0


def _fewest(p_mw, unit_mw):
    """The fewest units of ``unit_mw`` that carry ``p_mw``, at least one;
    ``RUNNING_MIN_PU`` of a unit is left out as rounding. Taking the fewest is
    the safe side for the running rating and for the power one unit loses
    only while a genset may go down to 0 MW in the solve: look again if a
    minimum load binds there."""
    return max(1, math.ceil(p_mw / unit_mw - RUNNING_MIN_PU))


def cold_gensets(campus, rows, unit_rows=None):
    """The gensets with island data that are not running at the hour (owner,
    2026-12-22, GRID-DIESEL-RUNNING-1). A genset runs when I3a's ``online``
    marks it as always running (1), or when it is built and delivers more
    than ``RUNNING_MIN_PU`` of one unit's rating (``_unit_size``). An ``online`` strictly between 0
    and 1 is a share under linearised unit commitment: it runs from 0.5,
    whatever it delivers (committed off, 0, it delivers nothing)."""
    online = {}
    if unit_rows is not None:
        online = {r["unit_id"]: r["online"] for _, r in unit_rows.iterrows() if r["online"] == r["online"]}
    hour = rows.set_index("unit_id")
    out = set()
    for uid, b in campus.island["units"].items():
        if b["kind"] != "genset":
            continue
        share = online.get(uid, 0.0)
        running = (share >= 0.5 if share > 0.0
                   else int(hour.at[uid, "status"]) == 1
                   and float(hour.at[uid, "p_mw"]) > RUNNING_MIN_PU * _unit_size(campus, uid)[0])
        if not running:
            out.add(uid)
    return out


def _battery_words(trace):
    """The batteries that ran out in the event, as text, and which moment of
    the hour their energy is counted at."""
    words = [f"battery {name} {'is' if t <= 0.0 else 'runs'} {state}" + ("" if t <= 0.0 else f" after {t:.0f} s")
             for name, (t, state) in sorted(trace.batteries.items())]
    return [*words, ENERGY_MOMENT] if words else []


def _judged(trace, m, limits, f0, eq):
    """``(ok, binding, worst)`` of an event: the limits (``judge``), then what
    its UPSs did (``ups_findings``). An event that broke nothing but has not
    settled, or whose UPS is open, is not checked: ``ok`` None."""
    v = judge(m, limits, f0, eq)
    fails, open_ = ups_findings(trace)
    if fails:
        return False, "; ".join([*([v.binding] if failed(v.ok) else []), *fails, *_battery_words(trace)]), v.worst
    open_ += [f"battery {name}: its stored energy is not known" for name, (out, room) in sorted(trace.left.items())
              if out != out or room != room]
    if trace.open:
        open_.append(trace.open)
    if not trace.settled and not open_:
        open_ = [f"the frequency is not steady after {trace.t[-1]:g} s"]
    if not failed(v.ok) and open_:
        unclear = [v.binding] if v.ok is None else []         # a limit with two values stays said beside it
        return None, f"{NOT_CHECKED}: {'; '.join([*open_, *unclear])}", v.worst
    return v.ok, v.binding if not failed(v.ok) else "; ".join([v.binding, *_battery_words(trace)]), v.worst


def _event_row(key, event, dp_mw, trace, limits, window_ms, eq, f0, emt=None, **extra):
    m = metrics(trace, window_ms)
    ok, binding, worst = _judged(trace, m, limits, f0, eq)
    flags = emt_flags(m, limits, f0, **(emt or {}))
    return {**key, "event": event, **extra, "dp_mw": dp_mw, "rocof0_hz_per_s": m.rocof0_hz_per_s,
            "rocof_window_hz_per_s": m.rocof_window_hz_per_s, "nadir_hz": m.nadir_hz, "t_nadir_s": m.t_nadir_s,
            "df_qss_hz": m.df_qss_hz, "t_return_s": m.t_return_s, "saturated": ", ".join(sorted(m.saturated)),
            "collapse_s": m.collapse, "trip_s": m.trip[0] if m.trip else None, "ok": ok, "binding": binding,
            "worst": worst, "emt": "; ".join(flags), "must_last_s": trace.must_last_s,
            "lasts_min": trace.lasts_min, "note": trace.note}


#: The fixed columns of the sweep and the study tables (plan I6c): a table
#: carries every column whatever events ran, empty where one does not apply.
_METRIC_COLUMNS = ("dp_mw", "rocof0_hz_per_s", "rocof_window_hz_per_s", "nadir_hz", "t_nadir_s", "df_qss_hz",
                   "t_return_s", "saturated", "collapse_s", "trip_s", "ok", "binding", "worst", "emt", "must_last_s",
                   "lasts_min", "note")
E1_HOURLY_COLUMNS = ("period", "hour", "scenario", "event", "direction", "dp_source", "ups_drops", *_METRIC_COLUMNS)
#: ``unit``: the source whose trip decides E3, ``trips``: how much of a genset
#: (``UnitTrip``), ``tried``: how the other sources' trips ended (``tried_words``);
#: ``i_max_pu``: a Q8 rerun; ``block``, ``t_block_s``: an E4 block, of the
#: ``blocks`` the hour's critical load takes.
EVENT_COLUMNS = ("period", "hour", "scenario", "event", "dp_source", "unit", "trips", "tried", "i_max_pu", "block", "blocks", "t_block_s",
                 "pickup_complete",
                 *_METRIC_COLUMNS)
LOSSES_COLUMNS = ("period", "hour", "i4_viable", "i4_reason", "dp_ac_mw", "import_lossless_mw", "losses_mw")
#: ``kind`` ``ups``: E4's Q1 check (``it_mw``, ``autonomy_s``, ``needed_s``,
#: ``rating_mw``, the pickup); ``gfm``: the energy a GFM gives until the gensets join
#: (``energy_mwh``, ``join_s``, ``until_s``). ``ok`` is empty where there is
#: no e(t−1) to judge.
BRIDGE_COLUMNS = ("period", "hour", "scenario", "unit", "kind", "e_mwh", "ok", "it_mw", "autonomy_s", "needed_s",
                  "pickup_complete", "ready_s", "dropped", "energy_mwh", "join_s", "until_s", "rating_mw", "note",
                  "needed_for")
#: What sets the time a UPS has to last in E4 (``needed_for``).
NEEDED_STATED, NEEDED_START = "the stated bridge time", "the start of the gensets and the pickup"
#: What would help at an open-tie hour that fails: ``units`` of the genset
#: ``unit`` running, ``p_mw`` in all (``units`` empty where its unit size is
#: not stated: the whole genset), or empty with the reason in ``note``
#: (``_keep_running``).
KEEP_COLUMNS = ("period", "hour", "unit", "units", "p_mw", "note")
KEEP_HELPS = "kept running, this check passes in this hour"
KEEP_RUNNING_ALREADY = "; {} of them run already"
KEEP_NO_MINIMUM = "; no minimum load is stated, so it was tried at 0 MW"
KEEP_NONE = "no single genset kept running is enough, whatever the number of its units"
KEEP_NOT_JUDGED = ("not judged whether a genset kept running would help: the island settings and the campus file hold "
                   "different values for a requirement")
KEEP_NO_IDLE = "every unit of every genset already runs in this hour"
KEEP_NO_GENSET = "there is no genset to keep running"
PLANNED_COLUMNS = ("period", "hour", "scenario", "import_mw", "feasible", "ramp_s", "shortfall_mw", "note")
UPS_COLUMNS = ("period", "hour", "scenario", "event", "ups", "drops", "first_drop_s", "energy_mwh", "e_mwh",
               "t_online_s", "autonomy_ok", "it_mw", "rating_mw", "note")


#: The ``binding`` of an E1 row at an hour whose solved PCC tie is open
#: (``campus_pcc.csv`` ``tie_open``): no import, so no islanding step; E1 is
#: not run and its ``ok`` is empty (None), and the hour's GFM bridge is not
#: judged. Never a pass, never a failure.
TIE_OPEN_NA = "not applicable: tie open"
#: The ``binding`` of E4 at an hour without critical load: nothing to pick up.
NO_CRITICAL_LOAD = "not applicable: no critical load"
#: What an E4 row's ``binding`` holds where the units left do not carry the
#: hour's critical load, before the reason.
NOT_CARRIED = "the units left do not carry the critical load"
NOT_APPLICABLE = (TIE_OPEN_NA, NO_CRITICAL_LOAD)
#: What E1 and the bridge read when every hour is tie-open.
TIE_OPEN_NOT_EVALUATED = "not evaluated (tie open in every hour)"


#: How the ``binding`` of an E2, E3 or E5 row starts at an open-tie hour whose
#: running units have no viable island flow: the hour fails (``ok`` False).
NOT_VIABLE = "the units running in this hour cannot form the island"
#: The same with the tie closed: E2, E3 and E5 have no start, so the hour is not judged.
NOT_VIABLE_CLOSED = "the island load flow does not hold"


def failed(ok) -> bool:
    """A judged row's ``ok`` read as a failure: True only for a real False
    (a bool, or ``False``/``0`` as a CSV gives it back). None, NaN or an
    empty cell (a row not judged: no e(t−1), the tie open) is never a
    failure, and never a pass (``passed``)."""
    return str(ok).strip().lower() in ("false", "0", "0.0")


def passed(ok) -> bool:
    """A judged row's ``ok`` read as a pass: True only for a real True."""
    return str(ok).strip().lower() in ("true", "1", "1.0")


def hold_back(table, periods, why, column="ok"):
    """``table`` with every pass of ``column`` in ``periods`` left open (None), and ``why`` in its ``binding`` when it
    has one: the network of these periods is not known (``branch_years.no_year``). A failure stays."""
    hit = table["period"].isin(periods) & table[column].map(passed)
    if not hit.any():
        return table
    out = table.astype({column: object})
    out.loc[hit, column] = None
    if "binding" in out:
        out = out.astype({"binding": object})
        out.loc[hit, "binding"] = f"{NOT_JUDGED}: {why}"
    return out


def hour_verdicts(study, plan, scenarios, tie_open):
    """What ``study`` says of the hours of ``plan``: ``({"events": hours,
    "energy": hours, "planned": hours}, {hour: why it is not judged})``. The
    first are the failing hours, by an event, by a battery or UPS that runs
    empty and by a planned islanding; the second those with a result that is
    neither a pass nor a failure, or without one. An hour can be in both. A
    Q8 rerun (``i_max_pu``) is a sensitivity and counts in neither. The rules
    are those of pypsa-gui's ``campus_island_verdict.judge``."""
    fails, open_ = {"events": set(), "energy": set(), "planned": set()}, {}
    ran, failed_events = {s: set() for s in scenarios}, set()
    reached, asked = {}, {}                                         # E4's blocks, per hour
    for r in study.events.to_dict("records"):
        hour = int(r["period"]), int(r["hour"])
        if r["i_max_pu"] is not None and not math.isnan(r["i_max_pu"]):
            continue
        ran.setdefault(r["scenario"], set()).add(hour)
        if r["event"] == "E4" and r["binding"] != NO_CRITICAL_LOAD and not str(r["binding"]).startswith(NOT_JUDGED):
            reached.setdefault(hour, set()).add(r["block"])
            asked[hour] = r["blocks"]
        if failed(r["ok"]) or failed(r["pickup_complete"]):     # a pickup that never settles fails its hour
            fails["events"].add(hour)
            failed_events.add((hour, r["scenario"], r["event"]))
        elif not passed(r["ok"]) and r["binding"] not in NOT_APPLICABLE:
            why = str(r["binding"])                             # a requirement with two values says so
            open_.setdefault(hour, f"{r['event']} {why}" if why.startswith(NOT_CHECKED) else
                             why if why.startswith(NOT_JUDGED) else f"{r['event']} has no result")
    fails["events"] |= {hour for hour, blocks in reached.items() if len(blocks) < asked[hour]}     # it stopped early
    for r in study.bridge.to_dict("records"):
        hour = int(r["period"]), int(r["hour"])
        if overloaded(_number(r["it_mw"]), _number(r["rating_mw"])):
            fails["events"].add(hour)
        if failed(r["pickup_complete"]):
            fails["events"].add(hour)
        elif not passed(r["ok"]) and math.isnan(_number(r["e_mwh"])):
            open_.setdefault(hour, f"the energy stored in {r['unit']} is not known")
        elif failed(r["ok"]):
            fails["energy"].add(hour)
        elif not passed(r["ok"]):
            open_.setdefault(hour, f"the stored energy of {r['unit']} has no result")
        elif _number(r["until_s"]) < _number(r["join_s"]) - 1e-6 and (hour, r["scenario"], "E1") not in failed_events:
            open_.setdefault(hour, "the simulated time ends before the gensets have joined")
    for r in study.ups.to_dict("records"):
        hour = int(r["period"]), int(r["hour"])
        if (hour, r["scenario"], r["event"]) in failed_events or passed(r["autonomy_ok"]):
            continue                                            # the failed event says why
        energy, stored = _number(r["energy_mwh"]), _number(r["e_mwh"])
        if math.isnan(energy + stored):
            open_.setdefault(hour, f"the energy stored in {r['ups']} is not known")
        elif not failed(r["autonomy_ok"]):                      # a load step with two values
            open_.setdefault(hour, f"what {r['ups']} did has no result")
        elif energy > stored + 1e-12:
            fails["energy"].add(hour)
        else:
            open_.setdefault(hour, f"{r['ups']} is still on battery at the end of the simulated time")
    for r in study.planned.to_dict("records"):
        hour = int(r["period"]), int(r["hour"])
        ran.setdefault("planned", set()).add(hour)
        if failed(r["feasible"]):
            fails["planned"].add(hour)
        elif not passed(r["feasible"]):
            open_.setdefault(hour, "planned islanding has no result")
    for r in study.losses.to_dict("records"):
        hour = int(r["period"]), int(r["hour"])
        if not passed(r["i4_viable"]):
            if hour in tie_open:                                # the site is that island
                fails["events"].add(hour)
            else:
                open_[hour] = f"{NOT_VIABLE_CLOSED}: {r['i4_reason']}"
    for scenario in scenarios:
        for hour in set(plan) - ran.get(scenario, set()):
            open_.setdefault(hour, f"the scenario {scenario} has no result")
    return fails, open_


def _number(x) -> float:
    return math.nan if x is None else float(x)


def _not_applicable(key, event, columns, why=TIE_OPEN_NA, **extra):
    """An event row not run, because the tie is open or ``why`` says: every
    metric empty, ``ok`` None, ``binding`` the reason."""
    return {**dict.fromkeys(columns), **key, "event": event, **extra, "ok": None, "binding": why}


def _unjudged(row, why):
    """``row`` not judged because of ``why`` (a requirement with two values that shapes the event itself);
    as it is when ``why`` is empty."""
    return {**row, "ok": None, "binding": why, "worst": None} if why else row


def _without_flow(row, reason, verdict="ok"):
    """``row`` of an event run on the lossless import, because the island load
    flow does not hold with the tie closed (``reason``): the losses and the
    dispatch it starts from are not known, so a pass (``row[verdict]``) is not
    judged: None, and ``binding``, else ``note``, says why. A failure keeps
    its limit and its figures, and ``note`` says what they rest on."""
    why = f"{NOT_VIABLE_CLOSED}: {reason}"
    if passed(row[verdict]):
        row[verdict] = None
        row["binding" if "binding" in row else "note"] = f"{NOT_CHECKED}: {why}"
    elif failed(row[verdict]):
        row["note"] = "; ".join(filter(None, [row.get("note"), f"on the import without losses, as {why}"]))
    return row


#: What the name of a running genset's units that stand still ends in (``_at_opening``).
STANDING = " (units standing still)"


def _at_opening(campus, rows, units, cold):
    """``units`` at the moment the grid opens: a running genset counts only
    its running units (``_running_shares``); its others stand still and join
    on the clock of a cold genset, as a ``Unit`` of their own (``STANDING``).
    A genset without a stated unit size stays whole."""
    shares = _running_shares(campus, rows, cold)
    out = []
    for u in units:
        share = shares.get(u.name, 1.0)
        if share < 1.0:
            out += [_scaled(u, share), dataclasses.replace(_scaled(u, 1.0 - share), name=u.name + STANDING, p0=0.0,
                                                           join_s=u.ready_s)]
        else:
            out.append(u)
    return out


def _on_schedule(units, dp):
    """``units`` for an opening that loses ``dp`` MW: a battery that is full
    at the hour's end while it charges in the hour, or empty while it
    discharges, keeps its scheduled power where stopping would offset the
    loss. The room it has is the hour's lower end (E3-02), and an outage can
    start before that: then nothing stops on its own to help the island."""
    out = []
    for u in units:
        if dp > 0.0 > u.p0 and u.e_in <= 0.0:
            u = dataclasses.replace(u, p_min=max(u.p_min, u.p0), e_in=math.inf)
        elif dp < 0.0 < u.p0 and u.e_out <= 0.0:
            u = dataclasses.replace(u, p_max=u.p0, e_out=math.inf)
        out.append(u)
    return out


def _emt_running(campus, rows, cold):
    """``emt_inputs`` on the running units alone."""
    return emt_inputs(_running_campus(campus, _running_shares(campus, rows, cold)), rows[~rows["unit_id"].isin(cold)])


def _sweep_units(campus, rows, urows):
    """``e1_every_hour``'s units at one hour: the built ones as the grid
    opens (``_at_opening``), the cold gensets on their clock, a UPS that
    transfers left out; the rest on the plan's values (no I3a IT load), a
    battery at its energy of the hour. One that cannot run out within the
    hour, whatever power it gives or takes, has no limit, so hours that differ
    only in its energy are one run."""
    cold = cold_gensets(campus, rows, urows)
    units = [u for u in units_from_campus(campus, rows, online=built(rows), cold=cold)
             if not (u.model == "ups" and u.ups["transfers"])]
    return _at_opening(campus, rows, [_ample(u) for u in _with_energy(campus, units, urows)], cold)


def _ample(u):
    """``u`` without the energy limits it cannot reach within the hour at the
    largest power it can give or take."""
    most = max(abs(u.hi), abs(u.lo), u.p_n) * HOUR_S / 3600.0
    return dataclasses.replace(u, e_out=math.inf if u.e_out > most else u.e_out, e_in=math.inf if u.e_in > most else u.e_in)


def e1_every_hour(campus, hourly, island_hourly, island_unit_hourly=None, scenario="seamless",
                  dt=5e-3, t_end=10.0, f0=F0, tie_open=(), unclear=None):
    """E1 at every hour (plan I6b): the PCC opens on I3a's lossless 0⁺ steps,
    ``dp_up_mw`` (an import lost, under-frequency) and ``dp_down_mw`` (an
    export lost, over-frequency), each run where it is above 0, on the
    units at the hour (``_at_opening``); the gensets, and the units of one,
    that are not running start and join on their clock. A UPS that transfers is left out: I3a's steps already net its
    transfer (the walk-in runs in the events,
    ``campus_frequency_study``); one that stays on line is kept, so a
    drop-out from its window is seen (``ups_drops``).
    Fast enough for every hour at the default 5 ms step; identical hours are
    run once. Returns one row per (period, hour, direction). At an hour in
    ``tie_open`` (``(period, hour)`` pairs whose solved tie is open) there
    is no islanding: each step is written ``TIE_OPEN_NA`` with ``ok`` None,
    not run. ``unclear``: the requirements with two values (``two_values``)."""
    refuse_built(campus, all_periods=True)
    import pandas as pd

    from gridspine.schema.island import validate_island_hourly, validate_island_unit_hourly

    limits, req = _limits(campus, unclear)
    window, eq = req["values"]["rocof_window_ms"], equipment(campus, f0)
    floor = trip_floor(limits, eq, f0)
    ih = validate_island_hourly(island_hourly)
    ih = ih[ih["scenario"] == scenario]
    iu = validate_island_unit_hourly(island_unit_hourly) if island_unit_hourly is not None else None
    out, cache = [], {}
    for _, r in ih.sort_values(["period", "hour"]).iterrows():
        period, hour = int(r["period"]), int(r["hour"])
        steps = [(direction, dp) for direction, dp in (("import", r["dp_up_mw"]), ("export", -r["dp_down_mw"]))
                 if abs(dp) > 1e-9 and (direction == "import") == (dp > 0)]
        if not steps:
            continue                     # nothing crosses the PCC: no event, and no units to build
        key = {"period": period, "hour": hour, "scenario": scenario}
        if (period, hour) in tie_open:
            out += [_not_applicable(key, "E1", E1_HOURLY_COLUMNS, direction=direction, dp_mw=dp,
                                    dp_source="I3a lossless") for direction, dp in steps]
            continue
        here = at_period(campus, period)
        rows = _hour_rows(here, hourly, period, hour)
        urows = iu[(iu["period"] == period) & (iu["hour"] == hour)] if iu is not None else None
        at_hour = _sweep_units(here, rows, urows)
        for direction, dp in steps:
            units = _on_schedule(at_hour, dp)
            ck = (repr(units), round(dp, 9), floor)
            if ck not in cache:
                cache[ck] = settled_run(units, lambda t, h, dp=dp, us=units: simulate(
                    us, step(dp), t_end=t, dt=h, f0=f0, floor=floor), t_end, dt)
            drops = sorted(n for n, rec in cache[ck].ups.items() if rec.drops)
            out.append(_event_row(key, "E1", dp, cache[ck], limits, window, eq, f0, direction=direction,
                                  dp_source="I3a lossless", ups_drops=", ".join(drops)))
    return pd.DataFrame(out, columns=list(E1_HOURLY_COLUMNS))


@dataclasses.dataclass
class FrequencyStudy:
    """``campus_frequency_study``'s tables. ``events``: one row per event
    run (E1 on I4's ΔP_AC, E2, E3, E5, each E4 block, the E6 opening, and
    the Q8 reruns with their ``i_max_pu``); ``losses``: ΔP_AC against the
    lossless import; ``bridge``: E4's Q1 check per UPS and, under
    ``seamless``, each GFM's energy until the gensets join; ``planned``:
    E6's ramp; ``ups``: what each UPS did in each event; ``keep_running``:
    per failing open-tie hour, the genset that would help (``KEEP_COLUMNS``);
    ``whole_genset``: E3 with every unit of a genset lost at once, which
    decides nothing (``_genset_set_trip``); ``unit_trips``: E3 of every source
    (``unit_trips``), of which the worst is the row in ``events``."""
    events: object
    losses: object
    bridge: object
    planned: object
    ups: object
    keep_running: object
    whole_genset: object
    unit_trips: object
    label: str = LABEL


def _gfm_bridge(key, units, trace):
    """Under ``seamless``, the energy each GFM gives from the islanding until
    the cold gensets have joined (plan I6, E1), against its e(t−1) where
    I3a gives it, as the run itself counted it: one that ran empty before the
    join fails. A trace shorter than the join is counted to its end and says
    so."""
    joins = [u.join_s for u in units if u.model == "genset" and u.join_s > 0]
    if not joins:
        return []
    t_join = max(joins)
    sel = trace.t <= t_join + 1e-12
    out = []
    for u in units:
        if u.model not in ("gfm_droop", "gfm_vsm"):
            continue
        p = u.p0 + trace.dp[u.name][sel]
        e = float(np.sum(0.5 * (p[1:] + p[:-1]) * np.diff(trace.t[sel]))) / 3600.0
        e0 = u.e_out if u.e_out != math.inf else math.nan
        ran_out = trace.batteries.get(u.name, (math.inf, ""))
        held = e <= e0 and not (ran_out[1] == "empty" and ran_out[0] <= t_join)
        out.append({**key, "unit": u.name, "kind": "gfm", "until_s": min(t_join, float(trace.t[-1])),
                    "join_s": t_join, "energy_mwh": e, "e_mwh": e0, "ok": bool(held) if e0 == e0 else None})
    return out


def _hour_units(campus, hourly, iu, period, hour):
    """``(rows, unit_rows, units, soc)`` of one hour as the study runs it:
    the built units, the cold gensets, I3a's e(t−1) and UPS IT load."""
    rows = _hour_rows(campus, hourly, period, hour)
    urows = iu[(iu["period"] == period) & (iu["hour"] == hour)] if iu is not None else None
    units, soc = _units_at(campus, rows, urows, cold_gensets(campus, rows, urows))
    return rows, urows, units, soc


def _units_at(campus, rows, urows, cold):
    """``(units, soc)`` of ``_hour_units`` with the ``cold`` gensets given."""
    soc, ups = {}, {}
    if urows is not None:
        for _, r in urows.iterrows():
            if r["soc_start_mwh"] == r["soc_start_mwh"]:
                soc[r["unit_id"]] = r["soc_start_mwh"]
            if r["p_ups_it_mw"] == r["p_ups_it_mw"]:
                ups[r["unit_id"]] = {"it_mw": r["p_ups_it_mw"]}
                if r["energy_out_mwh"] == r["energy_out_mwh"] or r["unit_id"] not in soc:
                    ups[r["unit_id"]]["e_mwh"] = r["energy_out_mwh"]    # NaN: the results do not say
    units = units_from_campus(campus, rows, online=built(rows), cold=cold, soc=soc)
    units = [dataclasses.replace(u, ups={**u.ups, **ups[u.name]}) if u.name in ups else u for u in units]
    return _with_energy(campus, units, urows), soc


def _island_units(units, i4):
    """``units`` at I4's island dispatch, its gensets joined: the start of
    E2, E3 and E5 (``_island_start`` gives the units of the hour)."""
    p_isl = i4.units.set_index("unit_id")["p_mw"]
    return [dataclasses.replace(u, p0=float(p_isl[u.name]), join_s=0.0) if u.model != "ups" else u for u in units]


def _share_of(campus, uid, n):
    """The share of genset ``uid`` that ``n`` of its units are."""
    unit, count = _unit_size(campus, uid)
    return 1.0 if n >= count else n * unit / float(campus.units.at[uid, "p_mw"])


def _running_share(campus, uid, p_mw):
    """The share of genset ``uid`` that runs at ``p_mw``: the fewest of its
    units that carry it (``_fewest``), at most all."""
    return _share_of(campus, uid, _fewest(p_mw, _unit_size(campus, uid)[0]))


def _running_shares(campus, rows, cold):
    """``{genset: _running_share}`` of the gensets that run at the hour."""
    p = dict(zip(rows["unit_id"], rows["p_mw"].astype(float)))
    return {uid: _running_share(campus, uid, p[uid]) for uid, b in campus.island["units"].items()
            if b["kind"] == "genset" and uid not in cold}


def _island_start(campus, rows, units, cold, tie_open, shares=None):
    """``(I4's island flow, the units E2, E3 and E5 start from)``, the units
    empty where the flow is not viable. With the tie closed: every built
    unit, the ``cold`` gensets joined. With the tie open: the ``cold``
    gensets are out (owner, OFFGRID-DIESEL-1) and one of several units
    counts only those that run (``shares``, default ``_running_shares``),
    in the island flow too."""
    from gridspine.static.island_flow import island_flow

    online = built(rows) - set(cold) if tie_open else built(rows)
    units = [u for u in units if u.name in online]
    if tie_open:
        shares = _running_shares(campus, rows, cold) if shares is None else shares
        campus = _running_campus(campus, shares)
        units = [_scaled(u, shares[u.name]) if shares.get(u.name, 1.0) < 1.0 else u for u in units]
    i4 = island_flow(campus, rows, online=online,
                     p_limits={u.name: (u.lo, u.hi) for u in units if u.e_out <= 0.0 or u.e_in <= 0.0})
    return i4, _island_units(units, i4) if i4.viable else []


def _running_campus(campus, shares):
    """``campus`` with each genset at the rating and MVA of its running units,
    and with their neutral resistors only: ``r_n_ohm`` is that of the whole
    genset, one resistor per unit in parallel, so fewer units leave a higher
    resistance and a smaller earth-fault current."""
    if all(f >= 1.0 for f in shares.values()):
        return campus
    table = campus.units.copy()
    for uid, f in shares.items():
        table.loc[uid, ["p_mw", "s_mva"]] = table.loc[uid, ["p_mw", "s_mva"]].astype(float) * f
    blocks = dict(campus.island["units"])
    for uid, f in shares.items():
        if "r_n_ohm" in blocks[uid]["values"] and f < 1.0:
            values = blocks[uid]["values"]
            blocks[uid] = {**blocks[uid], "values": {**values, "r_n_ohm": values["r_n_ohm"] / f}}
    return dataclasses.replace(campus, units=table, island={**campus.island, "units": blocks})


def _pv_mw(campus, p):
    """The PV output of ``p``, ``{unit: MW}``."""
    return float(sum(mw for uid, mw in p.items() if campus.units.at[uid, "kind"] == "pv"))


def _start_events(c, key, campus, isl, i4, step_mw, emt, tie_open, amps):
    """E2, E3 and E5 on ``isl`` (``_island_start``): ``(rows, E2's Q8 rerun
    rows, [(event, trace)], the row of every source's trip)``; ``amps`` are the
    reruns' current limits."""
    limits, eq, kw, f0 = c["limits"], c["eq"], c["kw"], c["f0"]
    window = c["req"]["values"]["rocof_window_ms"]
    out, traces = [], []

    def add(event, dp, tr, **extra):
        out.append(_event_row(key, event, dp, tr, limits, window, eq, f0, emt, **extra))
        traces.append((event, tr))

    def run(event, us, dp):
        return settled_run(us, lambda t, h: event(us, dp, **{**kw, "t_end": t, "dt": h}), kw["t_end"], kw["dt"])

    def e2(us):
        return run(e2_load_step, us, step_mw)
    add("E2", step_mw, e2(isl))
    out[-1] = _unjudged(out[-1], c["step_unclear"])
    # E3: every source trips in turn and the worst outcome is the row (``trip_order``)
    tried = []
    for trip, names in unit_trips(isl, tie_open):
        tr = run(lambda us, dp, **k: simulate(us, step(dp), **k), _after_trip(isl, trip), trip.mw)
        row = _event_row(key, "E3", trip.mw, tr, limits, window, eq, f0, emt, unit=trip.name, trips=trip.trips)
        near = judge(metrics(tr, window), limits, f0, eq).closest
        tried.append((trip_order(row["ok"], near, trip.mw, trip.name), row, tr, len(names)))
    if tried:
        _, row, tr, _ = min(tried, key=lambda x: x[0])
        out.append({**row, "tried": tried_words([x[1] for x in tried], [x[3] for x in tried])})
        traces.append(("E3", tr))
    pv = _pv_mw(campus, i4.units.set_index("unit_id")["p_mw"])
    if pv > 1e-9:
        add("E5", pv, run(e5_pv_loss, isl, pv))
    reruns = [_unjudged(_event_row(key, "E2", step_mw, tr, limits, window, eq, f0, emt, i_max_pu=v), c["step_unclear"])
              for v, tr in i_max_sensitivity(isl, e2, amps)]
    return out, reruns, traces, [x[1] for x in tried]


def _genset_set_trip(c, key, isl, tie_open, emt):
    """The loss of a whole genset of several units at once, a common cause
    beside E3's single unit (owner, UNIT-TRIP-1): the genset that loses the
    most, ``[]`` where every genset is one unit. It decides nothing."""
    several = [u for u in isl if unit_out(u, tie_open).left is not None]
    if not several:
        return []
    limits, eq, kw = c["limits"], c["eq"], c["kw"]
    u = max(several, key=lambda u: (abs(u.p0), u.p_n))
    n = _fewest(u.p_n, u.unit_mw)
    tr = settled_run([x for x in isl if x is not u],
                     lambda t, h: e3_unit_trip(isl, u.name, **{**kw, "t_end": t, "dt": h}), kw["t_end"], kw["dt"])
    return [_event_row(key, "E3", u.p0, tr, limits, c["req"]["values"]["rocof_window_ms"],
                       eq, c["f0"], emt, unit=u.name, trips=f"whole genset trips, {n} units")]


def _min_load_mw(campus, uid, share):
    """``(MW, stated)``: the minimum load of the ``share`` of a genset that
    runs, 0 where none is stated."""
    p_min = campus.island["units"][uid]["values"].get("p_min_pu")
    return (0.0, False) if p_min is None else (float(p_min) * share * float(campus.units.at[uid, "p_mw"]), True)


def _make_room(campus, rows, running, uid, mw, shares):
    """``rows`` with genset ``uid`` at ``mw`` and the ``running`` units giving
    way by as much: the other gensets down to the minimum load of their
    running units (``shares``), then the
    batteries' discharge, then the rest down to 0; None where they cannot. A
    battery is never asked to charge (more): the hour's room in it is not
    known here."""
    p = dict(zip(rows["unit_id"], rows["p_mw"].astype(float)))
    order = {"genset": 0, "bess": 1}
    kinds = campus.units["kind"]
    left = mw - p[uid]
    p[uid] = mw
    for u in sorted((u for u in running if kinds[u] not in ("load", "ups")),
                    key=lambda u: (order.get(kinds[u], 2), u)):
        floor = _min_load_mw(campus, u, shares[u])[0] if kinds[u] == "genset" and u in campus.island["units"] else 0.0
        give = min(left, max(0.0, p[u] - floor))
        p[u] -= give
        left -= give
    return rows.assign(p_mw=rows["unit_id"].map(p)) if left <= 1e-9 else None


def _keep_options(campus, rows, cold):
    """The gensets with idle units at the hour, ``[(units more, MW, genset,
    units that run then)]``, the fewest units more first, then the least MW:
    the minimum load of the units that run then, or the dispatch if larger."""
    p = dict(zip(rows["unit_id"], rows["p_mw"].astype(float)))
    out = []
    for g in built(rows) & {uid for uid, b in campus.island["units"].items() if b["kind"] == "genset"}:
        size, count = _unit_size(campus, g)
        run = 0 if g in cold else min(count, _fewest(p[g], size))
        for n in range(run + 1, count + 1):
            out.append((n - run, max(p[g], _min_load_mw(campus, g, _share_of(campus, g, n))[0]), g, n))
    return sorted(out)


def _keep_running(c, key, rows, urows, cold, step_mw):
    """What would help at a failing open-tie hour (``KEEP_COLUMNS``): the
    first of ``_keep_options`` with which E2, E3 and E5 all pass (E2's Q8
    reruns are a sensitivity and decide nothing), the running units giving way (``_make_room``) and the island
    flow solved again. It speaks of these checks only."""
    campus = c["campus"]
    at = {"period": key["period"], "hour": key["hour"], "unit": None, "units": math.nan, "p_mw": math.nan}
    running = _running_shares(campus, rows, cold)
    options = _keep_options(campus, rows, cold)
    if not options:
        gensets = {u for u, b in campus.island["units"].items() if b["kind"] == "genset"}
        return {**at, "note": KEEP_NO_IDLE if gensets & built(rows) else KEEP_NO_GENSET}
    unsure = False                                   # a trial breaks nothing but is not judged in full
    for more, mw, g, n in options:
        shares = {**running, g: _share_of(campus, g, n)}
        trial = _make_room(campus, rows, built(rows) - set(cold), g, mw, shares)
        if trial is None:
            continue
        rest = set(cold) - {g}
        units, _ = _units_at(campus, trial, urows, rest)
        i4, isl = _island_start(campus, trial, units, rest, True, shares)
        if not isl:
            continue
        p_g = next(u.p0 for u in isl if u.name == g)
        p_min, stated = _min_load_mw(campus, g, shares[g])
        size, count = _unit_size(campus, g)
        if p_g < p_min - RUNNING_MIN_PU * size:
            continue                                 # the island flow pushes it below its minimum load
        base, _, _, _ = _start_events(c, key, campus, isl, i4, step_mw, None, True, ())
        if all(passed(r["ok"]) for r in base):
            return {**at, "unit": g, "units": n if _size_stated(campus, g) else math.nan, "p_mw": mw,
                    "note": KEEP_HELPS + (KEEP_RUNNING_ALREADY.format(n - more) if n > more else "")
                    + ("" if stated else KEEP_NO_MINIMUM)}
        unsure = unsure or not any(failed(r["ok"]) for r in base)
    return {**at, "note": KEEP_NOT_JUDGED if unsure else KEEP_NONE}


def _ride_through(campus, req, units, urows) -> list:
    """The grid-forming ``ride_through_storage`` units with energy at e(t−1)."""
    if urows is None:
        return []
    soc = dict(zip(urows["unit_id"], urows["soc_start_mwh"]))
    return [u for u in units if u.model in ("gfm_droop", "gfm_vsm") and u.name in (req["ride_through_storage"] or ())
            and soc.get(u.name, 0.0) > ENERGY_TOL * float(campus.units.at[u.name, "e_mwh"])]


def _ride_rows(ih) -> dict:
    """``{(period, hour): e4_ups_bridged's load and energies}`` of I3a's
    hourly table; without one E4 picks up the whole list of blocks."""
    if ih is None:
        return {}
    return {(int(r["period"]), int(r["hour"])): {"load": float(r["critical_load_mw"]),
                                                 "shortfall_mw": float(r["shortfall_mw"]),
                                                 "shortfall_mwh": float(r["shortfall_mwh"]),
                                                 "ride_through_mwh": float(r["ride_through_mwh"])}
            for _, r in ih[ih["scenario"] == "ups_bridged"].iterrows()}


def _study_context(campus, hourly, iu, load_step_mw, dt, t_end, f0, tie_open=frozenset(), rerun_hours=None,
                   unclear=None, ih=None):
    """What every island hour of ``campus_frequency_study`` shares; built
    once per worker (``parallel.ordered_map``)."""
    limits, req = _limits(campus, unclear)
    eq = equipment(campus, f0)
    floor = trip_floor(limits, eq, f0)               # beyond it every event is a trip, not a number
    return {"campus": campus, "hourly": hourly, "iu": iu, "load_step_mw": load_step_mw, "f0": f0,
            "limits": limits, "req": req, "eq": eq,
            "kw": {"t_end": t_end, "dt": dt, "f0": f0, "floor": floor},
            "tie_open": frozenset(tie_open), "rerun_hours": rerun_hours,
            "ride": _ride_rows(ih),
            "pickup_unclear": "; ".join(str((unclear or {})[f]) for f in _PICKUP_REQUIREMENTS if f in (unclear or {})),
            "ride_unclear": "; ".join(str((unclear or {})[f]) for f in _RIDE_REQUIREMENTS if f in (unclear or {})),
            "step_unclear": str(unclear["pickup_blocks"]) if load_step_mw is None and "pickup_blocks" in (unclear or {})
            else "",
            "e4_cache": {}}                       # hours with the same units and load share E4's blocks


#: The two requirements a plan's reserve is entered in, by the app's own names (``islandWords.ts``).
RESERVE_FIELDS = {"island_loss_mw": "Losses of the island (MW)", "battery_reserve_s": "Battery must last after an outage (s)"}


def reserve_fix(field, value) -> str:
    return f"enter {value:g} in “{RESERVE_FIELDS[field]}” in Assets & sizing, then solve again"


def _apart(a, b) -> tuple:
    """``a`` and ``b`` as text with at least three digits, and as many more as tell them apart."""
    digits = next((d for d in range(3, 12) if f"{a:.{d}g}" != f"{b:.{d}g}"), 12)
    return f"{a:.{digits}g}", f"{b:.{digits}g}"


HOURS_NAMED = 5


def _named_hours(hours) -> str:
    """The first ``HOURS_NAMED`` of ``[(period, hour)]``, by period, and how many more there are."""
    shown = {}
    for period, hour in hours[:HOURS_NAMED]:
        shown.setdefault(period, []).append(str(hour))
    said = " and ".join(f"hour{'' if len(h) == 1 else 's'} {', '.join(h)} of {p}" for p, h in shown.items())
    return said + (f", and {len(hours) - HOURS_NAMED} more" if len(hours) > HOURS_NAMED else "")


def _enter(x) -> float:
    """``x`` rounded up to two figures, a value to enter that covers it."""
    step = 10.0 ** (math.floor(math.log10(x)) - 1)
    return float(f"{math.ceil(x / step - 1e-9) * step:.6g}")


def reserve_short(held, study) -> list:
    """What the check found the island to need beyond what its plan held
    (E3-10): ``[{what, needs, held, enter, text}]``. ``held`` is the plan's
    ``ISLAND_RESERVE_JSON``; None, a plan that held nothing and says so
    elsewhere, compares nothing. The losses are the largest of any hour, the
    time the longest of any event that settled, every source's trip among
    them (``unit_trips``); a plan without a grid-forming
    battery has no time to compare."""
    if held is None:
        return []
    short = []
    of = held["loss_mw"]
    for period, rows in study.losses[study.losses["losses_mw"].notna()].groupby("period"):
        worst = rows.loc[rows["losses_mw"].idxmax()]
        needs, had = float(worst["losses_mw"]), of.get(str(int(period)), of.get("None"))
        if had is None:
            short.append({"what": "island_loss_mw", "needs": needs, "held": None, "enter": None,
                          "text": f"what the plan held for the island's losses in {int(period)} is not recorded: solve again"})
            continue
        if needs > had + 1e-9:
            need, held_ = _apart(needs, had)
            short.append({"what": "island_loss_mw", "needs": needs, "held": had, "enter": _enter(needs),
                          "text": f"the island's losses reach {need} MW at hour {int(worst['hour'])} of {int(period)}, "
                                  f"the plan held {held_} MW: {reserve_fix('island_loss_mw', _enter(needs))}"})
    times = study.events[study.events["i_max_pu"].isna() & study.events["event"].isin(["E1", "E2", "E3", "E5"])]
    # E3's row is the worst trip; another source's can need longer
    needs = np.fmax(times["must_last_s"].astype(float).max(), study.unit_trips["must_last_s"].astype(float).max())
    had = held["seconds"]
    if had is not None and needs > had + 1e-9:
        need, held_ = _apart(needs, had)
        short.append({"what": "battery_reserve_s", "needs": float(needs), "held": had, "enter": float(math.ceil(needs)),
                      "text": f"a battery must last {need} s until the event settles or the gensets have started, "
                              f"the plan held {held_} s: {reserve_fix('battery_reserve_s', math.ceil(needs))}"})
    return short


def after_the_battery(campus, hourly, held) -> list:
    """What the plan's battery time (``held``) leaves open, as sentences: the
    hours where the gensets that run already or start by then, without the
    ``k`` largest units (N+k), do not carry the critical load and the losses,
    and a site where nothing takes a surplus away by itself."""
    if held is None or held["seconds"] is None:
        return []
    units, k = campus.island["units"], int(campus.island["requirements"]["values"]["genset_redundancy_n"])
    critical = {u for u, b in units.items() if b["kind"] == "load" and b.get("critical")}
    gensets, late = {}, set()
    for u, b in units.items():
        if b["kind"] == "genset":
            v = b["values"]
            if (v.get("start_s") or 0.0) + (v.get("sync_s") or 0.0) > held["seconds"] + 1e-9:
                late.add(u)
            one, n = _unit_size(campus, u)
            gensets[u] = [one] * (n - 1) + [float(campus.units.at[u, "p_mw"]) - one * (n - 1)]
    short = []
    for (period, hour), rows in hourly.groupby(["period", "hour"]):
        there = built(rows) - (late - set(rows.loc[rows["p_mw"] > 0.0, "unit_id"]))
        sizes = sorted(x for u, parts in gensets.items() if u in there for x in parts)
        load = -float(rows.loc[rows["unit_id"].isin(critical), "p_mw"].sum())
        loss = held["loss_mw"].get(str(int(period)), held["loss_mw"].get("None", 0.0))
        if sum(sizes[: len(sizes) - k] if k < len(sizes) else []) < load + loss - 1e-9:
            short.append((int(period), int(hour)))
    said, time = [], f"{held['seconds']:g} s"
    if short:
        without = f" without the {'' if k == 1 else f'{k} '}largest unit{'' if k == 1 else 's'}" if k else ""
        who = ("the site has no genset" if not gensets else
               f"the gensets{' that have started by then' if late else ''}{without} do not carry the critical load")
        said.append(f"after the {time} nothing takes over from the batteries in {len(short)} "
                    f"hour{'' if len(short) == 1 else 's'} ({_named_hours(short)}), because {who}")
    if not any(b.get("control") == "gfl_fw" for b in units.values()):
        said.append(f"no unit lowers its output by itself when there is a surplus, so the surplus must be switched off "
                    f"within the {time}")
    return said


def out_of_date(summary) -> bool:
    """Whether the frequency check that wrote ``summary`` judged under an
    earlier rule: of the gensets that count, of how an event is judged, or of
    the hours."""
    return every_hour.out_of_date(summary) or rule_changed(summary) is not None


def _study_hour(c, hour_key):
    """One island hour of ``campus_frequency_study``: its rows of the
    events, losses, bridge, planned, UPS, keep-running and whole-genset
    tables."""
    period, hour = hour_key
    campus, hourly, iu, load_step_mw, f0 = c["campus"], c["hourly"], c["iu"], c["load_step_mw"], c["f0"]
    campus = at_period(campus, int(period))
    c = {**c, "campus": campus}
    limits, req, eq, kw, e4_cache = c["limits"], c["req"], c["eq"], c["kw"], c["e4_cache"]
    rv = req["values"]
    window, floor = rv["rocof_window_ms"], kw["floor"]
    amps = rv["i_max_sensitivity_pu"] if c["rerun_hours"] is None or hour_key in c["rerun_hours"] else ()
    ev, losses, bridge, planned, ups, keep, whole, trips = [], [], [], [], [], [], [], []

    def log_ups(key, event, trace):
        for name, rec in trace.ups.items():
            ups.append(on_flow({**key, "event": event, "ups": name, "drops": len(rec.drops),
                        "first_drop_s": rec.drops[0] if rec.drops else math.nan, "energy_mwh": rec.energy_mwh,
                        "e_mwh": rec.e_mwh, "t_online_s": rec.t_online_s,
                        "autonomy_ok": None if event == "E2" and c["step_unclear"] else rec.autonomy_ok,
                        "it_mw": rec.it_mw, "rating_mw": rec.rating_mw}, "autonomy_ok"))

    key = {"period": int(period), "hour": int(hour)}
    rows, urows, units, _ = _hour_units(campus, hourly, iu, period, hour)
    lossless = -float((rows["p_mw"] * (rows["status"] == 1)).sum())
    # The solved tie is open this hour: no import, so no islanding step. E1
    # and the GFM bridge are not judged (TIE_OPEN_NA); E2, E3 and E5 are, on
    # the gensets that run.
    tie_open = (int(period), int(hour)) in c["tie_open"]
    cold = cold_gensets(campus, rows, urows)
    i4, isl = _island_start(campus, rows, units, cold, tie_open)
    dp_ac = i4.delta_p_ac_mw if i4.viable else math.nan
    losses.append({**key, "i4_viable": i4.viable, "i4_reason": i4.reason, "dp_ac_mw": dp_ac,
                   "import_lossless_mw": lossless, "losses_mw": dp_ac - lossless})
    opening = _at_opening(campus, rows, units, cold)     # E1, its reruns, the GFM bridge and E6's ramp
    emt_opening = _emt_running(campus, rows, cold)
    emt = emt_opening if tie_open else emt_inputs(campus, rows)
    dp_e1 = dp_ac if i4.viable else lossless

    def on_flow(row, *verdict):
        return row if i4.viable or tie_open else _without_flow(row, i4.reason, *verdict)

    for scenario in req["scenarios"]:
        sk = {**key, "scenario": scenario}
        if scenario == "seamless":
            def e1(us):
                us = _on_schedule(us, dp_e1)
                return settled_run(us, lambda t, h: e1_islanding(us, dp_e1, **{**kw, "t_end": t, "dt": h}),
                                   kw["t_end"], kw["dt"])
            source = "I4 ΔP_AC" if i4.viable else "lossless import"
            if tie_open:
                ev.append(_not_applicable(sk, "E1", EVENT_COLUMNS, dp_mw=dp_e1, dp_source=source))
            else:
                tr = e1(opening)
                ev.append(on_flow(_event_row(sk, "E1", dp_e1, tr, limits, window, eq, f0, emt_opening, dp_source=source)))
                log_ups(sk, "E1", tr)
                bridge += [on_flow(b) for b in _gfm_bridge(sk, opening, tr)]
            step_mw = load_step_mw
            if step_mw is None:
                blocks = rv.get("pickup_blocks")
                step_mw = max(blocks) if blocks else float((-rows["p_mw"].clip(upper=0.0)).max())
            started, reruns = [], []
            if i4.viable:
                whole += _genset_set_trip(c, sk, isl, tie_open, emt)
                started, reruns, traces, every = _start_events(c, sk, campus, isl, i4, step_mw, emt, tie_open, amps)
                trips += every
                for event, tr in traces:
                    log_ups(sk, event, tr)
            elif tie_open or any(u.e_out <= 0.0 or u.e_in <= 0.0 for u in units):
                # the hour cannot be judged on its running units: that is a failure, never a gap
                p = dict(zip(rows["unit_id"], rows["p_mw"].where(rows["status"] == 1, 0.0)))
                pv = _pv_mw(campus, p)
                for event, dp in (("E2", step_mw), ("E3", math.nan), *([("E5", pv)] if pv > 1e-9 else [])):
                    started.append({**dict.fromkeys(EVENT_COLUMNS), **sk, "event": event, "dp_mw": dp, "ok": False,
                                    "binding": f"{NOT_VIABLE}: {i4.reason}"})
            ev += started
            if i4.viable and not tie_open:
                for v, tr in i_max_sensitivity(opening, e1, amps):
                    ev.append(_event_row(sk, "E1", dp_e1, tr, limits, window, eq, f0, emt_opening, i_max_pu=v))
            ev += reruns
            if tie_open and any(failed(r["ok"]) for r in started):
                keep.append(_keep_running(c, key, rows, urows, cold, step_mw))
        elif scenario == "ups_bridged":
            gens = [u for u in units if u.model == "genset"]
            feeds = [(u.name, u.ups["it_mw"], u.ups["e_mwh"], u.p_n) for u in units if u.model == "ups"]
            ride = c["ride"].get((int(period), int(hour)), {})
            first = len(ev)
            res = e4_ups_bridged(gens, rv["pickup_blocks"], feeds, rv["bridge_s"], rv["genset_redundancy_n"],
                                 window_ms=window, f0=f0, cache=e4_cache, floor=floor,
                                 batteries=_ride_through(campus, req, units, urows), **ride)
            if not res.steps:
                ev.append(_not_applicable(sk, "E4", EVENT_COLUMNS, NO_CRITICAL_LOAD, dp_mw=0.0))
            elif not res.blocks:                          # no genset left to start
                ev.append({**dict.fromkeys(EVENT_COLUMNS), **sk, "event": "E4", "block": 1, "blocks": len(res.steps),
                           "dp_mw": res.steps[0], "pickup_complete": False, "ok": False, "binding": ""})
            paralleled = f"{PARALLELED}, {res.ready_s:g} s after the grid is lost"
            for i, m in enumerate(res.blocks):
                v = judge(m, limits, f0, eq)
                ev.append({**sk, "event": "E4", "block": i + 1, "blocks": len(res.steps), "dp_mw": res.steps[i],
                           "t_block_s": res.ready_s + res.block_times_s[i], "pickup_complete": res.complete,
                           "rocof_window_hz_per_s": m.rocof_window_hz_per_s, "nadir_hz": m.nadir_hz,
                           "t_nadir_s": m.t_nadir_s, "df_qss_hz": m.df_qss_hz, "t_return_s": m.t_return_s,
                           "trip_s": m.trip[0] if m.trip else None,
                           "ok": v.ok, "binding": v.binding, "worst": v.worst,
                           "emt": "; ".join(emt_flags(m, limits, f0)),
                           "note": "; ".join(filter(None, [paralleled if i == 0 else "",
                                                           res.leans if i == len(res.steps) - 1 else ""]))})
            if res.blocks and ev[-1]["ok"] and res.complete and math.isnan(ride.get("shortfall_mw", 0.0)):
                # the gensets' rating carries the load, but the solve did not say how much of it is available
                ev[-1] |= {"ok": None, "binding": f"{NOT_CHECKED}: how much of the critical load the available gensets leave "
                                                  "is not known"}
            if res.short:                                # the last block reached says what the units left lack
                ev[-1] |= {"ok": False, "binding": "; ".join(filter(None, [ev[-1]["binding"], f"{NOT_CARRIED}: {res.short}"]))}
            on_batteries = bool(res.leans or res.short) or ride.get("shortfall_mw", 0.0) != 0.0
            why = "; ".join(filter(None, [c["pickup_unclear"], c["ride_unclear"] if on_batteries else ""]))
            complete = None if why else res.complete                     # with two values, of one of them only
            if why:
                ev[first:] = [row if row["binding"] == NO_CRITICAL_LOAD else
                              _unjudged({**row, "pickup_complete": complete}, why) for row in ev[first:]]
            for b in res.bridge:
                bridge.append({**sk, "unit": b.ups, "kind": "ups", "it_mw": b.it_mw, "e_mwh": b.e_mwh,
                               "autonomy_s": b.autonomy_s,
                               "needed_s": b.needed_s, "ok": None if why else b.ok,
                               "rating_mw": b.rating_mw, "pickup_complete": complete,
                               "needed_for": NEEDED_STATED if b.needed_s <= rv["bridge_s"] else NEEDED_START,
                               "ready_s": res.ready_s, "dropped": ", ".join(res.dropped)})
        elif scenario == "planned":
            res = e6_planned([u for u in opening if u.model != "ups"], dp_e1, **kw)
            planned.append(on_flow({**sk, "import_mw": dp_e1, "feasible": res.feasible, "ramp_s": res.ramp_s,
                                    "shortfall_mw": res.shortfall_mw}, "feasible"))
            if res.trace is not None:
                ev.append(on_flow(_event_row(sk, "E6", 0.0, res.trace, limits, window, eq, f0,
                                             emt_opening if any(u.join_s > res.ramp_s for u in opening) else emt)))
    return ev, losses, bridge, planned, ups, keep, whole, trips


def worst_events(events):
    """The rows of ``events`` that come nearest to a limit, or furthest past
    it, per period and event, one per limit: a collapse or trip, the RoCoF,
    the lowest and the highest frequency, and where it settles. Reruns at
    another current limit and rows that were not run are left out."""
    ran = events[events["i_max_pu"].isna() & events["dp_mw"].notna() & ~events["binding"].isin(NOT_APPLICABLE)]
    at = set()
    for _, g in ran.groupby(["period", "event"]):
        nadir = g["nadir_hz"].astype(float)
        for size in (g["worst"].astype(float), g["rocof_window_hz_per_s"].astype(float).abs(), -nadir, nadir,
                     g["df_qss_hz"].astype(float).abs()):
            if size.max() > 0.0:
                at.add(size.idxmax())
    return events.loc[sorted(at)]


def campus_frequency_study(campus, hourly, hours, island_unit_hourly=None, load_step_mw=None,
                           dt=1e-3, t_end=20.0, f0=F0, workers=1, should_stop=None, tie_open=(),
                           rerun_hours=None, progress=None, unclear=None, island_hourly=None) -> FrequencyStudy:
    """E1–E6 at ``hours``, ``[(period, hour)]`` (plan I6b; the driver gives
    every hour of the plan), in each of the campus's island ``scenarios``:

    * ``seamless``: E1 on I4's ΔP_AC with the UPS transfers and walk-in, its
      losses against the lossless import reported (on that import where I4's
      flow does not hold: a failure counts, a pass is not judged, and so for
      the stored energy after it and for E6); then, from I4's island
      dispatch, E2 (``load_step_mw``, else the largest pickup block, else the
      hour's largest load), E3 (every source's
      trip, the worst deciding, ``unit_trips``, with the whole genset beside it) and E5 (the
      island's PV output lost); Q8 reruns E1 and E2 at each
      ``i_max_sensitivity_pu``;
    * ``ups_bridged``: E4 on the hour's critical load of ``island_hourly``
      (I3a; without it the whole list of ``pickup_blocks``) at N+k, and the bridge
      check on each UPS's e(t−1) (I3a's ``soc_start_mwh``, else ``e_mwh``);
    * ``planned``: E6 on the same ΔP_AC, its ramp time.

    Each event is judged against the limits and the equipment, and flagged
    for EMT/RMS where ``emt_flags`` says so. The hours run over ``workers``
    processes (``parallel.ordered_map``; default 1, in this process), the
    tables in the hours' order whatever the count; ``should_stop()`` is
    asked between hours (``parallel.Stopped``). Hours with the same inputs
    (``every_hour.alike_hours``) are run once, and each has its rows.

    ``rerun_hours``: the hours that get the Q8 reruns (default all of them).
    ``progress(done, total)`` counts the different hours as they finish.

    ``tie_open``: the ``(period, hour)`` pairs whose solved PCC tie is open
    (``campus_pcc.csv``): there E1 is written ``TIE_OPEN_NA`` with ``ok``
    None and not run (nor its Q8 reruns), and no GFM bridge row is judged.
    E2, E3 and E5 (and E2's reruns) count only the gensets that run in the
    hour (``cold_gensets`` are out); where those units cannot form the
    island, each is a failing row that says so (``NOT_VIABLE``); and
    ``keep_running`` names, for each such hour that fails, a genset that
    would help if kept running. E4 and E6 run as at any hour, E6 on the
    running units' ΔP_AC.

    ``unclear`` (``two_values``): the requirements with two values. An event
    that breaks no other limit then has ``ok`` None and says so in
    ``binding``; E2, E4 and the UPS bridge, whose steps such a requirement
    sets, are not judged at all."""
    refuse_built(campus, all_periods=True)
    import pandas as pd

    from gridspine.schema.island import validate_island_hourly, validate_island_unit_hourly

    iu = validate_island_unit_hourly(island_unit_hourly) if island_unit_hourly is not None else None
    ih = validate_island_hourly(island_hourly) if island_hourly is not None else None
    hours = [(int(p), int(h)) for p, h in hours]
    tie_open = frozenset((int(p), int(h)) for p, h in tie_open)
    if rerun_hours is not None:
        rerun_hours = frozenset((int(p), int(h)) for p, h in rerun_hours)
    alike = alike_hours(hours, [t.reset_index(drop=True) for t in (hourly, iu, ih) if t is not None], tie_open, rerun_hours)
    ran = judge_hours(hours, _study_hour, _study_context,
                      (campus, hourly, iu, load_step_mw, dt, t_end, f0, tie_open, rerun_hours, unclear, ih), alike=alike,
                      n_workers=workers, should_stop=should_stop, progress=progress)
    ev, losses, bridge, planned, ups, keep, whole, trips = (
        [{**row, "period": p, "hour": h} for p, h in hours for row in ran[(p, h)][i]] for i in range(8))
    return FrequencyStudy(*(pd.DataFrame(t, columns=list(c)) for t, c in (
        (ev, EVENT_COLUMNS), (losses, LOSSES_COLUMNS), (bridge, BRIDGE_COLUMNS), (planned, PLANNED_COLUMNS),
        (ups, UPS_COLUMNS), (keep, KEEP_COLUMNS), (whole, EVENT_COLUMNS), (trips, EVENT_COLUMNS))))


# ── I7: frequency cuts back into sizing ─────────────────────────────────────

#: Per (period, hour, scenario, kind), at most two rows over that hour's
#: failing events: the tightest feasible cut, and one infeasible row where an
#: event no cut fixes (so an infeasible row never hides a feasible one; plan
#: I7, contract agreed with pypsa-gui's I7). ``required = current + delta``;
#: ``current`` is the hub LP's own value from I3a; ``feasible`` False
#: (``required`` inf) when no cut fixes the event, or the cut is beyond
#: ``CUT_CAP`` times ``current``. ``outcome`` says which: ``cut`` (the only
#: feasible one), ``none_found`` (a search ended without one, which is no
#: proof that none exists), ``not_fixable``.
CUT_COLUMNS = ("period", "hour", "scenario", "event", "kind", "required", "current", "delta", "unit", "binding",
               "derivation", "heuristic", "feasible", "note", "outcome")
#: The derivations of a search on re-runs of the event.
BISECTION = "engine bisection on a pure-inertia increment, response held"
RERUN = "re-run"
CUT_KINDS = {"inertia": "MW·s", "headroom_up": "MW", "headroom_down": "MW", "droop_gain": "MW/Hz"}
#: The scenarios whose cuts map onto the hub's 0⁺ rows (pypsa-gui's I7 has
#: them for ``seamless`` only; ``planned`` gives none, E6 being its event).
CUT_SCENARIOS = ("seamless",)
#: No addition above this multiple of the current value is proposed (the
#: inertia bisection's ceiling; a droop or headroom cut beyond it is
#: infeasible).
CUT_CAP = 100.0
#: The engine's M or ΣK against I3a's beyond this is noted.
CUT_MATCH_TOL = 0.02
CUT_LABEL = "heuristic: the units' response parameters are held at the current solution"
_CUT_T_END = 10.0


def _transient(label):
    return label.startswith("transition") or ", nadir" in label or ", peak" in label


def _steady(label):
    return label.startswith("steady island")


def _gain(u, f0):
    """A unit's droop gain as I2b counts it, MW/Hz: a joined genset's (an
    isochronous one adds none) and a GFM's."""
    if u.model == "genset" and u.join_s <= 0.0:
        return 0.0 if u.isochronous else u.k(f0)
    return u.k(f0) if u.model in ("gfm_vsm", "gfm_droop") else 0.0


def _response(units, f0=F0):
    """``(M in MW·s, ΣK in MW/Hz)`` of ``units`` at 0⁺: joined gensets and
    unsaturated GFMs, as I2b counts them (an isochronous genset adds no
    gain)."""
    m = 0.0
    for u in units:
        if (u.model == "genset" and u.join_s <= 0.0) or u.model == "gfm_vsm":
            m += u.h * u.s_n
        elif u.model == "gfm_droop":
            m += u.tau_f * u.p_n / (2.0 * u.r)
    return m, sum(_gain(u, f0) for u in units)


def _bisect(passes, cap, rel=1e-3, iters=60):
    """The least x in [0, cap] for which ``passes(x)`` (monotone), or inf."""
    if not passes(cap):
        return math.inf
    lo, hi = 0.0, cap
    for _ in range(iters):
        if hi - lo <= rel * hi:
            break
        mid = 0.5 * (lo + hi)
        lo, hi = (lo, mid) if passes(mid) else (mid, hi)
    return hi


def _settled_allowed(m, limits, f0, equipment_):
    """How far the settled frequency may sit from f0 on its side: the
    tightest of the steady qss band and the steady, transition and
    equipment limits (a settled value outside any of them cannot be fixed
    by inertia)."""
    st, tr = limits["steady_island"], limits["transition"]
    if m.df_qss_hz < 0:
        sides = [f0 - st["f_min_hz"], f0 - tr["f_min_hz"], *[f0 - lo for _, lo, _ in equipment_ if lo == lo]]
    else:
        sides = [st["f_max_hz"] - f0, tr["f_max_hz"] - f0, *[hi - f0 for _, _, hi in equipment_ if hi == hi]]
    return min([st["qss_band_hz"], *sides])


def _at_the_end(trace) -> bool:
    """Whether ``settled_run`` already took this run to its longest: asking
    for a longer horizon would only repeat it."""
    return trace.t[-1] >= EVENT_T_MAX - 1e-9


def _short_mw(units, trace, f0=F0):
    """The MW the island is short of once every unit that can respond gives
    all it has, signed as a load step (positive: a deficit); 0 where one has
    room left. The frequency then runs away at a constant rate, which no
    inertia or droop gain stops: the shortfall is that rate times the M that
    turns."""
    if trace.collapse is not None or len(trace.df) < 3:
        return 0.0
    dt = trace.t[-1] - trace.t[-2]
    rate, before = (trace.df[-1] - trace.df[-2]) / dt, (trace.df[-2] - trace.df[-3]) / dt
    if abs(rate) < 1e-6 or rate * trace.df[-1] <= 0.0 or abs(rate - before) > 1e-6 * abs(rate):
        return 0.0
    s, m = -math.copysign(1.0, rate), 0.0
    for u in units:
        if u.model in ("genset", "inertia"):
            m += 2.0 * u.h * u.s_n / f0
        if u.model == "genset":
            room = max(0.0, u.p_n - u.p0) if s > 0.0 else u.p0
            if u.ramp_mw_per_s <= 0.0:
                room = min(room, u.step_mw)
        elif u.model in ("gfm_droop", "gfm_vsm"):
            room = s * ((u.hi if s > 0.0 else u.lo) - u.p0)
        else:
            continue
        if (u.model == "genset" and trace.t[-1] <= u.join_s) or s * trace.dp[u.name][-1] < room - 1e-9:
            return 0.0
    return -rate * m


def _settle_run(run, units, t_end, tries=5):
    """``run(units, t)`` from the caller's horizon, doubled until the trace
    has settled (Δf moved less than 0.5 % + 1 mHz over its second half),
    collapsed or runs away for want of power (``_short_mw``: it never
    settles); ``(trace, t)``."""
    t = t_end
    for i in range(tries):
        if i:
            t *= 2.0
        trace = run(units, t)
        if trace.collapse is not None or _at_the_end(trace):
            break
        half = trace.df[int(np.searchsorted(trace.t, 0.5 * trace.t[-1]))]
        if abs(trace.df[-1] - half) <= 0.005 * abs(trace.df[-1]) + 1e-3 or _short_mw(units, trace):
            break
    return trace, t


def cuts_for_event(units, run, limits, f0=F0, equipment_=(), window_ms=500.0, t_end=_CUT_T_END, failing=None,
                   where=""):
    """The cuts one failing event asks for: ``[(kind, delta, binding,
    derivation, feasible, note)]``. ``run(units, t_end)`` re-runs the event;
    ``t_end`` is the horizon it was judged at, from which every run here is
    lengthened until it has settled (``_settle_run``), so a slow island is
    judged on its settled frequency.

    * the settled frequency beyond what any limit allows (``_settled_allowed``)
      → ``droop_gain`` (``_droop_cut``): ΔK = ΣK (|Δf_qss| / Δf_allowed − 1)
      on a linear droop island, less what a unit at its limit cannot give;
    * a transient limit (RoCoF; a nadir or peak, transition or equipment,
      that the settled value meets) → ``inertia``: the least pure-inertia
      increment ΔM (MW·s) for which those limits pass, by bisection on the
      engine with the response held, each run lengthened until it settles;
    * a GFM at a limit → ``headroom_up``/``_down``: what the saturated GFMs
      were asked for beyond their range, from the event re-run without it;
      the droop and inertia cuts then come from that re-run, not from the
      runaway trace (``_saturated_cuts``);
    * every unit left at its limit and still short of power, with no GFM
      among them → ``headroom_up``/``_down`` too: the MW missing
      (``_short_mw``). No droop or inertia cut: the frequency has no settled
      value to read one from.

    ``failing``: the binding limit the study gave the event. Where the
    re-run asks for nothing, one infeasible row says the failure was not
    reproduced (``where``: the run's step and horizon), not nothing."""
    tr, t_set = _settle_run(run, units, t_end)
    m = metrics(tr, window_ms)
    v = judge(m, limits, f0, equipment_)
    if m.collapse is not None:
        return [("inertia", math.inf, COLLAPSE, "collapse", False,
                 "no machine joined and every GFM at a limit: the island needs a former, not a cut")]
    if m.saturated:
        out = _saturated_cuts(units, run, m, t_end, limits, f0, equipment_, window_ms)
    elif short := _short_mw(units, tr, f0):
        out = [("headroom_up" if short > 0.0 else "headroom_down", abs(short), "every unit at its limit",
                "the power missing with every unit at its limit: the frequency's rate of change times M", True,
                "the frequency runs away: droop and inertia are judged once the power is there")]
    else:
        out = _response_cuts(units, run, tr, m, v, t_end, limits, f0, equipment_, window_ms)
    if not out and failing is not None:
        at = ", ".join(x for x in (where, f"run to {t_set:g} s") if x)
        out.append(("droop_gain" if _steady(failing) else "inertia", math.inf, failing, RERUN, False,
                    f"re-run passes; not reproduced at {at}"))
    return out


def _saturated_cuts(units, run, m, t_end, limits, f0, equipment_, window_ms):
    """A GFM at a limit: the trace runs away, so only the headroom is read
    from it, what the saturated GFMs were asked for beyond their range on
    the event re-run with that range lifted. The droop and inertia cuts come
    from that re-run, the headroom cut applied."""
    sat = [u for u in units if u.name in m.saturated]
    free = [dataclasses.replace(u, p_min=-math.inf, p_max=math.inf, i_max_mw=math.inf)
            if u.name in m.saturated else u for u in units]
    tr_free, _ = _settle_run(run, free, t_end)
    up = sum(max(0.0, float(np.max(u.p0 + tr_free.dp[u.name])) - u.hi) for u in sat)
    down = sum(max(0.0, u.lo - float(np.min(u.p0 + tr_free.dp[u.name]))) for u in sat)
    names = ", ".join(sorted(m.saturated))
    out = [(kind, d, f"GFM at a limit: {names}",
            "the saturated GFMs' demand beyond their range, event re-run without it", True, "")
           for kind, d in (("headroom_up", up), ("headroom_down", down)) if d > 1e-9]
    lifted = f"; on the event with {names}'s range lifted (the headroom cut applied)"
    out += [(kind, d, b, der + lifted, ok, note)
            for kind, d, b, der, ok, note in cuts_for_event(free, run, limits, f0, equipment_, window_ms, t_end=t_end)]
    return out


def _droop_cut(units, trace, m, allowed, f0):
    """``(ΔK, clipped)``: the droop gain to add so the island settles within
    ``allowed`` (Hz), from each droop unit's settled ΔP_i in ``trace``. At
    the tighter settled value a unit gives min(ΔP_i, K_i Δf_allowed), so
    ΔK = Σ max(0, |ΔP_i| − K_i Δf_allowed) / Δf_allowed: ΣK (|Δf_qss| /
    Δf_allowed − 1) on a linear droop island, and exact where a unit sits at
    its limit (``clipped``: those units' names)."""
    s = -1.0 if m.df_qss_hz < 0 else 1.0           # a deficit: the units raise their output
    need, clipped = 0.0, []
    for u in units:
        k = _gain(u, f0)
        if k <= 0.0:
            continue
        p = -s * float(trace.dp[u.name][-1])
        need += max(0.0, p - k * allowed)
        if p < k * abs(m.df_qss_hz) * (1.0 - 1e-3) - 1e-6:
            clipped.append(u.name)
    return need / allowed if allowed > 0 else math.inf, clipped


def _response_cuts(units, run, trace, m, v, t_end, limits, f0, equipment_, window_ms):
    """The droop and inertia cuts of an event no GFM saturates in."""
    out = []
    m_now, k_now = _response(units, f0)
    allowed = _settled_allowed(m, limits, f0, equipment_)
    settled_ok = abs(m.df_qss_hz) <= allowed + 1e-9
    if not settled_ok:
        steady = [f for f in v.failures if _steady(f)] or [f for f in v.failures if not f.startswith("transition RoCoF")]
        binding = steady[0] if steady else f"settled {m.df_qss_hz:.3f} Hz against {allowed:g} Hz allowed"
        if k_now > 0:
            dk, clipped = _droop_cut(units, trace, m, allowed, f0)
            out.append(("droop_gain", dk, binding,
                        "Σ max(0, |ΔP_i| − K_i Δf_allowed) / Δf_allowed over the droop units' settled ΔP_i, "
                        "Δf_allowed the tightest of the qss band and the steady, transition and equipment limits",
                        dk < math.inf,
                        f"at a limit: {', '.join(clipped)} (their gain in the total does not help)" if clipped else ""))
        else:
            out.append(("droop_gain", math.inf, binding, "no droop gain in the island", False,
                        "nothing with droop to scale: the island needs a droop unit"))

    def fixable(f):
        return f.startswith("transition RoCoF") or (_transient(f) and settled_ok)

    target = [f for f in v.failures if fixable(f)]
    if target:
        qss = m.df_qss_hz

        def passes(dm):
            extra = Unit("~inertia", "inertia", 0.0, 0.0, 1.0, h=dm)
            t = t_end
            for _ in range(5):
                trace = run([*units, extra], t)
                if trace.collapse is not None:
                    return False
                if _at_the_end(trace) or abs(trace.df[-1] - qss) <= 0.02 * abs(qss) + 1e-3:
                    break
                t *= 2.0
            vv = judge(metrics(trace, window_ms), limits, f0, equipment_)
            return not any(fixable(f) for f in vv.failures)
        dm = _bisect(passes, CUT_CAP * max(m_now, 1.0))
        out.append(("inertia", dm, target[0], BISECTION,
                    dm < math.inf, "" if dm < math.inf else f"no cut found: no increment up to {CUT_CAP:g} x M passes"))
    return out


def _engine_value(kind, units, f0=F0):
    """The engine's own value of ``kind`` on ``units``: M, ΣK, or the
    formers' headroom."""
    if kind in ("inertia", "droop_gain"):
        return _response(units, f0)[0 if kind == "inertia" else 1]
    formers = [u for u in units if u.model in ("genset", "gfm_droop", "gfm_vsm") and u.join_s <= 0.0]
    return sum((u.hi - u.p0) if kind == "headroom_up" else (u.p0 - u.lo) for u in formers)


def _i3a_current(kind, scenario, units, ih_row, urows, f0):
    """``(current, note)`` for a cut: the hub LP's own value from I3a, else
    the engine's, said so."""
    if kind in ("inertia", "droop_gain"):
        engine = _engine_value(kind, units, f0)
        col = "inertia_mws" if kind == "inertia" else "k_mw_per_hz"
        if ih_row is None:
            return engine, f"no I3a row for {scenario}: current is the engine's {engine:.4g} {CUT_KINDS[kind]}"
        lp = float(ih_row[col])
        off = abs(engine - lp) > CUT_MATCH_TOL * max(abs(lp), 1e-9)
        return lp, (f"engine {engine:.4g} against I3a {col} {lp:.4g} {CUT_KINDS[kind]}" if off else "")
    col = "headroom_up_mw" if kind == "headroom_up" else "headroom_down_mw"
    formers = [u for u in units if u.model in ("genset", "gfm_droop", "gfm_vsm") and u.join_s <= 0.0]
    if urows is None or not len(urows):
        room = _engine_value(kind, units, f0)
        return room, f"no I3a unit rows: current is the engine's {room:.4g} MW"
    names = {u.name for u in formers}
    sel = urows[urows["unit_id"].isin(names)]
    return float(sel[col].fillna(0.0).sum()), ""


def _hour_context(campus, hourly, iu, period, hour, ctx):
    """The hour's rows and units, built once in ``ctx``."""
    if (period, hour) not in ctx:
        rows, urows, units, _ = _hour_units(campus, hourly, iu, period, hour)
        ctx[(period, hour)] = {"rows": rows, "urows": urows, "units": units, "isl": None}
    return ctx[(period, hour)]


def _hour_island(campus, c, period, hour, tie_open):
    """The units E2, E3 and E5 start from at the hour of ``c`` (``_hour_context``)."""
    if c["isl"] is None:
        _, c["isl"] = _island_start(campus, c["rows"], c["units"], cold_gensets(campus, c["rows"], c["urows"]),
                                    (period, hour) in tie_open)
    return c["isl"]


def every_trip(campus, hourly, iu, events, ctx, tie_open=frozenset()):
    """``events`` (``EVENT_COLUMNS`` rows that ran) with, after each E3 row,
    one row for the trip of every other source of its hour (``unit_trips``):
    the stored row is the worst of them only at the settings it ran with. The
    added rows carry the event, the source and the loss, and no result."""
    refuse_built(campus, all_periods=True)
    import pandas as pd

    out = []
    for r in events.to_dict("records"):
        out.append(r)
        if r["event"] != "E3" or not isinstance(r.get("unit"), str):
            continue
        period, hour = int(r["period"]), int(r["hour"])
        here = at_period(campus, period)
        isl = _hour_island(here, _hour_context(here, hourly, iu, period, hour, ctx), period, hour, tie_open)
        for trip, _ in unit_trips(isl or [], (period, hour) in tie_open):
            if trip.name != r["unit"]:
                out.append({**dict.fromkeys(r), "period": r["period"], "hour": r["hour"], "scenario": r["scenario"],
                            "event": "E3", "unit": trip.name, "trips": trip.trips, "dp_mw": trip.mw})
    return pd.DataFrame(out, columns=list(events.columns))


def _event_run(campus, hourly, iu, r, ctx, study, sweep, f0=F0, tie_open=frozenset()):
    """``(units, run, (dt, t_end))`` of one failing event row, rebuilt as its
    table ran it: a ``sweep`` row (``e1_every_hour``) on ``_sweep_units``, a
    study row (``campus_frequency_study``) on ``_hour_units``, E1 on
    ``_at_opening`` of them, each at its own ``(dt, t_end)``; None where the island has no dispatch.
    ``tie_open``: the study's own open-tie hours."""
    period, hour, event = int(r["period"]), int(r["hour"]), str(r["event"])
    campus = at_period(campus, period)
    dp = float(r["dp_mw"])
    if event == "E1" and r.get("dp_source") == "I3a lossless":
        dt, t_end = sweep
        rows = _hour_rows(campus, hourly, period, hour)
        urows = iu[(iu["period"] == period) & (iu["hour"] == hour)] if iu is not None else None
        units = _sweep_units(campus, rows, urows)

        def run(us, t, dp=dp):
            us = _on_schedule(us, dp)
            return settled_run(us, lambda t, h: simulate(us, step(dp), t_end=t, dt=h, f0=f0), t, dt)
        return units, run, sweep
    dt, t_end = study
    c = _hour_context(campus, hourly, iu, period, hour, ctx)
    if event == "E1":
        def run(us, t, dp=dp):
            us = _on_schedule(us, dp)
            return settled_run(us, lambda t, h: e1_islanding(us, dp, t_end=t, dt=h, f0=f0), t, dt)
        return _at_opening(campus, c["rows"], c["units"], cold_gensets(campus, c["rows"], c["urows"])), run, study
    units = _hour_island(campus, c, period, hour, tie_open)
    if not units:
        return None
    if event == "E3":
        trip = unit_out(next(u for u in units if u.name == r["unit"]), (period, hour) in tie_open)
        units, dp = _after_trip(units, trip), trip.mw

    def run(us, t, dp=dp):
        return settled_run(us, lambda t, h: simulate(us, step(dp), t_end=t, dt=h, f0=f0), t, dt)
    return units, run, study


def _cuts_context(campus, hourly, ih, iu, f0, study, sweep_run, tie_open=frozenset()):
    """What every failing event of ``propose_cuts`` shares; built once per
    worker (``parallel.ordered_map``)."""
    limits, req = _limits(campus)
    return {"campus": campus, "hourly": hourly, "ih": ih, "iu": iu, "f0": f0, "study": study,
            "sweep_run": sweep_run, "tie_open": tie_open, "limits": limits, "window": req["values"]["rocof_window_ms"],
            "eq": equipment(campus, f0), "ctx": {}}     # ctx: the hours' units, built once (``_event_run``)


#: Why an event that a battery's energy fails gets no cut.
ENERGY_NOT_A_CUT = ("the island needs more stored energy or another running unit at this hour, not a cut, which counts "
                    "a battery's rated power")


def _batteries_at_a_limit(units):
    """The batteries of ``units`` that are empty or full at the hour, as text."""
    return [f"battery {u.name} is {'empty' if u.e_out <= 0.0 else 'full'}" for u in units
            if u.e_out <= 0.0 or u.e_in <= 0.0]


def no_cut_for(trace, failed):
    """``([(binding, derivation, note)], done)``: what failed in an event that
    no cut can mend, a UPS (E3-03) or a battery's energy (E3-02);
    ``done``: nothing is left to ask a cut for. ``failed``: the event's binding."""
    ups_fails = ups_findings(trace)[0]
    out = [(fail, "what the UPS was asked for",
            "the UPS itself needs a larger rating or more energy, not a cut on the island's total") for fail in ups_fails]
    if trace.batteries:                                  # a cut counts a battery's rated power, not what it has stored
        return [*out, (failed, "what the batteries were asked for",
                       f"{', '.join(_battery_words(trace))}: {ENERGY_NOT_A_CUT}")], True
    return out, bool(ups_fails) and failed == "; ".join(ups_fails)      # the UPS is all that failed: no limit to invert


def _event_cuts(c, r):
    """``propose_cuts``' rows for one failing event row ``r``."""
    campus = at_period(c["campus"], int(r["period"]))
    hourly, ih, iu, f0, ctx = c["hourly"], c["ih"], c["iu"], c["f0"], c["ctx"]
    limits, window, eq, study, sweep_run = c["limits"], c["window"], c["eq"], c["study"], c["sweep_run"]
    period, hour, scenario, event = int(r["period"]), int(r["hour"]), str(r["scenario"]), str(r["event"])
    built_ = _event_run(campus, hourly, iu, r, ctx, study, sweep_run, f0, c["tie_open"])

    def not_fixable(binding, derivation, note, heuristic=False):
        return {"period": period, "hour": hour, "scenario": scenario, "event": event, "kind": "inertia",
                "required": math.inf, "current": math.nan, "delta": math.inf, "unit": CUT_KINDS["inertia"],
                "binding": binding, "derivation": derivation, "heuristic": heuristic, "feasible": False,
                "note": note, "outcome": "not_fixable"}

    if built_ is None:
        out_of_energy = _batteries_at_a_limit(_hour_units(campus, hourly, iu, period, hour)[2])
        return [not_fixable(r.get("binding"), "island flow of the running units",
                            f"{', '.join(out_of_energy)}: {ENERGY_NOT_A_CUT}" if out_of_energy
                            else "the running units need a grid former, not a cut", heuristic=True)]
    units, run, (dt, t_end) = built_
    binding_ = r.get("binding")
    failed = str(binding_) if binding_ == binding_ and binding_ is not None else "failing in the study"
    trace = run(units, t_end)
    no_cut, done = no_cut_for(trace, failed)
    out = [not_fixable(*row) for row in no_cut]
    if done:
        return out
    urows = iu[(iu["period"] == period) & (iu["hour"] == hour)] if iu is not None else None
    ih_row = None
    if ih is not None:
        hit = ih[(ih["period"] == period) & (ih["hour"] == hour) & (ih["scenario"] == scenario)]
        ih_row = hit.iloc[0] if len(hit) else None
    fw = any(u.model == "gfl_fw" for u in units)
    for kind, delta, binding, derivation, feasible, note in cuts_for_event(
            units, run, limits, f0, eq, window, t_end=t_end, failing=failed,
            where=f"dt {dt:g} s, t_end {t_end:g} s"):
        current, cnote = _i3a_current(kind, scenario, units, ih_row, urows, f0)
        heuristic = kind != "droop_gain" or fw or note.startswith("at a limit")
        searched = derivation.startswith((BISECTION, RERUN)) and delta == math.inf
        if scenario not in CUT_SCENARIOS:
            feasible, note = False, f"{scenario}: no 0+ row in the hub for this scenario"
        elif event == "E3" and feasible:
            feasible, note = False, (f"a unit trip needs N-1 cover from the other units, not a cut on the "
                                     f"total: the units left need {delta:+.4g} {CUT_KINDS[kind]}")
        elif feasible and delta > CUT_CAP * (ref := max(abs(current), abs(_engine_value(kind, units, f0)), 1.0)):
            feasible, note = False, (f"{delta:.4g} {CUT_KINDS[kind]} is beyond {CUT_CAP:g} x the current "
                                     f"{ref:.4g}: not offered as a cut")
        notes = "; ".join(n for n in (note, cnote) if n)
        open_ = searched and scenario in CUT_SCENARIOS and event != "E3"      # those get no cut, whatever a search finds
        out.append({"period": period, "hour": hour, "scenario": scenario, "event": event, "kind": kind,
                    "required": current + delta if feasible else math.inf, "current": current,
                    "delta": delta if feasible else math.inf, "unit": CUT_KINDS[kind], "binding": binding,
                    "derivation": derivation,
                    "heuristic": heuristic, "feasible": bool(feasible), "note": notes,
                    "outcome": "cut" if feasible else "none_found" if open_ else "not_fixable"})
    return out


def cut_events(events, sweep=None) -> list:
    """The event rows ``propose_cuts`` inverts, in its order: the failing
    E1, E2, E3 and E5 of ``events`` (Q8 reruns aside), then the failing
    rows of ``sweep``. A row not judged (``ok`` None or empty: the tie
    open) is not failing (``failed``)."""
    failing = []
    if events is not None and len(events):
        e = events[events["event"].isin(["E1", "E2", "E3", "E5"])]
        if "i_max_pu" in e:
            e = e[e["i_max_pu"].isna()]
        failing += [r for _, r in e.iterrows() if failed(r["ok"])]
    if sweep is not None and len(sweep):
        failing += [r for _, r in sweep.iterrows() if failed(r["ok"])]
    return failing


def event_keys(rows, tables, tie_open) -> list:
    """What each event row of ``rows`` is judged on: the row itself and its
    hour's inputs (``every_hour.alike_hours``), the hour left out. Equal keys, equal
    events."""
    hours = [(int(r["period"]), int(r["hour"])) for r in rows]
    alike = alike_hours(hours, tables, tie_open)
    return [(alike[h], repr(r.drop("hour").to_dict())) for h, r in zip(hours, rows)]


def propose_cuts(campus, hourly, events, sweep=None, island_hourly=None, island_unit_hourly=None, f0=F0,
                 study=(1e-3, 20.0), sweep_run=(5e-3, 10.0), workers=1, should_stop=None, tie_open=(),
                 progress=None):
    """I7's cuts (``CUT_COLUMNS``) for the failing events of a frequency
    study: E1, E2, E3 and E5 in ``events`` (``FrequencyStudy.events``, Q8
    reruns aside) and E1 in ``sweep`` (``e1_every_hour``). Each event is
    rebuilt as its table ran it, at that table's ``(dt, t_end)`` (``study``,
    ``sweep_run``: the two functions' defaults, which the driver uses), and
    inverted by ``cuts_for_event``; ``current`` is I3a's (``island_hourly``,
    ``island_unit_hourly``). No cut for E4 or E6. Per (period, hour,
    scenario, kind): the tightest feasible row, and an infeasible one where
    an event has no cut. An event with the same row and the same inputs as
    another hour's is inverted once. The events run over ``workers`` processes and
    ``should_stop`` is asked between them, as in ``campus_frequency_study``,
    whose ``tie_open`` hours are given again here."""
    refuse_built(campus, all_periods=True)
    import pandas as pd

    from gridspine.schema.island import validate_island_hourly, validate_island_unit_hourly

    _limits(campus)                                  # no requirements: refused here, not in a worker
    ih = validate_island_hourly(island_hourly) if island_hourly is not None else None
    iu = validate_island_unit_hourly(island_unit_hourly) if island_unit_hourly is not None else None
    failing = cut_events(events, sweep)
    tie_open = frozenset((int(p), int(h)) for p, h in tie_open)
    keys = event_keys(failing, [t for t in (hourly, ih, iu) if t is not None], tie_open)
    first = {}
    for k, r in zip(keys, failing):
        first.setdefault(k, r)                       # the same event is inverted once
    ran = dict(zip(first, parallel.ordered_map(_event_cuts, list(first.values()), _cuts_context,
                                               (campus, hourly, ih, iu, f0, study, sweep_run, tie_open),
                                               n_workers=workers, should_stop=should_stop, progress=progress)))
    rows_out = [{**row, "hour": int(r["hour"])} for k, r in zip(keys, failing) for row in ran[k]]
    df = pd.DataFrame(rows_out, columns=list(CUT_COLUMNS))
    if not len(df):
        return df
    df = df.sort_values("required", ascending=False, kind="stable")
    df = df.drop_duplicates(["period", "hour", "scenario", "kind", "feasible"], keep="first")
    return df.sort_values(["period", "hour", "scenario", "kind", "feasible"], ascending=[True] * 4 + [False],
                          kind="stable").reset_index(drop=True)
