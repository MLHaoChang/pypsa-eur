# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Every hour of a campus, solved at once, to find the hours a study has to check
in full (E6-17).

A study that looks only at the hours of the most MW misses the worst reactive
hour: a battery that discharges at its rating has no Mvar left, and an empty
transformer lets the cables feed Mvar into the grid. ``solve_hours`` therefore
solves the load flow of every hour, in the intact campus and with each of the
parallel transformers out, as ``campus_flow.solve_cases`` does for one hour,
and repeats the reactive correction of ``campus_reactive.reactive_need``.
``worst_hours`` then names the hours that are worst in any quantity the study
judges or sizes from. The study solves those again and judges them, so what it
says holds for every hour.

All hours fit in one calculation because a campus net has one source and
otherwise only loads and units with a given P and Q: the admittance matrix is
the same for every hour, and Newton's method runs on all of them side by side.

Switches stand in their normal position in every hour, as in the study. Buses
that closed ones join are one. An hour with power at a bus without supply has
no figures (``without_supply``): the critical hours name it already.
"""

import copy
from dataclasses import dataclass

import numpy as np
import pandapower as pp
import pandas as pd
from scipy.sparse import csr_array

from gridspine.schema.contracts import ContractError
from gridspine.static.campus_compliance import PF_MIN_P_SHARE
from gridspine.static.campus_flow import P_TOL_MW, trafo_groups
from gridspine.static.campus_reactive import (
    _SUPPLIERS,
    ALWAYS_ON,
    ReactiveRequirement,
    _s_mva,
    compensation_bus,
)
from gridspine.static.switches import dead_buses, one_side, rated_currents
from gridspine.templates.grid_codes import q_band_at

DRAW, FEED = "max_reactive_draw", "max_reactive_feed"
HIGH, LOW = "max_voltage", "min_voltage"
LOADING, LOSSES = "max_loading", "max_losses"
INVERTERS = "max_inverter_reactive"
OUT_OF_RANGE = "outside_grid_code_power_range"
NO_SOLUTION = "no_load_flow_solution"
#: Why ``worst_hours`` picked an hour.
REASONS = (DRAW, FEED, INVERTERS, OUT_OF_RANGE, HIGH, LOW, LOADING, LOSSES, NO_SOLUTION)

#: The mark in a run's requirement: its worst hours were searched among all hours.
WORST_HOURS_RULE = "every-hour-1"

_TOL = 1e-10  # per unit
_ITER = 20
_BATCH = 2000  # hours at a time: the Jacobians of a batch are in memory together


class _Flow:
    """
    The load flow of a campus net for many hours. The buses are those of
    the reduced net; ``at`` finds the one of a pandapower bus that has supply.
    """

    def __init__(self, net, out=None):
        net = copy.deepcopy(net)
        for table in ("load", "sgen"):
            net[table][["p_mw", "q_mvar"]] = 0.0
        net.shunt["step"] = 0
        if out is not None:
            net.trafo.at[out, "in_service"] = False
        pp.runpp(net)
        internal = net._ppc["internal"]
        if "baseMVA" not in internal:
            # Every unit is at the PCC: pandapower has nothing to solve and keeps no matrices.
            bus = net._ppc["bus"]
            none, no_row = csr_array((len(bus), len(bus))), csr_array((0, len(bus)))
            internal = {
                "baseMVA": net._ppc["baseMVA"],
                "Ybus": none,
                "Yf": no_row,
                "Yt": no_row,
                "branch": np.empty((0, 2)),
                "branch_is": np.zeros(len(net._ppc["branch"]), dtype=bool),
                "ref": np.arange(len(bus)),
                "V": bus[:, 7].real.astype(complex),
            }
        self.base = float(internal["baseMVA"])
        self.y = internal["Ybus"].toarray()
        self.yf, self.yt = internal["Yf"].toarray(), internal["Yt"].toarray()
        self.ends = internal["branch"][:, :2].real.astype(int)
        dead = dead_buses(net)
        lookup = net._pd2ppc_lookups["bus"]
        self.at = {int(b): int(lookup[b]) for b in net.bus.index if b not in dead}
        live = np.flatnonzero(internal["branch_is"])
        row = {int(b): i for i, b in enumerate(live)}
        self.branches = {}
        for table, (first, _) in net._pd2ppc_lookups["branch"].items():
            for i, name in enumerate(net[table]["name"].astype(str)):
                if first + i in row:
                    self.branches[(table, name)] = row[first + i]
        self.ref = np.asarray(internal["ref"], dtype=int)
        self.rest = np.setdiff1d(np.arange(len(self.y)), self.ref)
        self.v_ref = internal["V"][self.ref]

    def solve(self, s, shunt=None):
        """
        The voltages, per unit, per hour and bus, for the injections ``s``
        in MVA. ``shunt``: the Mvar per bus that switched banks supply at 1 pu,
        for all these hours. NaN where there is no solution.
        """
        y = self.y
        if shunt is not None:
            y = y + np.diag(1j * np.asarray(shunt) / self.base)
        out = np.empty((len(s), len(y)), dtype=complex)
        for i in range(0, len(s), _BATCH):
            out[i : i + _BATCH] = self._newton(s[i : i + _BATCH] / self.base, y)
        return out

    def _newton(self, s, y):
        rest, ref = self.rest, self.ref
        v = np.empty((len(s), len(y)), dtype=complex)
        v[:, ref] = self.v_ref
        if not len(rest):
            return v
        yr = y[np.ix_(rest, rest)]
        feed = y[np.ix_(rest, ref)] @ self.v_ref
        v[:, rest] = np.linalg.solve(yr, -feed)
        x, want, left = v[:, rest], s[:, rest], np.arange(len(s))
        n = len(rest)
        bad = np.ones(len(s), dtype=bool)
        with np.errstate(all="ignore"):
            for _ in range(_ITER):
                current = x[left] @ yr.T + feed
                gap = x[left] * np.conj(current) - want[left]
                size = np.abs(gap).max(axis=1)
                bad[left[size < _TOL]] = False
                go = (size >= _TOL) & np.isfinite(size)
                left, current, gap = left[go], current[go], gap[go]
                if not len(left):
                    break
                own = np.einsum("hi,ij->hij", np.conj(current), np.eye(n))
                across = x[left][:, :, None] * np.conj(yr)
                d_re, d_im = own + across, 1j * (own - across)
                jac = np.block([[d_re.real, d_im.real], [d_re.imag, d_im.imag]])
                rhs = -np.concatenate([gap.real, gap.imag], axis=1)[:, :, None]
                try:
                    step = np.linalg.solve(jac, rhs)[:, :, 0]
                except np.linalg.LinAlgError:  # one of them is singular
                    step = (np.linalg.pinv(jac) @ rhs)[:, :, 0]
                x[left] += step[:, :n] + 1j * step[:, n:]
        x[bad] = np.nan
        v[:, rest] = x
        v[bad] = np.nan
        return v

    def pcc(self, v, s):
        """The power the grid supplies, MVA per hour: P + jQ."""
        ref = self.ref
        return (v[:, ref] * np.conj(v @ self.y[ref].T) * self.base - s[:, ref]).sum(
            axis=1
        )


@dataclass(frozen=True)
class CampusHours:
    """
    What ``solve_hours`` found, one row per hour in every table, in the
    order of ``at``. NaN: no load-flow solution.
    """

    at: pd.DataFrame  # period, hour
    need_mw: (
        np.ndarray
    )  # drawn from the grid, losses left out: known without a solution
    p_mw: np.ndarray  # drawn from the grid, losses included
    q0_mvar: np.ndarray  # drawn from the grid with every inverter at Q = 0
    q_own_mvar: np.ndarray  # after the campus's own equipment has corrected it
    q_inverters_mvar: np.ndarray  # the inverters' part of that
    q_comp_mvar: np.ndarray  # what is still to be bought (+ capacitive)
    losses_mw: np.ndarray
    highest_pu: dict  # {case: [per hour]}, one per voltage level and one for the PCC
    lowest_pu: dict
    loading: dict  # {case: [per hour]}: MVA of a transformer or a group, else a current in per unit
    #: Units with power on buses without supply: no figures, and no load flow was tried.
    without_supply: np.ndarray = False

    @property
    def unsolved(self) -> dict:
        """
        ``{case: per hour}``: no load-flow solution; "correction": none
        once the campus's own equipment or the compensation has acted.
        """
        tried = ~np.asarray(self.without_supply)
        out = {case: np.isnan(v[0]) & tried for case, v in self.highest_pu.items()}
        after = np.isnan(self.q_own_mvar) | np.isnan(self.q_comp_mvar)
        return {**out, "correction": after & ~out["intact"] & tried}


def solve_hours(
    campus, hourly: pd.DataFrame, req: ReactiveRequirement, tol: float = 0.01
) -> CampusHours:
    """Every hour of ``hourly``, as ``solve_cases`` and ``reactive_need`` find it one by one."""
    units, net = campus.units, campus.net
    wide = hourly.pivot(index=["period", "hour"], columns="unit_id")
    p, on = (
        wide[c].reindex(columns=units.index).to_numpy(dtype=float)
        for c in ("p_mw", "status")
    )
    gaps = np.isnan(p).any(axis=0) | np.isnan(on).any(axis=0)
    if gaps.any():
        raise ContractError(
            f"hours without a row for campus unit(s) {sorted(units.index[gaps])}"
        )
    p = np.where(on == 1, p, 0.0)

    flow = _Flow(net)
    where = {
        str(n): int(b)
        for t in ("load", "sgen", "shunt")
        for n, b in zip(net[t]["name"], net[t]["bus"])
    }
    names = dict(zip(net.bus["name"].astype(str), net.bus.index))
    n_bus = len(flow.y)
    own_mva = {int(b): np.zeros(len(p), dtype=complex) for b in net.bus.index}
    head = np.zeros((len(p), n_bus))
    cut = np.zeros(
        len(p), dtype=bool
    )  # taking out one of two in parallel cuts nothing more off
    for j, (uid, u) in enumerate(units.iterrows()):
        bus = where[str(uid)]
        if u["kind"] == "load":
            draw = np.maximum(-p[:, j], 0.0)
            own_mva[bus] -= draw * (1 + 1j * np.tan(np.arccos(float(u["pf"]))))
        else:
            own_mva[bus] += p[:, j]
        if bus not in flow.at:
            cut |= np.abs(p[:, j]) > P_TOL_MW
        elif u["kind"] in _SUPPLIERS:
            runs = (on[:, j] == 1) & (
                (u["kind"] in ALWAYS_ON) | (np.abs(p[:, j]) > 1e-9)
            )
            left = np.sqrt(np.maximum(_s_mva(u) ** 2 - p[:, j] ** 2, 0.0))
            head[:, flow.at[bus]] += np.where(runs, left, 0.0)
    s = np.zeros((len(p), n_bus), dtype=complex)
    for bus, node in flow.at.items():
        s[:, node] += own_mva[bus]
    s[cut] = np.nan
    stat, ladders = np.zeros(n_bus), {1.0: [], -1.0: []}
    comp = getattr(campus, "compensation", None)
    for name, c in comp.iterrows() if comp is not None else ():
        bus, q = flow.at.get(where[str(name)]), float(c["q_mvar"])
        if bus is None:  # what stands without supply gives the connection point nothing
            continue
        if c["kind"] == "statcom":
            stat[bus] += q
        else:
            steps = int(c["steps"])
            sign = 1.0 if c["kind"] == "capacitor_bank" else -1.0
            ladders[sign] += [(bus, q / steps)] * steps

    pcc_bus = int(net.ext_grid["bus"].iloc[0])
    pcc = flow.at[pcc_bus]
    levels = [
        {flow.at[i] for i in rows.index if i in flow.at} - {pcc}
        for _, rows in net.bus.groupby("vn_kv")
    ]
    levels = [[pcc], *(sorted(level) for level in levels if level)]
    rated = rated_currents(campus) if getattr(campus, "switches", None) else {}
    sides = {
        contact: buses
        for contact, buses in (one_side(net) if rated else {}).items()
        if contact.split("~")[0] in rated
    }
    joins = {
        (table, str(row["name"])): (int(row[a]), int(row[b]))
        for table, a, b in (
            ("trafo", "hv_bus", "lv_bus"),
            ("line", "from_bus", "to_bus"),
            ("impedance", "from_bus", "to_bus"),
        )
        for _, row in (net[table].iterrows() if sides else ())
    }
    highest, lowest, loading = {}, {}, {}
    cases = {"intact": flow}
    idx = dict(zip(net.trafo["name"].astype(str), net.trafo.index))
    for members in trafo_groups(campus).values():
        for name in members if len(members) > 1 else ():
            cases[f"N-1:{name}"] = _Flow(net, out=idx[name])
    for case, f in cases.items():
        v = f.solve(s)
        vm = np.abs(v)
        highest[case] = [vm[:, level].max(axis=1) for level in levels]
        lowest[case] = [vm[:, level].min(axis=1) for level in levels]
        mva = {}
        loading[case] = []
        for (table, name), row in f.branches.items():
            i_from, i_to = np.abs(v @ f.yf[row]), np.abs(v @ f.yt[row])
            loading[case].append(np.maximum(i_from, i_to))
            if table == "trafo":
                mva[name] = np.abs(v[:, f.ends[row, 0]]) * i_from * f.base
        loading[case] += mva.values()
        for (
            side
        ) in sides.values():  # what the buses behind a contact draw flows through it
            power = -sum(own_mva[b] for b in side)
            for element, row in f.branches.items():
                for bus, node, y in zip(joins[element], f.ends[row], (f.yf, f.yt)):
                    if bus in side:
                        power = power + v[:, node] * np.conj(v @ y[row]) * f.base
            loading[case].append(np.abs(power / v[:, f.at[min(side)]]) / f.base)
        if case == "intact":
            grid = f.pcc(v, s)
            for members in trafo_groups(campus).values():
                if any(m in mva for m in members):
                    loading[case].append(sum(mva[m] for m in members if m in mva))

    q0, lim = grid.imag, req.q_limit_mvar
    own, inverters, bought = q0.copy(), np.zeros(len(s)), np.zeros(len(s))
    at_comp = flow.at[names[compensation_bus(campus)]]
    for sign, ladder in ladders.items():
        at = np.flatnonzero(sign * q0 > lim + tol)
        if len(at):
            own[at], inverters[at], bought[at] = _corrected(
                flow,
                s[at],
                head[at],
                stat,
                ladder,
                at_comp,
                sign,
                sign * lim,
                q0[at],
                tol,
            )
    bought[np.isnan(q0)] = inverters[np.isnan(q0)] = np.nan
    return CampusHours(
        wide.index.to_frame(index=False),
        -s.real.sum(axis=1),
        grid.real,
        q0,
        own,
        inverters,
        bought,
        grid.real + s.real.sum(axis=1),
        highest,
        lowest,
        loading,
        cut,
    )


def _corrected(flow, s, head, stat, ladder, at_comp, sign, edge, q0, tol, max_iter=30):
    """
    The Mvar at the PCC after the campus's own equipment, the inverters'
    part of it, and what then remains to be bought at ``at_comp``, for hours beyond the band's
    ``edge``. The steps are those of ``reactive_need``.
    """
    total_head, total_stat = head.sum(axis=1), stat.sum()
    cap = total_head + total_stat
    share = np.divide(
        head,
        total_head[:, None],
        out=np.zeros_like(head),
        where=total_head[:, None] > 0,
    )
    stat_share = stat / total_stat if total_stat > 0 else stat
    banks = np.zeros(
        (len(ladder) + 1, len(stat))
    )  # Mvar at 1 pu with the first k steps in
    for k, (bus, q) in enumerate(ladder, start=1):
        banks[k] = banks[k - 1]
        banks[k, bus] += sign * q

    def solve(target, at, k, buy=0.0):
        """
        The exchange of the hours ``at`` with ``target`` Mvar asked of their
        inverters, then their STATCOMs, and ``buy`` Mvar more at ``at_comp``.
        """
        q_inv = np.clip(target, -total_head[at], total_head[at])
        q_stat = np.clip(target - q_inv, -total_stat, total_stat)
        q = q_inv[:, None] * share[at] + q_stat[:, None] * stat_share
        q[:, at_comp] += buy
        out = np.full(len(at), np.nan)
        for step in np.unique(k):
            here = np.flatnonzero(k == step)
            put = s[at[here]] + 1j * q[here]
            out[here] = flow.pcc(flow.solve(put, banks[step]), put).imag
        return out, q_inv, q_inv + q_stat

    def settle(target, at, k, one_way=False):
        """Iterate the inverters and STATCOMs onto the edge, or to their limit."""
        q_now, target, left = (
            np.full(len(at), np.nan),
            target.copy(),
            np.arange(len(at)),
        )
        inv_now = q_now.copy()
        for _ in range(max_iter):
            if one_way:  # back off, never past zero
                target = sign * np.maximum(sign * target, 0.0)
            q, inv, supplied = solve(target[left], at[left], k[left])
            q_now[left], inv_now[left] = q, inv
            err = q - edge
            at_limit = (np.abs(supplied) >= cap[at[left]] - 1e-12) & (err * sign > 0)
            stop = (np.abs(err) <= tol) | np.isnan(q) | at_limit
            left = left[~stop]
            if not len(left):
                break
            target[left] += err[~stop]
        return q_now, inv_now

    every, steps = np.arange(len(s)), np.zeros(len(s), dtype=int)
    out, inverters = settle(q0 - edge, every, steps)
    at = every[np.abs(out - edge) > tol] if ladder else every[:0]
    if len(at):
        full = sign * cap[at]
        q_best, _, _ = solve(full, at, steps[at])
        best, left = (
            np.maximum(np.abs(q_best) - abs(edge) - tol, 0.0),
            np.arange(len(at)),
        )
        for k in range(1, len(ladder) + 1):
            q, _, _ = solve(full[left], at[left], np.full(len(left), k))
            d = np.maximum(np.abs(q) - abs(edge) - tol, 0.0)
            better = d < best[left]
            stop = (d == 0.0) | (d > best[left]) | np.isnan(d)
            steps[at[left[better]]], best[left[better]] = k, d[better]
            q_best[left[better]] = q[better]
            q_best[left[np.isnan(d)]] = (
                np.nan
            )  # a step without a solution ends the correction
            left = left[~stop]
            if not len(left):
                break
        out[at], inverters[at] = settle(
            full + q_best - edge, at, steps[at], one_way=True
        )
        out[at[np.isnan(q_best)]] = np.nan

    buy = np.where(np.isnan(out), np.nan, 0.0)
    at = every[sign * (out - edge) > tol]
    q = out[at]
    for _ in range(max_iter):
        if not len(at):
            break
        buy[at] += q - edge
        q, _, _ = solve(sign * cap[at], at, steps[at], buy[at])
        buy[at[np.isnan(q)]] = np.nan
        go = np.abs(q - edge) > tol
        at, q = at[go], q[go]
    return out, inverters, buy


def worst_hours(
    hours: CampusHours, req: ReactiveRequirement, profile: dict, p_ref: float, k: int
) -> pd.DataFrame:
    """
    ``period``, ``hour``, ``reasons`` (a list): per period, the hours that
    are worst in what the study judges or sizes from.

    Mvar drawn and Mvar fed in, each for importing and for exporting hours: the
    most as it is, the ``k`` hours that need the most compensation, the one that
    stays furthest outside the band after the campus's own equipment, and the
    worst before and after correction against each limit of the grid code that
    follows the hour's MW (``q_capability_pq``, the power factor). In every
    case: the highest and the lowest voltage, per voltage level and at the PCC,
    and the most loaded hour of every branch and transformer group. The most
    losses. Every hour with a case that has no solution: the study says so.
    """
    lim = req.q_limit_mvar
    reasons: dict[tuple, list] = {}
    keys = [(int(a), int(b)) for a, b in hours.at.itertuples(index=False)]
    periods = hours.at["period"].to_numpy()

    def note(i, reason):
        if reason not in reasons.setdefault(keys[i], []):
            reasons[keys[i]].append(reason)

    def pick(value, reason, where=True, n=1):
        """The ``n`` hours of each period with the largest ``value``, the first of equal ones."""
        value = np.where(where, np.round(value, 9), np.nan)
        for period in np.unique(periods):
            at = np.flatnonzero((periods == period) & ~np.isnan(value))
            for i in at[np.argsort(-value[at], kind="stable")][:n]:
                note(i, reason)

    p, q0, own = hours.p_mw, hours.q0_mvar, hours.q_own_mvar
    after = np.clip(own, -lim, lim)  # what is still missing is bought, up to the edge
    with np.errstate(invalid="ignore", divide="ignore"):
        for side in (p >= 0, p < 0):
            for reason, sign in ((DRAW, 1.0), (FEED, -1.0)):
                pick(sign * q0, reason, side & (sign * q0 > 0))
                need = sign * hours.q_comp_mvar
                pick(need, reason, side & (need > 0), k)
                pick(sign * own, reason, side & (sign * own > lim))
        pick(np.abs(hours.q_inverters_mvar), INVERTERS, hours.q_inverters_mvar != 0)
        band = profile.get("q_capability_pq")
        if band is not None:
            edges = [q_band_at(band, x / p_ref) if x == x else None for x in p]
            outside = np.array([e is None for e in edges])
            pick(np.zeros(len(p)), OUT_OF_RANGE, outside & ~np.isnan(p))
            lo, hi = (
                np.array([np.nan if e is None else e[i] * p_ref for e in edges])
                for i in (0, 1)
            )
            for q in (q0, after):
                pick(q - hi, DRAW)
                pick(lo - q, FEED)
        for key, reason, sign in (
            ("pf_min_lagging", DRAW, 1.0),
            ("pf_min_leading", FEED, -1.0),
        ):
            for q in (q0, after) if key in profile else ():
                short = float(profile[key]["value"]) - np.abs(p) / np.hypot(p, q)
                pick(
                    short,
                    reason,
                    (sign * q > 0) & (np.abs(p) >= PF_MIN_P_SHARE * p_ref),
                )
        pick(hours.losses_mw, LOSSES)
        for case, highest in hours.highest_pu.items():
            for value in highest:
                pick(value, HIGH)
            for value in hours.lowest_pu[case]:
                pick(-value, LOW)
            for value in hours.loading[case]:
                pick(value, LOADING, value > 0)
    for unsolved in hours.unsolved.values():
        pick(np.abs(hours.need_mw), NO_SOLUTION, unsolved, k)
    return pd.DataFrame(
        [
            {"period": a, "hour": b, "reasons": reasons[(a, b)]}
            for a, b in sorted(reasons)
        ],
        columns=["period", "hour", "reasons"],
    )
