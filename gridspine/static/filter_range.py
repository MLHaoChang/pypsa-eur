"""
What a harmonic filter set is held to over the whole range of fault levels
(engine checks E6-02 and E6-06): current distortion, harmonic voltage, the
filter's own duty and resonance. ``fault_range`` gives the proof; this module
says what is summed and which limit applies. ``harmonic_filter`` calls it once
per candidate set and tolerance corner.

* **Current** (IEEE 519-2014): each level is held to the row of its own Isc/IL.
  The range is cut at the rows' edges, and an edge belongs to both neighbours, so
  a set is tested there on both rows. The standard takes the row from the maximum
  short-circuit current, so this is stricter below it; ``Finding.reading`` names a
  fail that rests on that alone. A filter behind the transformer is judged with the plant's current
  entering at its bus and at the connection point (``worst_current``).
* **Voltage** (the grid code's planning levels and THD): the grid's share of the
  plant's current through h U^2 / S, summed with the background by the IEC law. The
  site is one impedance behind the connection point (``SiteImpedance``): its cables and
  its capacitor banks, each state, are in it. The background is what that impedance leaves of
  the measured level, |Z_site| / |Z_site + j h U^2 / S|, which can be more than 1.
* **Duty** (IEEE 18): every order's largest current into each branch.
* **Resonance**: a parallel resonance moves one way with the fault level, so the
  peaks seen at both ends sweep the orders between them.

"""

from __future__ import annotations

import dataclasses
import math

import numpy as np

from gridspine.static import current_tdd as td
from gridspine.static import fault_range as fr
from gridspine.static import harmonic_scan as hs
from gridspine.static import harmonics as hm
from gridspine.static import series_caps as sc

TOL = 1e-9
#: Scans added between the two ends before a resonance's path is given up as not judged.
MAX_SPLITS = 6


@dataclasses.dataclass(frozen=True)
class Finding:
    """One limit over the range: ``use`` is the worst value as a share of its limit, at ``sk_mva``."""

    verdict: str  # pass, fail or unknown
    use: float
    sk_mva: float | None
    text: str = ""
    order: int | None = None  # None for a total (TDD, THD)
    value: float | None = None
    limit: float | None = None
    reading: bool = False


def _finding(w: fr.Worst, describe) -> Finding:
    return Finding(w.verdict(1.0, TOL), w.value, w.sk_mva, **describe(w.sk_mva))


def _worse(findings) -> Finding:
    """A fail before an unknown before a pass, then the highest use."""
    rank = {"fail": 2, "unknown": 1, "pass": 0}
    return max(findings, key=lambda f: (rank[f.verdict], f.use))


def _ratios(limits, total_limit):
    """The largest use of any order's limit and of the total's (None: no limit), for ``fr.worst``."""
    limits = np.array([math.inf if v is None else v for v in limits], dtype=float)[
        :, None
    ]

    def total(v):
        with np.errstate(divide="ignore", invalid="ignore"):
            each = np.where(v > 0, v / limits, 0.0).max(axis=0)
        if total_limit is None:
            return each
        return np.maximum(each, np.sqrt((v**2).sum(axis=0)) / total_limit)

    return total


def _describe(orders, limits, total_limit, at, name):
    """``describe(S)``: which order, or the total, uses most of its limit there."""

    def describe(sk):
        v = at(sk)
        uses = [
            0.0 if lim is None or x <= 0 else (x / lim if lim > 0 else math.inf)
            for x, lim in zip(v, limits)
        ]
        i = int(np.argmax(uses)) if uses else 0
        rss = float(np.sqrt((v**2).sum()))
        if total_limit is not None and (not uses or rss / total_limit >= uses[i]):
            return {
                "value": rss,
                "limit": total_limit,
                "text": f"{name[1]} {rss:.4g} % against {total_limit:g} % at {sk:.4g} MVA",
            }
        if not uses or limits[i] is None:
            return {}  # nothing here has a limit
        h = int(orders[i])
        return {
            "order": h,
            "value": float(v[i]),
            "limit": limits[i],
            "text": f"{name[0]} {v[i]:.4g} % against {limits[i]:g} % at order {h} and {sk:.4g} MVA",
        }

    return describe


