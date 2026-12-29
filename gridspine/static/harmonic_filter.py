"""
Harmonic filter design for a failing current-distortion or resonance row
(DC template review 08).

The harmonic screens (``current_tdd.py``, ``harmonic_scan.py``) say where a
campus breaks IEEE 519 or sits on a parallel resonance. This module sizes
the remedy: a shunt filter bank at the PoC or at the main MV bus, its tuning,
its capacitor's duty, the TDD it leaves and the scan with it in place.

**Basis.** U is line-to-line (kV) and Q three-phase (Mvar); every reactance
is per phase, in ohm at the filter bus's voltage, at the fundamental f0
(the network's ``f_hz``; never a literal here). The capacitor is a wye bank
with its neutral ungrounded (``CONNECTION``), so its rated voltage is
reported line-to-line, on the same basis as U.

**Single-tuned.** R, L and C in series, tuned at h_n with quality factor q:

    X_C = U^2 / Q * h_n^2 / (h_n^2 - 1),  X_L = X_C / h_n^2,  R = (X_C / h_n) / q
    Z_f(h) = R + j (h X_L - X_C / h)

so Z_f(1) gives Q at U, and the voltage across C rises to
V_C1 = U h_n^2 / (h_n^2 - 1).

**C-type** (offered for target orders up to ``C_TYPE_MAX_ORDER``): a main
capacitor C1 in series with L and C2, which are tuned at f0, and R across
L-C2. At the fundamental the L-C2 branch is a short, so R takes no
fundamental loss and C1 alone gives Q:

    X_C1 = U^2 / Q,  X_L = X_C2 = X_C1 / (h_n^2 - 1),  R = q_c h_n X_L
    Z_f(h) = -j X_C1 / h + [j (h X_L - X_C2 / h) || R]

**Current divider.** The units' harmonic current I_h (``harmonics._i_h``,
lumped at the filter bus as the screens lump it at the PoC) splits between
the filter and the grid. The grid side is the screen's own model,
Z_s(h) = j h U^2 / S_sc, plus the PoC transformers' R sqrt(h) + j h X when
the filter sits at the MV bus:

    I_grid,h = I_h |Z_f / (Z_f + Z_s)|,   I_filter,h = I_h |Z_s / (Z_f + Z_s)|

A stored background-harmonics record (``ingest/background_harmonics``) adds
U_bg,h / |Z_f + Z_s| into the filter.

**Capacitor duty** (IEEE Std 18-2012 limits, the procedure of IEEE Std
1531-2020). The capacitor is rated at the steady maximum voltage
``U_MAX_PU`` U: V_R = U_MAX_PU U X_C / |Z_f(1)|, Q_R = V_R^2 / X_C. Per order
V_C,h = sqrt(3) I_h X_C / h; the fundamental, the plant's and the
background's currents are summed arithmetically (conservative). The four
ratios to rating, RMS voltage, peak voltage (arithmetic sum), RMS current
and kvar, are judged against ``DUTY_LIMITS``. The damping resistor's loss,
3 sum I_R,h^2 R, is reported beside them, with its fundamental part (zero
for a C-type).

**C-type C2 duty** (GK A H3). The tuned capacitor C2 carries the L-C2 branch's share of each order,
I_C2,h = I_h |R / (Z_LC2,h + R)|, so all of the fundamental, and V_C2,h = sqrt(3) I_C2,h X_C2 / h.
Its nameplate is its own nominal-corner duty: V_R2 = the RMS voltage it carries at nominal,
Q_R2 = V_R2^2 / X_C2. Every corner judges its four ratios (``C2_KEYS``) against that nameplate
with ``DUTY_LIMITS``, so the nominal RMS voltage reads 1 by construction, while the peak, the RMS
current and the kvar (I_C2,h = h V_C2,h / X_C2 weights them by h) and the corners' drift stay real
checks. That nameplate is sized by the screen (assumed): the C2 the vendor must meet, not a
verified C2 (``C2_SPEC`` in the row note). With IEEE 519 unknown, C1's and C2's duty are the fundamental's only.

**Tolerance corners** (``CORNERS``, ``branch_corners``). Each candidate is judged at nominal and
at the corners of capacitance tolerance (C -5 %, +10 %) and system frequency deviation (f0 -1 %,
+1 %): a corner scales C, and its harmonics sit at h f / f0. A set of several branches is judged
with all branches at each corner together and with each branch alone at each corner, the others
nominal, so the corner that binds names its branch. A candidate passes only when the TDD, the
harmonic voltage, every resonance row and the duty pass at every corner. Each corner value is ``assumed``.

**Branch sets.** A candidate is one branch on each of the n lowest triggered orders (``candidates``).
The re-scan stamps every branch together, so an anti-resonance between two branches is judged like
any parallel resonance; each branch's duty takes its own share of every order, the plant's and
the background's (``filter_range.branch_current_parts``; ``branch_shares`` is the plant's share alone).

**Every fault level** (engine checks E6-02, E6-06; ``filter_range``, ``fault_range``). With a filter
the lowest fault level is not the worst: a stronger grid takes more of the current away from the
filter, and one in between can be worst of all. Each corner is held to the current limits, the grid
code's harmonic voltage limits, the duty and the resonance clearance over the whole range from
``Site.sk_mva`` to ``Site.sk_max_mva``, proven by bounds, not by sampling. What cannot be judged
(a fault level nobody stated, no voltage limits, a background measured at some of the orders only) turns a
pass into ``unknown`` and is named in ``not_judged``. An end that is only assumed is left out
(``_at_known_levels``): a fail at a level somebody stated stays a fail; with neither end stated, a fail
at the assumed level is ``unknown`` too, its figures in ``blocking``.

**IEEE 519 unknown.** With no harmonic spectrum, a set that clears every resonance is ``unknown``,
never ``chosen``: its duty covers the fundamental only (``FUNDAMENTAL_ONLY``) and its note says so
(``INDICATIVE``); the smallest such set says it is the smallest resonance-clearing set.

Screening only; the binding answer is a harmonic study with the grid's own
impedance loci. Pure numpy and pandas; no engine import.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np

from gridspine.schema.contracts import ContractError

KINDS = ("single-tuned", "c-type")
CONNECTION = "ungrounded wye"
#: Detuning below the target order (assumed): 4.7 for the 5th.
DETUNE = 0.06
#: Quality factor of a single-tuned filter, X_n / R (assumed).
Q_SINGLE = 40.0
#: Damping of a C-type filter, R / (h_n X_L) (assumed).
Q_CTYPE = 2.0
#: A C-type filter is a candidate up to this target order.
C_TYPE_MAX_ORDER = 5
#: Candidate fundamental Mvar as fractions of I_L (assumed).
MVAR_STEPS = (0.05, 0.10, 0.15, 0.20, 0.25, 0.30)
#: Steady maximum system voltage the capacitor is rated at, per unit (assumed).
U_MAX_PU = 1.05
#: IEEE Std 18-2012: continuous operation up to these multiples of rating.
DUTY_LIMITS = {
    "v_rms_ratio": 1.10,
    "v_peak_ratio": 1.20,
    "i_rms_ratio": 1.35,
    "kvar_ratio": 1.35,
}
#: ``(C factor, f / f0)`` judged per candidate, nominal first (assumed tolerances).
CORNERS = ((1.0, 1.0), (0.95, 0.99), (0.95, 1.01), (1.10, 0.99), (1.10, 1.01))

LABEL = "screening; filter design and the binding answer are a harmonic study with the grid's own impedance loci"
ASSUMED_NOTE = (
    f"assumed: detuning {DETUNE:.0%}, q {Q_SINGLE:g} single-tuned and {Q_CTYPE:g} C-type, "
    f"Mvar steps {MVAR_STEPS[0]:.0%}-{MVAR_STEPS[-1]:.0%} of I_L, rated at {U_MAX_PU:g} U, "
    "corners C -5 %/+10 % and f0 -1 %/+1 %"
)


@dataclasses.dataclass(frozen=True)
class Filter:
    """One filter bank (see the module docstring); reactances in ohm per phase at f0."""

    kind: str
    bus: str
    vn_kv: float
    q_mvar: float
    h_n: float
    quality: float
    f0_hz: float
    x_c: float
    x_l: float
    r: float
    #: The C-type's tuned capacitor; None for a single-tuned filter.
    x_c2: float | None = None

    @property
    def c_uf(self) -> float:
        return 1e6 / (2 * math.pi * self.f0_hz * self.x_c)

    @property
    def l_mh(self) -> float:
        return 1e3 * self.x_l / (2 * math.pi * self.f0_hz)

    @property
    def v_c1_kv(self) -> float:
        """The fundamental voltage across the main capacitor at U (line-to-line), R left out."""
        return self.vn_kv * self.x_c / abs(self.z(np.array([1.0]))[0].imag)

    @property
    def tuned_order(self) -> float:
        """The order where the bank's reactances cancel (h_n at nominal C; lower with more C)."""
        return math.sqrt((self.x_c + (self.x_c2 or 0.0)) / self.x_l)

    def at_corner(self, c_factor: float) -> Filter:
        """The same bank with every capacitance scaled by ``c_factor``."""
        return dataclasses.replace(
            self,
            x_c=self.x_c / c_factor,
            x_c2=None if self.x_c2 is None else self.x_c2 / c_factor,
        )

    def _branch(self, hs):
        return 1j * (hs * self.x_l - self.x_c2 / hs)

    def z(self, hs) -> np.ndarray:
        """Complex Z_f (ohm) at each order in ``hs``."""
        hs = np.asarray(hs, dtype=float)
        if self.x_c2 is None:
            return self.r + 1j * (hs * self.x_l - self.x_c / hs)
        zb = self._branch(hs)
        return -1j * self.x_c / hs + zb * self.r / (zb + self.r)

    def resistor_share(self, hs) -> np.ndarray:
        """|I_R / I_f| at each order: 1 for a single-tuned filter, the R branch's share for a C-type."""
        hs = np.asarray(hs, dtype=float)
        if self.x_c2 is None:
            return np.ones_like(hs)
        zb = self._branch(hs)
        return np.abs(zb / (zb + self.r))