def _segments(sk_min, sk_max, i_l, bounds):
    """``[(S from, S to, row index)]``: the range cut at the Isc/IL rows' edges, each edge in both parts."""
    edges = [b * i_l for b in bounds if sk_min < b * i_l < sk_max]
    cuts = [sk_min, *edges, sk_max]
    parts = [
        (a, b, td.band_index(math.sqrt(a * b) / i_l, bounds))
        for a, b in zip(cuts, cuts[1:])
    ]
    # a minimum on an edge belongs to the row below it too
    return [
        (sk_min, sk_min, i)
        for i, b in enumerate(bounds)
        if math.isclose(b * i_l, sk_min, rel_tol=1e-9)
    ] + parts


def current(
    terms: fr.Terms,
    orders,
    i_h,
    i_l: float,
    vn_kv: float,
    sk_min: float,
    sk_max: float,
    strictest: bool,
) -> Finding:
    """
    IEEE 519 with the set in. ``strictest``: the site has generation, so the first row holds throughout.
    ``reading`` on a fail: the row of the maximum fault level alone would pass it.
    """
    table = td.table_for(vn_kv)
    scale = np.array([100.0 * i_h[h] / i_l for h in orders])

    def run(segments):
        found = []
        for a, b, row in segments:
            band = table.rows[row]
            limits = [td.order_limit(h, band.odd) for h in orders]

            def at(sk):
                return scale * terms.share(1.0 / sk)[:, 0]

            w = fr.worst(
                _ratios(limits, band.tdd),
                [(terms, "share", scale)],
                a,
                b,
                limit=1.0,
                tolerance=TOL,
            )
            found.append(
                _finding(w, _describe(orders, limits, band.tdd, at, ("current", "TDD")))
            )
        return _worse(found)

    out = run(
        [(sk_min, sk_max, 0)]
        if strictest
        else _segments(sk_min, sk_max, i_l, table.bounds)
    )
    if out.verdict == "fail" and (strictest or sk_min < sk_max):
        standard = run([(sk_min, sk_max, td.band_index(sk_max / i_l, table.bounds))])
        out = dataclasses.replace(out, reading=standard.verdict == "pass")
    return out


def worst_current(entries, *args) -> tuple:
    """
    ``(Finding, terms)`` of ``current`` over ``entries``, the ``fr.Terms`` of each bus the plant's current may
    enter at: the worst of them.
    """
    found = [(current(terms, *args), terms) for terms in entries]
    worst = _worse([f for f, _ in found])
    return next((f, t) for f, t in found if f is worst)


class SiteImpedance:
    """
    Everything behind the connection point as one impedance per order: transformers, cables, series capacitors,
    capacitor banks and the set in place, without the grid. One value per capacitor state, as the scan steps them.
    ``source_buses``: where the plant's current may enter, the connection point and the filter buses.
    """

    def __init__(self, net, poc_bus: int, source_buses=()):
        self.net, self.poc_bus = net, poc_bus
        self.buses = list(dict.fromkeys([poc_bus, *source_buses]))
        self.vn_kv = float(net.bus.at[poc_bus, "vn_kv"])
        self.shunts = hs.switched_shunts(net)
        self.states, _ = hs.cap_states(self.shunts)
        self.series, _ = hs.branches(net, float(net.f_hz))
        self.caps = sc.series_branches(net)

    def terms(self, orders, filters=()) -> list:
        """
        ``[(capacitor state, fr.Terms, lifts)]`` at ``orders``, as the impedances see them. ``lifts``: per source
        bus, the voltage at the connection point against the same current entering there, ``|Z_transfer / Z_site|``
        per order. It is the same at every fault level, since the grid scales both.
        """
        orders = np.asarray(orders, dtype=float)
        # a 1 MVA grid keeps the network solvable; its own admittance is taken off again
        y_grid = 1.0 / (1j * orders * self.vn_kv**2)
        out = []
        for state in self.states:
            z = hs.z_poc(
                self.net,
                self.poc_bus,
                1.0,
                0.0,
                state,
                self.shunts,
                orders,
                self.series,
                "normal",
                self.caps,
                filters,
                read_buses=self.buses,
            )
            y = 1.0 / z[:, 0] - y_grid
            y = np.where(
                np.abs(y) < 1e-9 * np.abs(y_grid), 1e-9 * y_grid, y
            )  # nothing behind the point
            lifts = [
                np.abs(z[:, k] / z[:, 0])
                for k in range(z.shape[1])
                if not np.isnan(z[:, k]).any()
            ]
            out.append(
                (
                    hs.state_label(self.shunts, state),
                    fr.Terms(1.0 / y, 0.0, orders, self.vn_kv),
                    lifts,
                )
            )
        return out