def _check(vn_kv, q_mvar, h_n, quality, f0_hz):
    for value, what in (
        (vn_kv, "kV"),
        (q_mvar, "Mvar"),
        (quality, "quality factor"),
        (f0_hz, "f0"),
    ):
        if not (math.isfinite(value) and value > 0):
            raise ContractError(
                f"harmonic filter: the {what} must be positive, got {value}"
            )
    if not (math.isfinite(h_n) and h_n > 1):
        raise ContractError(
            f"harmonic filter: the tuning order must be above 1, got {h_n}"
        )


def single_tuned(
    bus: str, vn_kv: float, q_mvar: float, h_n: float, quality: float, f0_hz: float
) -> Filter:
    _check(vn_kv, q_mvar, h_n, quality, f0_hz)
    x_c = vn_kv**2 / q_mvar * h_n**2 / (h_n**2 - 1)
    return Filter(
        "single-tuned",
        bus,
        vn_kv,
        q_mvar,
        h_n,
        quality,
        f0_hz,
        x_c,
        x_c / h_n**2,
        x_c / h_n / quality,
    )


def c_type(
    bus: str, vn_kv: float, q_mvar: float, h_n: float, quality: float, f0_hz: float
) -> Filter:
    _check(vn_kv, q_mvar, h_n, quality, f0_hz)
    x_c1 = vn_kv**2 / q_mvar
    x_l = x_c1 / (h_n**2 - 1)
    return Filter(
        "c-type",
        bus,
        vn_kv,
        q_mvar,
        h_n,
        quality,
        f0_hz,
        x_c1,
        x_l,
        quality * h_n * x_l,
        x_l,
    )


def tuning_order(target: float, detune: float = DETUNE) -> float:
    return float(target) * (1.0 - detune)


def grid_impedance(hs, vn_kv: float, sk_mva: float, z_tr=None) -> np.ndarray:
    """
    Z_s (ohm at ``vn_kv``) per order: the screen's j h U^2 / S_sc, plus the
    transformers' ``z_tr = (r, x)`` at f0 as R sqrt(h) + j h X.
    """
    hs = np.asarray(hs, dtype=float)
    z = 1j * hs * vn_kv**2 / sk_mva
    if z_tr is not None:
        z = z + z_tr[0] * np.sqrt(hs) + 1j * hs * z_tr[1]
    return z


def divide(filt: Filter, z_s, hs) -> tuple[np.ndarray, np.ndarray]:
    """``(|I_grid / I_h|, |I_filter / I_h|)`` at each order."""
    z_f = filt.z(hs)
    total = z_f + np.asarray(z_s)
    return np.abs(z_f / total), np.abs(np.asarray(z_s) / total)


def duty(
    filt: Filter,
    i_h_ka: dict,
    f_factor: float = 1.0,
    nominal: Filter | None = None,
    c2_rating: tuple | None = None,
) -> dict:
    """
    The main capacitor's duty and the resistor's loss. ``i_h_ka``: the filter's harmonic current
    (kA) per order, at its actual order (h f / f0). The fundamental is U_MAX_PU U over |Z_f| at
    ``f_factor``. The rating is the ``nominal`` bank's (``filt`` itself when None), so a corner is
    judged against the nameplate.

    A C-type's tuned capacitor C2 carries the L-C2 branch's share of each order, |R / (Z_LC2 + R)|
    (all of the fundamental). Its nameplate ``c2_rating = (V_R2 kV, Q_R2 Mvar)`` is the nominal
    corner's duty (``c2_v_rated_kv``, ``c2_q_rated_mvar`` of that call: the RMS voltage it carries
    there); when None, this call's own duty is the nameplate. Its four ratios are ``c2_*``.
    """
    rated = nominal or filt
    z1 = abs(rated.z(np.array([1.0]))[0])
    v_r = U_MAX_PU * rated.vn_kv * rated.x_c / z1
    q_r = v_r**2 / rated.x_c
    i_r = v_r / (math.sqrt(3) * rated.x_c)
    i_1 = U_MAX_PU * filt.vn_kv / (math.sqrt(3) * abs(filt.z(np.array([f_factor]))[0]))
    currents = {
        f_factor: i_1,
        **{float(h): float(i) for h, i in i_h_ka.items() if not i <= 0},
    }  # NaN kept
    hs = np.array(list(currents))
    i = np.array(list(currents.values()))
    v = math.sqrt(3) * i * filt.x_c / hs
    share = filt.resistor_share(hs)
    loss = 3e3 * (i * share) ** 2 * filt.r
    out = {
        "v_rated_kv": v_r,
        "q_rated_mvar": q_r,
        "v_rms_ratio": float(np.sqrt((v**2).sum())) / v_r,
        "v_peak_ratio": float(v.sum()) / v_r,
        "i_rms_ratio": float(np.sqrt((i**2).sum())) / i_r,
        "kvar_ratio": float((math.sqrt(3) * v * i).sum()) / q_r,
        "r_loss_kw": float(loss.sum()),
        "r_loss_fundamental_kw": float(loss[0]),
    }
    if filt.x_c2 is not None:
        x_c2 = rated.x_c2
        i2 = i * np.abs(filt.r / (filt._branch(hs) + filt.r))
        v2 = math.sqrt(3) * i2 * filt.x_c2 / hs
        v_rms2 = float(np.sqrt((v2**2).sum()))
        v_r2, q_r2 = c2_rating or (v_rms2, v_rms2**2 / x_c2)
        i_r2 = v_r2 / (math.sqrt(3) * x_c2)
        out |= {
            "c2_v_rated_kv": v_r2,
            "c2_q_rated_mvar": q_r2,
            "c2_v_rms_ratio": v_rms2 / v_r2,
            "c2_v_peak_ratio": float(v2.sum()) / v_r2,
            "c2_i_rms_ratio": float(np.sqrt((i2**2).sum())) / i_r2,
            "c2_kvar_ratio": float((math.sqrt(3) * v2 * i2).sum()) / q_r2,
        }
    out["over"] = [
        k
        for k, lim in (
            *DUTY_LIMITS.items(),
            *((f"c2_{k}", lim) for k, lim in DUTY_LIMITS.items()),
        )
        if k in out and not out[k] <= lim + 1e-9
    ]  # NaN is over
    out["verdict"] = "fail" if out["over"] else "pass"
    return out


def margin(h_r: float, orders, f_factor: float = 1.0) -> tuple[float, int]:
    """``(distance, order)``: the order whose content, at h f / f0, lies nearest to ``h_r``."""
    best = min((int(o) for o in orders), key=lambda o: (abs(h_r - o * f_factor), o))
    return abs(h_r - best * f_factor), best


def set_z(branches, hs) -> np.ndarray:
    """The parallel impedance (ohm) of a filter set's branches, all at one bus."""
    return 1.0 / sum(1.0 / b.z(hs) for b in branches)


def candidates(targets, buses) -> list:
    """
    The filter sets to try, lowest order first: for n = 1 .. len(targets), one branch on each of the
    n lowest ``targets`` (each tuned ``DETUNE`` below it), the total Mvar split equally. ``buses`` is
    ``[(name, vn_kv, f0, [total Mvar...])]`` in bus order; every step gives an all-single-tuned set
    and, when the lowest target is at most ``C_TYPE_MAX_ORDER``, a set whose lowest branch is a C-type.
    Ordered for the tie-break: total Mvar, then fewer branches, then bus order, then ``KINDS`` order of
    the lowest branch.
    """
    targets = sorted({int(t) for t in targets})
    out = []
    for n in range(1, len(targets) + 1):
        for b, (name, vn, f0, steps) in enumerate(buses):
            for q in steps:
                share = q / n
                tuned = [
                    single_tuned(name, vn, share, tuning_order(t), Q_SINGLE, f0)
                    for t in targets[:n]
                ]
                out.append((q, n, b, 0, tuple(tuned)))
                if targets[0] <= C_TYPE_MAX_ORDER:
                    low = c_type(name, vn, share, tuning_order(targets[0]), Q_CTYPE, f0)
                    out.append((q, n, b, 1, (low, *tuned[1:])))
    return [s for *_, s in sorted(out, key=lambda t: t[:4])]


# --- the design step: candidates judged with the filter in place ----------

#: At most this many branches, on the lowest triggered orders (assumed).
MAX_BRANCHES = 4
#: The C-type's tuned capacitor C2: its four IEEE 18 ratios (see ``duty``).
C2_KEYS = tuple(f"c2_{k}" for k in DUTY_LIMITS)
COLUMNS = (
    "candidate",
    "kind",
    "bus",
    "vn_kv",
    "q_mvar",
    "q_pct_of_i_l",
    "orders",
    "trigger",
    "branches",
    "f0_hz",
    "connection",
    "tdd_before_pct",
    "tdd_pct",
    "tdd_limit_pct",
    "worst_order",
    "tdd_verdict",
    "u_h_pct",
    "u_limit_pct",
    "u_order",
    "voltage_verdict",
    "sk_min_mva",
    "sk_max_mva",
    "h_p",
    "resonance_verdict",
    "v_rms_ratio",
    "v_peak_ratio",
    "i_rms_ratio",
    "kvar_ratio",
    *C2_KEYS,
    "duty_verdict",
    "r_loss_kw",
    "r_loss_fundamental_kw",
    "binding_corner",
    "verdict",
    "blocking",
    "not_judged",
    "assumed",
    "spectrum",
    "note",
    "label",
)
BRANCH_COLUMNS = (
    "candidate",
    "branch",
    "kind",
    "target_order",
    "h_n",
    "quality",
    "q_mvar",
    "x_c_ohm",
    "x_l_ohm",
    "x_c2_ohm",
    "r_ohm",
    "c_uf",
    "l_mh",
    "v_c1_kv",
    "v_rated_kv",
    "q_rated_mvar",
    "v_rms_ratio",
    "v_peak_ratio",
    "i_rms_ratio",
    "kvar_ratio",
    "c2_v_rated_kv",
    "c2_q_rated_mvar",
    *C2_KEYS,
    "duty_verdict",
    "r_loss_kw",
    "r_loss_fundamental_kw",
)
SCAN_COLUMNS = (
    "candidate",
    "corner",
    "corner_f",
    "case",
    "cap_state",
    "kind",
    "h_r",
    "f_hz",
    "z_peak_ohm",
    "nearest_order",
    "margin_h",
    "limit_h",
    "verdict",
)
NO_FILTER_NEEDED = "no filter needed"
#: A set that clears every resonance while IEEE 519 is unknown (no harmonic spectrum): never chosen.
FUNDAMENTAL_ONLY = "fundamental only"
INDICATIVE = (
    "indicative: the resonance is cleared; IEEE 519 and the harmonic duty are not evaluated "
    "(no harmonic spectrum); the duty covers the fundamental only"
)
#: Sources without inputs: the set is sized on the known ones, so its size and price are not final.
KNOWN_ONLY = "covers the known harmonic sources only, so its size and price are not final: no input for "
NONE_KNOWN = (
    "no harmonic source has inputs, so its size and price are not final: no input for "
)
SMALLEST_KNOWN = (
    "the smallest set that passes for the known sources, not a passing design"
)
#: A set over a limit at a fault level nobody stated: neither a pass nor a fail.
LEVEL_OPEN = "over a limit at the fault level in the Campus file, which is only assumed, so the set is not judged"
#: A set blocked by a resonance alone while a source has no inputs: neither a pass nor a fail.
RESONANCE_OPEN = "a resonance is too close, but a source without inputs can still move it, so the set is not judged"
SMALLEST_JUDGED = (
    "the smallest set that passes what could be judged, not a passing design"
)
SMALLEST_CLEARING = "the smallest resonance-clearing set, not a passing design"
#: A C-type's C2 rating is the screen's specification, not a verified unit (GK A ruling on H3, C1).
C2_SPEC = (
    "C2 rating (c2_v_rated_kv, c2_q_rated_mvar) sized by the screen (assumed): the C2 the vendor "
    "must meet, not a verified C2"
)
#: A re-scan |Z| minimum this close to a branch's own tuning is that branch, not a network resonance.
NOTCH_H = 0.2
OWN_NOTCH = "filter notch"
NOT_EVALUATED = "not evaluated"
DEMO_SPECTRUM = "demo spectrum"
VENDOR_SPECTRUM = "vendor"
#: IEEE 519 is unknown (no unit spectrum): the TDD and the harmonic duty are not evaluated.
NO_SPECTRUM = "none"
#: The campus declares no harmonic source (no load, generator, battery or converting Link): IEEE 519 is unknown.
NO_SOURCE = "no harmonic source is declared in the campus"