def voltage(
    states,
    orders,
    i_h,
    background: dict,
    limits: hm.Limits,
    law: str,
    sk_min: float,
    sk_max: float,
):
    """
    The harmonic voltage at the PoC over the range, the worst of the capacitor ``states``
    (``SiteImpedance.terms``) and of the buses the plant's current may enter at. ``orders`` holds the plant's and
    the background's. Returns ``(Finding, over)``: ``over`` are the orders above their limit at the worst level or
    at either end, in any of them.
    """
    a = np.array([hm.alpha(h, law) for h in orders])
    emitted = np.array([i_h.get(h, 0.0) for h in orders])
    measured = np.array([background.get(h, 0.0) for h in orders])
    order_limits = [(limits.orders_pct or {}).get(h) for h in orders]
    judge = _ratios(order_limits, limits.thd_pct)
    found, over = [], set()
    for label, terms, lifts in states:
        left = measured * np.abs(terms.z_f + terms.z_tr)
        for lift in lifts:
            plant = np.where(emitted > 0, emitted * lift, 0.0)

            def total(u_plant, u_bg):
                return judge(
                    (u_plant ** a[:, None] + u_bg ** a[:, None]) ** (1.0 / a[:, None])
                )

            def at(sk, terms=terms, left=left, plant=plant):
                x = 1.0 / sk
                return (
                    (plant * terms.voltage(x)[:, 0]) ** a
                    + (left * terms.admittance(x)[:, 0]) ** a
                ) ** (1.0 / a)

            parts = [(terms, "voltage", plant), (terms, "admittance", left)]
            w = fr.worst(total, parts, sk_min, sk_max, limit=1.0, tolerance=TOL)
            f = _finding(
                w,
                _describe(orders, order_limits, limits.thd_pct, at, ("voltage", "THD")),
            )
            if label != "none":
                f = dataclasses.replace(f, text=f"{f.text} (capacitors {label})")
            found.append(f)
            for sk in (w.sk_mva, sk_min, sk_max):
                over |= {
                    h
                    for h, v, lim in zip(orders, at(sk), order_limits)
                    if lim is not None and v > lim * (1 + TOL)
                }
    return _worse(found), sorted(over)


def branch_current_parts(
    terms: fr.Terms, factor, orders, i_h, background: dict, vn_kv: float
):
    """
    ``fr.worst``'s terms of one branch's current (kA): the plant's and the background's. ``factor`` is
    ``|Z_set / Z_branch|`` per order.
    """
    root3 = math.sqrt(3) * vn_kv
    plant = np.array([i_h.get(h, 0.0) for h in orders]) * factor / root3
    bg = (
        np.array([background.get(h, 0.0) for h in orders])
        / 100.0
        * vn_kv
        / math.sqrt(3)
        * factor
    )
    return [(terms, "filter_share", plant), (terms, "admittance", bg)]