@dataclasses.dataclass
class Site:
    """
    What the design step reads (the campus driver builds it).

    ``units``, ``poc``, ``sk_mva`` (S_sc,min), ``i_l_mva``, ``vn_kv``, ``standard``, ``law`` and
    ``basis`` are ``current_tdd.tdd_table``'s; ``net``, ``poc_bus``, ``cases``, ``limit_h``,
    ``limit_assumed`` and ``scan_notes`` ``harmonic_scan.impedance_scan``'s. ``buses``:
    ``[(name, bus index, vn_kv, (r, x) ohm at f0 of the transformers from the PoC, or None)]``, the PoC
    first. ``background_pct``: a stored background's ``{h: U_h %}``, else empty. ``not_judged``: why no
    filter can be designed on this network, else empty. ``generation``: the site's generation that is
    no harmonic source (``tdd_table``'s ``generation_by_poc``).

    ``sk_max_mva``: the highest fault level, None when nobody stated it. ``sk_min_stated``: whether
    somebody stated ``sk_mva``, else it is only assumed. ``limits``: the grid code's harmonic
    voltage limits (``harmonics.Limits``). With any of them open, a set can fail but never pass.
    """

    units: object
    poc: str
    sk_mva: float | None
    i_l_mva: float | None
    vn_kv: float
    standard: str | None
    net: object
    poc_bus: int
    cases: dict
    buses: list
    law: str = "iec"
    basis: tuple = ()
    limit_h: float | None = None
    limit_assumed: bool = False
    scan_notes: tuple = ()
    generation: tuple = ()
    sk_max_mva: float | None = None
    sk_min_stated: bool = True
    limits: object = None
    background_pct: dict = dataclasses.field(default_factory=dict)
    not_judged: str = ""


@dataclasses.dataclass
class Design:
    #: COLUMNS: one per candidate set, or one status row. The duty ratios and ``r_loss_kw`` are the
    #: worst corner's; ``r_loss_fundamental_kw`` is the nominal corner's (zero for a C-type branch);
    #: both losses sum the branches. ``binding_corner``: a reject's first failing corner, else the
    #: corner nearest a limit over the TDD, the harmonic voltage, the resonance clearance and the duty.
    #: ``tdd_*`` and ``u_*`` are the nominal corner's, at the fault level nearest the limit; ``u_order`` is an
    #: order or "THD". ``not_judged``: why a set that fails nothing is not a pass.
    rows: object
    branches: object  # BRANCH_COLUMNS: each candidate's branches, nominal C, worst corner duty
    scan: object  # SCAN_COLUMNS: the re-scan's resonance rows per candidate and corner
    envelope: object  # harmonic_scan.ENVELOPE_COLUMNS of the chosen set, nominal C; empty without one
    chosen: tuple | None  # the chosen set's branches


def branch_corners(n: int) -> list:
    """
    ``[(C factor per branch, f / f0, label)]``: every ``CORNERS`` entry with all ``n`` branches
    together and, with more than one branch, each branch alone at each non-nominal corner (the
    others nominal), so a branch drifting against the others is judged and named.
    """
    out = [
        (
            (c,) * n,
            f,
            corner_label(c, f)
            if n == 1 or (c, f) == (1.0, 1.0)
            else f"all branches {corner_label(c, f)}",
        )
        for c, f in CORNERS
    ]
    if n > 1:
        for j in range(n):
            out += [
                (
                    tuple(c if i == j else 1.0 for i in range(n)),
                    f,
                    f"branch {j + 1} {corner_label(c, f)}",
                )
                for c, f in CORNERS[1:]
            ]
    return out


def corner_label(c: float, f: float) -> str:
    return "nominal" if (c, f) == (1.0, 1.0) else f"C {c - 1:+.0%}, f0 {f - 1:+.0%}"


def _sources(site):
    """``(i_h MVA per order, demo?)`` of the units that have inputs."""
    from gridspine.static import harmonics as hm

    known, demo = [], False
    for rec in site.units.to_dict("records"):
        mva, spectrum, source, missing = hm.unit_inputs(rec)
        if not missing:
            known.append((mva, spectrum))
            demo |= source.startswith("demo")
    return hm._i_h(known, site.law), demo


def _orders(site, i_h) -> list:
    """Every order a resonance is judged against: 6k +- 1, the spectra's and the background's."""
    from gridspine.static.harmonic_scan import characteristic_orders

    content = {int(h) for h, v in i_h.items() if v > 0} | {
        int(h) for h, v in site.background_pct.items() if v > 0
    }
    return sorted(characteristic_orders() | content)


def _positive(v) -> bool:
    try:
        return math.isfinite(float(v)) and float(v) > 0
    except (TypeError, ValueError):
        return False


def _status(verdict: str, note: str, tdd_before=None) -> dict:
    return dict.fromkeys(COLUMNS) | {
        "verdict": verdict,
        "note": note,
        "tdd_before_pct": tdd_before,
        "assumed": True,
        "label": LABEL,
    }


#: What the user does about a fault level nobody stated, where the filter is chosen.
NO_SK = (
    "The {end} fault level is not known: the number in the Campus file is only assumed. Enter your grid operator's "
    "figure there, under “{field} short-circuit power (MVA)”."
)
NO_SK_MAX = NO_SK.format(end="highest", field="Maximum")
NO_SK_MIN = NO_SK.format(end="lowest", field="Minimum")
NO_SK_BOTH = (
    "The lowest and the highest fault level are not known: the numbers in the Campus file are only assumed. Enter "
    "your grid operator's figures there, under “Minimum short-circuit power (MVA)” and “Maximum short-circuit power "
    "(MVA)”."
)
NO_ORDER_LIMIT = (
    "The grid code states no harmonic voltage limit for orders that the site emits ({orders}). Enter these limits in "
    "the grid code, or choose a grid code that has them."
)
NO_U_LIMITS = (
    "The grid code states no harmonic voltage limits, so the harmonic voltage is not judged. Enter them in the grid "
    "code, or choose a grid code that has them."
)
NOT_MEASURED = (
    "The measured background leaves out orders that the site emits ({orders}), so the harmonic voltage is not judged. "
    "Measure these orders and add them to the background harmonics."
)
#: A pass without a background record: the limits hold for everything at the PoC, not for the site alone.
NO_BACKGROUND = (
    "No background harmonics are entered, so only the site's own emission was judged against the harmonic voltage "
    "limits. Confirm it with a measurement at the connection point."
)
#: What an undecided limit reads, by the limit.
TOO_CLOSE = "The {limit} is too close to call over the range of fault levels."


def _has_limits(limits) -> bool:
    return limits is not None and bool(limits.thd_pct is not None or limits.orders_pct)


def _at_known_levels(site) -> Site:
    """
    The site with the fault levels somebody stated: an assumed end is no level to fail or pass at, so the
    other end stands for both. With neither stated, the assumed ``sk_mva`` stays, and nothing is decided at it.
    """
    cases = dict(site.cases)
    if not _positive(site.sk_max_mva):
        cases.pop("max", None)
        return dataclasses.replace(site, cases=cases or site.cases)
    if site.sk_min_stated:
        return site
    if "max" in cases:
        cases["min"] = cases["max"]
    return dataclasses.replace(site, cases=cases, sk_mva=float(site.sk_max_mva))


def _open_points(site, i_h) -> list:
    """Why a set of this site can fail but never pass, sources aside."""
    out = []
    no_max = not _positive(site.sk_max_mva)
    if no_max or not site.sk_min_stated:
        out.append(
            NO_SK_MIN if not no_max else NO_SK_MAX if site.sk_min_stated else NO_SK_BOTH
        )
    if not _has_limits(site.limits):
        out.append(NO_U_LIMITS)
    elif site.limits.orders_pct:
        bare = sorted(h for h in i_h if h not in site.limits.orders_pct)
        if bare:
            out.append(NO_ORDER_LIMIT.format(orders=", ".join(map(str, bare))))
    unmeasured = sorted(h for h in i_h if h not in site.background_pct)
    if site.background_pct and unmeasured:
        out.append(NOT_MEASURED.format(orders=", ".join(map(str, unmeasured))))
    return out


#: ``_voltage_before`` with nothing to judge.
NO_VOLTAGE = {
    "verdict": "unknown",
    "orders": [],
    "text": "",
    "background": [],
    "amplified": [],
}


def _voltage_before(site, site_z, i_h, sk_hi) -> dict:
    """
    The harmonic voltage without a filter over the fault levels: ``{verdict, orders to trigger on, text,
    background, amplified}``. ``background``: what the measured background alone puts over its limit;
    ``amplified``: the orders the plant does not emit that the site's own capacitors lift over it. Neither is a
    reason to buy a filter, so they trigger nothing and are named as the cause.
    """
    from gridspine.static import filter_range as rg

    lim, bg = site.limits, {int(h): v for h, v in site.background_pct.items()}
    orders = sorted({*i_h, *bg})
    if not _has_limits(lim) or not orders:
        return NO_VOLTAGE
    u, over = rg.voltage(
        site_z.terms(orders), orders, i_h, bg, lim, site.law, site.sk_mva, sk_hi
    )
    alone = [h for h, v in bg.items() if v > (lim.orders_pct or {}).get(h, math.inf)]
    thd_alone = lim.thd_pct is not None and (
        math.sqrt(sum(v * v for v in bg.values())) > lim.thd_pct
    )
    plant, plant_over = rg.voltage(
        site_z.terms(orders), orders, i_h, {}, lim, site.law, site.sk_mva, sk_hi
    )
    trigger = [h for h in over if h in i_h and (h not in alone or h in plant_over)]
    total_only = u.verdict == "fail" and not over and not thd_alone
    if not trigger and i_h and (total_only or plant.verdict == "fail"):
        # only the total is over: the plant's largest voltage first
        trigger = [max(i_h, key=lambda h: (h * i_h[h], -h))]
    return {
        "verdict": u.verdict,
        "orders": trigger,
        "text": f"harmonic {u.text}",
        "background": [
            *(f"order {h}" for h in sorted(alone)),
            *(["THD"] if thd_alone else []),
        ],
        "amplified": [f"order {h}" for h in over if h not in alone and h not in i_h],
    }


def _sweep(site, orders, limit, f_factor, filters=None, known=None) -> tuple:
    """The parallel resonances over the whole range of fault levels (``filter_range.swept_resonances``)."""
    from gridspine.static import filter_range as rg
    from gridspine.static import harmonic_scan as hs

    if not _positive(site.sk_max_mva):
        return "unknown", "", None
    vn = float(site.net.bus.at[site.poc_bus, "vn_kv"])
    (s1, rx1), (s0, rx0) = site.cases["max"], site.cases["min"]
    c1, c0 = hs.grid_c(vn, "max"), hs.grid_c(vn, "min")

    def peaks(study, case):
        r = study.resonance
        r = r[(r["kind"] == "parallel") & (r["case"] == case)]
        states = {str(s): [] for s in study.scan["cap_state"].unique()}
        for state, h in zip(r["cap_state"], r["h_r"]):
            states[str(state)].append(float(h))
        return {s: sorted(v) for s, v in states.items()}

    def scan(z):
        if known is not None and z in (0.0, 1.0):
            return peaks(known, "min" if z == 0.0 else "max")
        z_g = c0 / s0 + z * (c1 / s1 - c0 / s0)
        case = {"max": (c1 / z_g, rx0 + z * (rx1 - rx0))}
        return peaks(
            hs.impedance_scan(
                site.net, site.poc_bus, case, spectrum_orders=orders, filters=filters
            ),
            "max",
        )

    return rg.swept_resonances(scan, orders, f_factor, limit, hs.DH, hs.H_MAX)


def _triggers(tdd: dict, resonance) -> list:
    """
    ``[(order, why)]``: each failing IEEE 519 order (the worst, for a TDD-only fail), and each
    flagged resonance's nearest order. An order that fails only through the strict reading for
    sites with generation says so, and with it the branch that is bought for it.
    """
    from gridspine.static.current_tdd import READING_ONLY

    out = []
    if tdd["verdict"] == "fail":
        failing = tdd["failing_orders"] or [tdd["worst_order"]]
        only = tdd.get("reading_only_orders") or ()
        out += [
            (
                int(h),
                f"IEEE 519 fails at order {h}"
                + (f" {READING_ONLY}" if h in only else ""),
            )
            for h in failing
        ]
    for r in resonance[resonance["verdict"] == "flag"].itertuples(index=False):
        out.append(
            (
                int(r.nearest_order),
                f"{r.kind} resonance at h {r.h_r:.2f} near order {r.nearest_order}",
            )
        )
    return [t for t in out if t[0] >= 2]