def largest_currents(parts, sk_min: float, sk_max: float) -> np.ndarray:
    """Each order's largest current anywhere in the range: no level has more in any order."""
    lo, hi = 1.0 / sk_max, 1.0 / sk_min
    return sum(np.asarray(s) * t.largest(name, lo, hi)[:, 0] for t, name, s in parts)


def duty_use(ratios_of, parts, sk_min: float, sk_max: float) -> fr.Worst:
    """The largest share of a capacitor's duty limits. ``ratios_of(currents per order)`` gives it at one point."""

    def total(plant, bg):
        i = plant + bg
        return np.array([ratios_of(i[:, j]) for j in range(i.shape[1])])

    return fr.worst(total, parts, sk_min, sk_max, limit=1.0, tolerance=TOL, rtol=0.02)


def swept_resonances(
    scan, orders, f_factor: float, limit_h: float, dh: float, h_max: float
) -> tuple:
    """
    ``(verdict, text, order)`` of the parallel resonances over the whole range, per capacitor state: ``flag`` where the
    path of one comes within ``limit_h`` of an order, ``unknown`` where a path cannot be followed, else ``clear``.

    ``scan(z)`` returns ``{cap state: [h_r of the parallel resonances, rising]}`` with the grid's impedance at the
    share ``z`` of the way from the weakest grid (0) to the strongest (1). A stronger grid moves every parallel
    resonance up, so it sweeps the orders between its places at the two ends. Two ends are paired only when no peak can have
    passed its neighbour; else the step is halved, so that one leaving at ``h_max``, or lost in the damping, is
    followed to where it was last seen.
    """
    flagged, lost, seen = [], [], {}

    def at_share(z):
        if z not in seen:
            seen[z] = scan(z)
        return seen[z]

    def crossed(state, x, y):
        near = [
            o
            for o in orders
            if max(x - o * f_factor, o * f_factor - y, 0.0) < limit_h - TOL
        ]
        return [(state, o, x, y) for o in near]

    def paths(a, b):
        """The pairs of one step, or None when they cannot be told apart."""
        if len(a) != len(b) or any(y < x - dh for x, y in zip(a, b)):
            return None
        if any(b[i] >= a[i + 1] for i in range(len(a) - 1)):
            return None  # far enough to be taken for the next one
        return list(zip(a, b))

    def last_step(a, b):
        """A step too short to halve: one that comes or goes there does so where it is seen."""
        rest, out = list(a), []
        for y in b:
            below = [x for x in rest if x <= y + dh]
            if below and y - below[-1] <= 1.0:
                rest.remove(below[-1])
                out.append((below[-1], max(y, below[-1])))
            else:
                out.append((max(y - dh, 1.0), y))
        return out + [(x, x + dh) for x in rest] if len(a) != len(b) else None

    def walk(state, z0, z1, a, b, left):
        pairs = paths(a, b)
        if (
            pairs is None
            and len(b) < len(a)
            and not b
            and not crossed(state, min(a), h_max)
        ):
            return  # wherever they went, no order was near
        if pairs is None and left:
            z = 0.5 * (z0 + z1)
            mid = at_share(z).get(state, [])
            walk(state, z0, z, a, mid, left - 1)
            walk(state, z, z1, mid, b, left - 1)
            return
        pairs = last_step(a, b) if pairs is None else pairs
        if pairs is None:
            lost.append(state)
            return
        for x, y in pairs:
            flagged.extend(crossed(state, x, y))

    weak, strong = at_share(0.0), at_share(1.0)
    for state in sorted(set(weak) | set(strong)):
        walk(state, 0.0, 1.0, weak.get(state, []), strong.get(state, []), MAX_SPLITS)
    if flagged:
        state, o, x, y = flagged[0]
        return (
            "flag",
            (
                f"parallel resonance between h {x:.2f} and h {y:.2f} over the fault levels, within "
                f"{limit_h:g} of order {o} (capacitors {state})"
            ),
            o,
        )
    if lost:
        return (
            "unknown",
            f"a resonance cannot be followed between the fault levels (capacitors {lost[0]})",
            None,
        )
    return "clear", "", None