def design(site: Site) -> Design:
    """
    Judge the candidate sets on the lowest ``MAX_BRANCHES`` triggered orders and choose the
    smallest total Mvar that passes at every corner (ties as ``candidates`` orders them).
    """
    import pandas as pd

    from gridspine.static import current_tdd as td
    from gridspine.static import filter_range as rg
    from gridspine.static import harmonic_scan as hs
    from gridspine.static import harmonics as hm

    def tdd(transfer=None, sk=None):
        table = td.tdd_table(
            site.units,
            {site.poc: site.sk_mva if sk is None else sk},
            {site.poc: site.i_l_mva},
            {site.poc: site.vn_kv},
            site.standard,
            law=site.law,
            basis=site.basis,
            transfer_by_poc=None if transfer is None else {site.poc: transfer},
            generation_by_poc={site.poc: site.generation},
        )
        if table.empty:  # no unit at all: IEEE 519 is unknown, never a pass
            return {"verdict": "unknown", "note": NO_SOURCE, "tdd_pct": None}
        return table.iloc[0].to_dict()

    empty = Design(
        pd.DataFrame(columns=list(COLUMNS)),
        pd.DataFrame(columns=list(BRANCH_COLUMNS)),
        pd.DataFrame(columns=list(SCAN_COLUMNS)),
        pd.DataFrame(columns=list(hs.ENVELOPE_COLUMNS)),
        None,
    )

    def status(verdict, note, tdd_before=None):
        return dataclasses.replace(
            empty,
            rows=pd.DataFrame(
                [_status(verdict, note, tdd_before)], columns=list(COLUMNS)
            ),
        )

    if site.not_judged:
        return status(NOT_EVALUATED, site.not_judged)

    site = _at_known_levels(site)
    known_level = site.sk_min_stated or _positive(site.sk_max_mva)
    i_h, demo = _sources(site)
    orders = _orders(site, i_h)
    scan_kw = dict(
        spectrum_orders=orders,
        spectrum_demo=demo,
        limit_h=site.limit_h,
        limit_assumed=site.limit_assumed,
        notes=site.scan_notes,
    )
    before = tdd()
    base = hs.impedance_scan(site.net, site.poc_bus, site.cases, **scan_kw)
    triggers = _triggers(before, base.resonance)
    open_points = _open_points(site, i_h)
    close_before = []  # undecided without a filter: a set is judged on its own
    limit = hs.DEFAULT_CLEARANCE_H if site.limit_h is None else float(site.limit_h)
    site_z = rg.SiteImpedance(
        site.net, site.poc_bus, [idx for _, idx, _, _ in site.buses]
    )
    if _positive(site.sk_mva):
        sk_hi = float(site.sk_max_mva) if _positive(site.sk_max_mva) else site.sk_mva
        if sk_hi < site.sk_mva:
            raise ContractError(
                f"harmonic filter: the highest fault level ({sk_hi:g} MVA) is below the lowest ({site.sk_mva:g} MVA)"
            )
        u_before = _voltage_before(site, site_z, i_h, sk_hi)
        if u_before["verdict"] == "unknown" and u_before["text"]:
            close_before.append(TOO_CLOSE.format(limit="harmonic voltage limit"))
        triggers += [
            (h, f"harmonic voltage over the limit at order {h}")
            for h in u_before["orders"]
        ]
        swept, path, near = _sweep(site, orders, limit, 1.0, known=base)
        if swept == "flag" and not (base.resonance["verdict"] == "flag").any():
            triggers.append((near, path))
        elif swept == "unknown" and path:
            close_before.append(TOO_CLOSE.format(limit="resonance clearance"))
    else:
        u_before = NO_VOLTAGE
    causes = [
        f"{what} is over the harmonic voltage limit ({', '.join(u_before[key])}): no filter is bought for that"
        for key, what in (
            ("background", "the background alone"),
            (
                "amplified",
                "the background, amplified by the site's own capacitor banks and cables,",
            ),
        )
        if u_before[key]
    ]
    partial = list(before.get("no_input_units") or [])
    # With some sources known and a limit to hold them to, a set is judged on those: it can fail, never pass.
    tdd_unknown = before["verdict"] == "unknown" and not (
        partial and i_h and before.get("tdd_limit_pct") is not None
    )
    if not triggers:
        if before["verdict"] == "unknown":
            return status(
                NOT_EVALUATED,
                f"not evaluated: IEEE 519 is unknown ({before['note']}) "
                "and no resonance flags",
            )
        if u_before["verdict"] == "fail":
            return status(
                NOT_EVALUATED,
                "; ".join(
                    [
                        f"not evaluated: {u_before['text']}",
                        *causes,
                        *([] if known_level else open_points),
                    ]
                ),
                before["tdd_pct"],
            )
        if open_points or close_before:
            return status(
                NOT_EVALUATED,
                "not evaluated: IEEE 519 passes and no resonance flags as far as known. "
                + " ".join([*open_points, *close_before]),
                before["tdd_pct"],
            )
        return status(
            NO_FILTER_NEEDED,
            "IEEE 519, the harmonic voltage limits and the resonance scan pass at every fault level"
            + ("" if site.background_pct else f". {NO_BACKGROUND}"),
            before["tdd_pct"],
        )
    if not _positive(site.i_l_mva):
        return status(
            NOT_EVALUATED,
            "not evaluated: no load behind the PoC (I_L) to size the filter against",
        )
    if not _positive(site.sk_mva):
        return status(NOT_EVALUATED, "not evaluated: no short-circuit level at the PoC")
    targets = sorted({h for h, _ in triggers})[:MAX_BRANCHES]
    trigger = "; ".join(why for h, why in sorted(set(triggers)) if h in targets)
    f0 = float(site.net.f_hz)
    steps = [frac * site.i_l_mva for frac in MVAR_STEPS]
    sets = candidates(targets, [(name, vn, f0, steps) for name, _, vn, _ in site.buses])
    where = {name: (idx, vn, z_tr) for name, idx, vn, z_tr in site.buses}
    notes = (
        [ASSUMED_NOTE]
        + ([DEMO_SPECTRUM] if demo else [])
        + (
            [
                f"IEEE 519 unknown before the filter ({before['note']}), so its TDD is not judged"
            ]
            if tdd_unknown
            else []
        )
        + (
            [(KNOWN_ONLY if i_h else NONE_KNOWN) + hm.name_list(partial)]
            if partial
            else []
        )
        + causes
        + open_points
    )
    if len({h for h, _ in triggers}) > MAX_BRANCHES:
        notes.append(f"branches on the lowest {MAX_BRANCHES} triggered orders only")
    rows, branch_rows, scans, chosen, chosen_env = [], [], [], None, None
    for k, branches in enumerate(sets):
        idx, vn, z_tr = where[branches[0].bus]
        row, b_rows, scan_rows, env = _judge(
            k,
            branches,
            idx,
            vn,
            z_tr,
            site,
            i_h,
            orders,
            tdd,
            tdd_unknown,
            partial,
            scan_kw,
            open_points,
            site_z,
        )
        row.update(
            orders=";".join(map(str, targets)),
            trigger=trigger,
            tdd_before_pct=before["tdd_pct"],
            q_pct_of_i_l=100.0 * row["q_mvar"] / site.i_l_mva,
            spectrum=DEMO_SPECTRUM
            if demo
            else (NO_SPECTRUM if tdd_unknown and not i_h else VENDOR_SPECTRUM),
            note="; ".join(notes),
        )
        if row["verdict"] == "pass" and chosen is None:
            row["verdict"], chosen, chosen_env = "chosen", branches, env
            if not site.background_pct:
                row["note"] += "; " + NO_BACKGROUND
        elif row["verdict"] == "unknown":
            if tdd_unknown and not row["blocking"]:
                row["note"] += "; " + INDICATIVE
            if row["blocking"]:
                row["note"] += "; " + (RESONANCE_OPEN if known_level else LEVEL_OPEN)
            elif not any(r["verdict"] == "unknown" and not r["blocking"] for r in rows):
                row["note"] += "; " + (
                    SMALLEST_CLEARING
                    if tdd_unknown
                    else SMALLEST_KNOWN
                    if partial
                    else SMALLEST_JUDGED
                )
        if any(b.x_c2 is not None for b in branches):
            row["note"] += "; " + C2_SPEC
        rows.append(row)
        branch_rows += b_rows
        scans += scan_rows
    if chosen is None:
        for row in rows:
            row["note"] += "; no candidate passes at every fault level"
    return Design(
        pd.DataFrame(rows, columns=list(COLUMNS)),
        pd.DataFrame(branch_rows, columns=list(BRANCH_COLUMNS)),
        pd.DataFrame(scans, columns=list(SCAN_COLUMNS)),
        empty.envelope
        if chosen_env is None
        else chosen_env.reindex(columns=list(hs.ENVELOPE_COLUMNS)),
        chosen,
    )


def _ratio(value, limit) -> float:
    """
    ``value / limit`` as a use of the limit; NaN or a missing value counts as over it, and a zero margin
    to a resonance as infinitely over.
    """
    if value is None or limit is None:
        return -math.inf
    if limit == 0 or value != value:
        return math.inf
    return value / limit


def branch_shares(branches, z_s, hs) -> list:
    """
    ``|I_branch / I_h|`` per branch: the set's share of the divider, ``|Z_s / (Z_set + Z_s)|``,
    split by ``|Z_set / Z_branch|``, with every branch in parallel.
    """
    z_set = set_z(branches, hs)
    to_set = np.abs(np.asarray(z_s) / (z_set + np.asarray(z_s)))
    return [to_set * np.abs(z_set / b.z(hs)) for b in branches]


def _divide_set(branches, z_s, hs):
    """``divide`` for a set of branches in parallel."""
    z_f = set_z(branches, hs)
    total = z_f + np.asarray(z_s)
    return np.abs(z_f / total), np.abs(np.asarray(z_s) / total)


#: The basis of the IEEE 519 rows with a set in place: with a filter the lowest fault level is not the worst.
EACH_LEVEL = (
    "every fault level from the lowest to the highest is held to its own Isc/IL row"
)
#: A fail below the maximum fault level on that level's own row alone.
LEVEL_READING = (
    "only because each fault level is held to its own Isc/IL row; IEEE 519 takes the row from the maximum "
    "short-circuit current"
)


def _duty_over_range(
    b, parts, hs_f, f, nominal, c2_rating, sk_lo, sk_hi, bound
) -> tuple[dict, bool]:
    """
    The duty at the worst single fault level, when every order's own worst together (``bound``) is over a limit.
    The flag is False when the range cannot be decided: then nothing is over, and the caller says it is not judged.
    """
    from gridspine.static import filter_range as rg

    limits = {**DUTY_LIMITS, **{f"c2_{k}": v for k, v in DUTY_LIMITS.items()}}

    def at(currents):
        return duty(
            b, dict(zip(hs_f, currents)), f, nominal=nominal, c2_rating=c2_rating
        )

    def use(currents):
        d = at(currents)
        return max(d[k] / lim for k, lim in limits.items() if k in d)

    w = rg.duty_use(use, parts, sk_lo, sk_hi)
    if w.verdict(1.0, 1e-9) == "unknown":
        return {**bound, "over": []}, False
    x = 1.0 / w.sk_mva
    i = sum(np.asarray(s) * getattr(t, name)(x)[:, 0] for t, name, s in parts)
    return at(i), True


def _judge(
    k,
    branches,
    idx,
    vn,
    z_tr,
    site,
    i_h,
    orders,
    tdd,
    tdd_unknown,
    partial,
    scan_kw,
    open_points,
    site_z,
):
    """One candidate set's row, its branch rows, its re-scan rows and its nominal envelope."""
    from gridspine.static import fault_range as fr
    from gridspine.static import filter_range as rg
    from gridspine.static import harmonic_scan as hs
    from gridspine.static.current_tdd import READING_ONLY

    sk_lo, sk_hi = site.sk_mva, site.sk_mva
    if _positive(site.sk_max_mva):
        sk_hi = float(site.sk_max_mva)
    strictest = bool(site.generation) or bool(
        "generation" in site.units.columns and site.units["generation"].eq(True).any()
    )
    limits = site.limits
    judge_u = _has_limits(limits)
    u_orders = sorted({*i_h, *(int(h) for h in site.background_pct)})
    background = {int(h): v for h, v in site.background_pct.items()}
    nominal_u, u_verdict, unjudged = None, "pass", list(open_points)
    known_level = _positive(site.sk_max_mva) or site.sk_min_stated

    def terms(bc, orders_, f):
        h_eff = np.asarray(orders_, dtype=float) * f
        r, x = z_tr or (0.0, 0.0)
        return fr.Terms(
            set_z(bc, h_eff), r * np.sqrt(h_eff) + 1j * h_eff * x, h_eff, vn
        )

    limit = hs.DEFAULT_CLEARANCE_H if site.limit_h is None else float(site.limit_h)
    hs_ = np.array(sorted(i_h), dtype=float)
    bg = {float(h): v for h, v in site.background_pct.items() if v > 0}
    duty_keys = (*DUTY_LIMITS, *C2_KEYS, "r_loss_kw")
    worst = [dict.fromkeys(duty_keys, -math.inf) for _ in branches]
    fundamental = [0.0] * len(branches)
    over = [False] * len(branches)
    c2_rating = [None] * len(branches)
    rescans, scan_rows, env = {}, [], None
    nominal_tdd, tdd_verdict, res_verdict, h_p = None, "pass", "clear", None
    blocking, use = [], {}
    for scales, f, label in branch_corners(len(branches)):
        bc = tuple(b.at_corner(c) for b, c in zip(branches, scales))
        nominal_corner = label == "nominal"
        use[label] = -math.inf
        # the TDD with the grid's share of each order, at every fault level
        if not tdd_unknown and len(hs_):
            behind = terms(bc, hs_, f)
            # the plant's current enters at the filter's bus or, on the grid's side of the transformer, at the PoC
            entries = [behind] + (
                [fr.Terms(behind.z_f + behind.z_tr, 0.0, behind.hs, vn)] if z_tr else []
            )
            c, entry = rg.worst_current(
                entries,
                [int(h) for h in hs_],
                i_h,
                site.i_l_mva,
                site.vn_kv,
                sk_lo,
                sk_hi,
                strictest,
            )
            if nominal_corner:
                share = entry.share(1.0 / c.sk_mva)[:, 0]
                nominal_tdd = tdd(dict(zip((int(h) for h in hs_), share)), c.sk_mva)
            if c.verdict == "fail":
                tdd_verdict = "fail"
                blocking.append(
                    f"{label}: IEEE 519 {c.text}"
                    + (
                        ""
                        if entry is behind
                        else " (the plant's current entering at the PoC)"
                    )
                    + (
                        ""
                        if not c.reading
                        else f" {READING_ONLY}"
                        if strictest
                        else f" ({LEVEL_READING})"
                    )
                )
            elif c.verdict == "unknown":
                unjudged.append(TOO_CLOSE.format(limit="current limit"))
            use[label] = max(use[label], c.use)
        # the harmonic voltage at the PoC, the plant's and what the set leaves of the background
        if i_h and judge_u:
            seen = site_z.terms(
                np.array(u_orders, dtype=float) * f, [(idx, b.z) for b in bc]
            )
            u, _ = rg.voltage(
                seen, u_orders, i_h, background, limits, site.law, sk_lo, sk_hi
            )
            if nominal_corner:
                nominal_u = u
            if u.verdict == "fail":
                u_verdict = "fail"
                blocking.append(f"{label}: harmonic {u.text}")
            elif u.verdict == "unknown":
                unjudged.append(TOO_CLOSE.format(limit="harmonic voltage limit"))
            use[label] = max(use[label], u.use)
        # each capacitor's duty: the plant's and the background's current into the set, split by branch
        # IEEE 519 unknown: the duty is the fundamental's only (GK A ruling (2)), background left out
        duty_orders = [] if tdd_unknown else sorted({*i_h, *(int(h) for h in bg)})
        d_terms = terms(bc, duty_orders, f) if duty_orders else None
        for j, (b, nominal) in enumerate(zip(bc, branches)):
            currents = {}
            if duty_orders:
                hs_f = d_terms.hs
                parts = rg.branch_current_parts(
                    d_terms,
                    np.abs(set_z(bc, hs_f) / b.z(hs_f)),
                    duty_orders,
                    i_h,
                    background,
                    vn,
                )
                # every order at its own worst fault level: no level loads the capacitor more
                currents = dict(zip(hs_f, rg.largest_currents(parts, sk_lo, sk_hi)))
            d = duty(b, currents, f, nominal=nominal, c2_rating=c2_rating[j])
            if nominal_corner and "c2_v_rated_kv" in d:
                c2_rating[j] = (d["c2_v_rated_kv"], d["c2_q_rated_mvar"])
            if duty_orders and d["over"] and sk_hi > sk_lo:
                d, decided = _duty_over_range(
                    b, parts, d_terms.hs, f, nominal, c2_rating[j], sk_lo, sk_hi, d
                )
                if not decided:
                    unjudged.append(TOO_CLOSE.format(limit="capacitor duty limit"))
            for key in duty_keys:
                if key in d:
                    worst[j][key] = max(worst[j][key], d[key])
            if nominal_corner:
                fundamental[j] = d["r_loss_fundamental_kw"]
            if d["over"]:
                over[j] = True
                blocking.append(
                    f"{label}: branch {j + 1} (order {b.h_n / (1 - DETUNE):.0f}) capacitor duty over "
                    f"IEEE 18 ({', '.join(d['over'])})"
                )
            use[label] = max(
                use[label],
                *(_ratio(d[key], lim) for key, lim in DUTY_LIMITS.items()),
                *(
                    _ratio(d[f"c2_{key}"], lim)
                    for key, lim in DUTY_LIMITS.items()
                    if f"c2_{key}" in d
                ),
            )
        # the re-scan with the set in, judged against every order with content at h f / f0
        if scales not in rescans:
            rescans[scales] = hs.impedance_scan(
                site.net,
                site.poc_bus,
                site.cases,
                filters=tuple((idx, b.z) for b in bc),
                **scan_kw,
            )
            if nominal_corner:
                env = rescans[scales].envelope
        notches = [b.tuned_order for b in bc]
        for r in rescans[scales].resonance.itertuples(index=False):
            m, order = margin(r.h_r, orders, f)
            verdict = hs.judge(m, limit)
            if r.kind == "series" and any(abs(r.h_r - n) <= NOTCH_H for n in notches):
                verdict = OWN_NOTCH  # the filter's own tuning, not a network resonance
            scan_rows.append(
                {
                    "candidate": k,
                    "corner": label,
                    "corner_f": f,
                    "case": r.case,
                    "cap_state": r.cap_state,
                    "kind": r.kind,
                    "h_r": r.h_r,
                    "f_hz": r.f_hz,
                    "z_peak_ohm": r.z_peak_ohm,
                    "nearest_order": order,
                    "margin_h": m,
                    "limit_h": limit,
                    "verdict": verdict,
                }
            )
            if verdict == OWN_NOTCH:
                continue
            if (
                nominal_corner
                and r.kind == "parallel"
                and r.h_r < branches[0].h_n
                and (h_p is None or r.h_r > h_p)
            ):
                h_p = float(r.h_r)
            use[label] = max(use[label], _ratio(limit, m))
            if verdict == "flag":
                res_verdict = "flag"
                blocking.append(
                    f"{label}: {r.kind} resonance at h {r.h_r:.2f} within {limit:g} of order {order}"
                )
        if res_verdict != "flag":
            swept, path, _ = _sweep(
                site,
                orders,
                limit,
                f,
                filters=tuple((idx, b.z) for b in bc),
                known=rescans[scales],
            )
            if swept == "flag":
                res_verdict = "flag"
                blocking.append(f"{label}: {path}")
            elif swept == "unknown" and path:
                unjudged.append(TOO_CLOSE.format(limit="resonance clearance"))
    b_rows = []
    for j, b in enumerate(branches):
        rating = duty(b, {})
        b_rows.append(
            {
                "candidate": k,
                "branch": j + 1,
                "kind": b.kind,
                "target_order": round(b.h_n / (1 - DETUNE)),
                "h_n": b.h_n,
                "quality": b.quality,
                "q_mvar": b.q_mvar,
                "x_c_ohm": b.x_c,
                "x_l_ohm": b.x_l,
                "x_c2_ohm": b.x_c2,
                "r_ohm": b.r,
                "c_uf": b.c_uf,
                "l_mh": b.l_mh,
                "v_c1_kv": b.v_c1_kv,
                "v_rated_kv": rating["v_rated_kv"],
                "q_rated_mvar": rating["q_rated_mvar"],
                **{key: None if v == -math.inf else v for key, v in worst[j].items()},
                "c2_v_rated_kv": None if c2_rating[j] is None else c2_rating[j][0],
                "c2_q_rated_mvar": None if c2_rating[j] is None else c2_rating[j][1],
                "r_loss_fundamental_kw": fundamental[j],
                "duty_verdict": "pass"
                if not over[j]
                else "fail"
                if known_level
                else "unknown",
            }
        )
    failed = bool(blocking)
    # A missing source only adds current, so a TDD or duty over its limit stays a fail. A resonance it can
    # still move, by an impedance or a filter of its own, so that alone decides nothing yet.
    undecided = (
        bool(partial)
        and not tdd_unknown
        and tdd_verdict == u_verdict == "pass"
        and not any(over)
    )
    # what one level alone passes is not a pass over a range nobody stated the end of
    whole = _positive(site.sk_max_mva) and site.sk_min_stated

    def judged(verdict, limit, *needs):
        """``verdict``, or unknown for a pass that is undecided or lacks what it needs, or a fail at no known level."""
        if not known_level:
            return "unknown"
        too_close = TOO_CLOSE.format(limit=limit) in unjudged
        if verdict in ("pass", "clear") and (too_close or not all((whole, *needs))):
            return "unknown"
        return verdict

    binding = blocking[0].split(": ")[0] if failed else max(use, key=lambda lb: use[lb])
    row = {
        "candidate": k,
        "kind": " + ".join(b.kind for b in branches),
        "bus": branches[0].bus,
        "vn_kv": vn,
        "q_mvar": sum(b.q_mvar for b in branches),
        "branches": len(branches),
        "f0_hz": branches[0].f0_hz,
        "connection": CONNECTION,
        "tdd_pct": None if nominal_tdd is None else nominal_tdd["tdd_pct"],
        "tdd_limit_pct": None if nominal_tdd is None else nominal_tdd["tdd_limit_pct"],
        "worst_order": None if nominal_tdd is None else nominal_tdd["worst_order"],
        "tdd_verdict": "unknown"
        if tdd_unknown
        else judged(tdd_verdict, "current limit", not partial),
        "u_h_pct": None if nominal_u is None else nominal_u.value,
        "u_limit_pct": None if nominal_u is None else nominal_u.limit,
        "u_order": None
        if nominal_u is None
        else ("THD" if nominal_u.order is None else nominal_u.order),
        "voltage_verdict": judged(
            u_verdict,
            "harmonic voltage limit",
            i_h,
            not partial,
            judge_u,
            not (background and set(i_h) - set(background)),
            not (judge_u and limits.orders_pct and set(i_h) - set(limits.orders_pct)),
        ),
        "sk_min_mva": site.sk_mva if site.sk_min_stated else None,
        "sk_max_mva": site.sk_max_mva if _positive(site.sk_max_mva) else None,
        "h_p": h_p,
        "resonance_verdict": judged(res_verdict, "resonance clearance"),
        **{key: max(w[key] for w in worst) for key in DUTY_LIMITS},
        **{
            key: None if (m := max(w[key] for w in worst)) == -math.inf else m
            for key in C2_KEYS
        },
        "r_loss_kw": sum(w["r_loss_kw"] for w in worst),
        "r_loss_fundamental_kw": sum(fundamental),
        "duty_verdict": judged("fail", "capacitor duty limit")
        if any(over)
        else (
            FUNDAMENTAL_ONLY if tdd_unknown else judged("pass", "capacitor duty limit")
        ),
        "binding_corner": binding,
        "verdict": "reject"
        if failed and known_level and not undecided
        else ("unknown" if tdd_unknown or partial or unjudged else "pass"),
        "blocking": "; ".join(blocking),
        "not_judged": " ".join(dict.fromkeys(unjudged)),
        "assumed": True,
        "label": LABEL,
    }
    return row, b_rows, scan_rows, env
