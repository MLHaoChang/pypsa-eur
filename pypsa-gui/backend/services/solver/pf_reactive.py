# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Keep the AC power flow within the reactive limits of the generators (engine check E2-21).

PyPSA holds the voltage at a generator's bus with as much reactive power as that takes. A real machine gives no more
than it can: at its limit its reactive power stands still and the voltage at its bus moves instead.

``run`` solves the flow as before. In each snapshot where the machines of a bus are beyond their limit it then fixes
them there and solves that snapshot again, until no bus is beyond a limit. A bus takes its voltage back when it could
hold it within the limits: at the maximum with a voltage above the set point, or at the minimum with one below it.

Two things stay as they were, and the caller names them: the bus that balances the grid, which has to hold its
voltage, and a snapshot for which no answer with the limits was found, which keeps the flow without them.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from services.period_utils import activity_mask

#: Mvar beyond a limit that counts as rounding.
TOL_MVAR = 0.01
#: p.u. between a voltage and its set point that counts as rounding.
_TOL_PU = 1e-6
#: Rounds of fixing and releasing before a snapshot counts as one without a settled answer.
_ROUNDS = 12
#: What a flow says of each snapshot.
_FIGURES = ("n_iter", "error", "converged")


def limits(n) -> dict[str, pd.Series]:
    """``{"max": Mvar per generator, "min": …}``, NaN where nobody stated one."""
    return {
        side: pd.to_numeric(n.generators[col], errors="coerce")
        if (col := f"q_{side}_mvar") in n.generators
        else pd.Series(np.nan, n.generators.index)
        for side in ("max", "min")
    }


def slack_buses(n) -> set[str]:
    return set(n.sub_networks["slack_bus"]) if "slack_bus" in n.sub_networks else set()


def holders(n, ok) -> pd.Series:
    """Which generators hold a voltage, in the flow that ``n`` carries; ``ok`` are the snapshots it solved."""
    gens = n.generators
    usable = gens["active"].astype(bool) & gens["bus"].map(n.buses["carrier"]).isin(
        ["", "AC"]
    )
    holds = usable & gens["control"].isin(["PV", "Slack"])
    # On a slack bus where none is set to hold the voltage, the flow takes one: the one with the reactive power.
    q_sum = n.generators_t.q.loc[ok].abs().sum().reindex(gens.index).fillna(0.0)
    for bus in slack_buses(n) - set(gens["bus"][holds]):
        there = q_sum[usable & (gens["bus"] == bus)]
        if there.max() > 0:
            holds[there.idxmax()] = True
    return holds


def by_bus(n, holds: pd.Series, snapshots):
    """``(bus, names, on, q, {"max": …, "min": …})`` per bus with a held voltage: its machines, which of them exist
    in each snapshot, their reactive power together and their limits together. They hold the voltage together: the flow
    gives the reactive power of all to one of them. One without a limit leaves its bus without one."""
    on = activity_mask(n, "Generator").loc[snapshots]
    sides = limits(n)
    for bus, group in (
        n.generators.index[holds].to_series().groupby(n.generators["bus"][holds])
    ):
        names = list(group)
        q = (
            n.generators_t.q.reindex(columns=names)
            .loc[snapshots]
            .fillna(0.0)
            .sum(axis=1)
        )
        total = {
            side: on[names]
            .mul(1.0)
            .mul(sides[side][names].fillna(sign * np.inf), axis=1)
            .fillna(0.0)
            .sum(axis=1)
            for side, sign in (("max", 1), ("min", -1))
        }
        yield str(bus), names, on[names], q, total


def solved(result, snapshots) -> np.ndarray:
    """Per snapshot whether every part of the grid is known to have converged."""
    # Imported here: ac_pf_service imports the modules of the flow.
    from services.ac_pf_service import _convergence_rows

    return np.array(
        [ok is True for ok in _convergence_rows(result, snapshots)], dtype=bool
    )


def _outputs(n) -> dict:
    """``{(component, attribute): frame}`` of what a flow writes."""
    out = {}
    for c in n.components:
        d = c.defaults
        for attr in d.index[
            d["status"].astype(str).str.startswith("Output") & d["varying"].astype(bool)
        ]:
            if isinstance(
                frame := c.dynamic.get(attr), pd.DataFrame
            ) and frame.index.equals(n.snapshots):
                out[c.name, attr] = frame.copy()
    return out


def _put_rows(n, tables: dict, rows) -> None:
    for (component, attr), kept in tables.items():
        now = n.c[component].dynamic[attr]
        cols = kept.columns.union(now.columns, sort=False)
        now = now.reindex(columns=cols)
        now.loc[rows] = kept.reindex(columns=cols).loc[rows].to_numpy()
        n.c[component].dynamic[attr] = now


class _Fixed:
    """The machines of some buses give a fixed reactive power while the flow runs: each its own limit, and one that
    isn't in ``there`` (not built yet, or retired) nothing. It has to be fixed too, or it would hold the voltage."""

    def __init__(self, n, pins: frozenset, machines: dict, there: frozenset):
        self.n, self.values = n, {}
        sides = limits(n)
        for bus, side in pins:
            for name in machines[bus]:
                self.values[name] = float(sides[side][name]) if name in there else 0.0

    def __enter__(self):
        gens, dyn = self.n.generators, self.n.generators_t
        names = list(self.values)
        self.control, self.q_set, self.dynamic = (
            gens["control"].copy(),
            gens["q_set"].copy(),
            dyn["q_set"],
        )
        gens.loc[names, "control"] = "PQ"
        gens.loc[names, "q_set"] = list(self.values.values())
        dyn["q_set"] = self.dynamic.drop(columns=names, errors="ignore")

    def __exit__(self, *_exc):
        self.n.generators["control"], self.n.generators["q_set"] = (
            self.control,
            self.q_set,
        )
        self.n.generators_t["q_set"] = self.dynamic


def nothing_kept() -> dict:
    """What the limits did, before any flow; `pf_seed.run_pf` adds to it.

    ``at_limit`` ``{snapshot: {bus: side}}``; ``unsettled``, the snapshots that keep the flow without limits;
    ``holds``, the machines that held a voltage; ``slacks``, the buses that balanced a part of the grid."""
    return {"at_limit": {}, "unsettled": [], "holds": set(), "slacks": set()}


def add(kept: dict, more: dict) -> None:
    kept["at_limit"].update(more["at_limit"])
    kept["unsettled"] += more["unsettled"]
    kept["holds"] |= more["holds"]
    kept["slacks"] |= more["slacks"]


def drop(kept: dict, snapshots) -> None:
    """Forget what the limits did in ``snapshots``: their flow turned out not to count."""
    gone = set(snapshots)
    kept["at_limit"] = {sn: p for sn, p in kept["at_limit"].items() if sn not in gone}
    kept["unsettled"] = [sn for sn in kept["unsettled"] if sn not in gone]


def run(n, pf, snapshots=None) -> tuple[object, dict]:
    """
    ``pf(snapshots)`` on ``snapshots`` (all by default), then again where a bus is beyond its limit. The same lines
    have to be in the grid in all of them.

    ``pf`` returns ``(result, seeded_by)`` and writes the flow into ``n``. The returned pair is that of the first run,
    with the figures of the later ones in their snapshots. The dict is `nothing_kept`'s, filled in.
    """
    snapshots = n.snapshots if snapshots is None else snapshots
    result, seeded_by = pf(snapshots)
    said = nothing_kept()
    open_ = snapshots[solved(result, snapshots)]
    # Which machines hold a voltage is settled by the run without limits; the slack buses are part of that.
    holds = holders(n, open_)
    said["holds"], said["slacks"] = set(holds.index[holds]), slack_buses(n)
    if open_.empty or all(s.isna().all() for s in limits(n).values()):
        return (result, seeded_by), said
    buses = sorted(set(n.generators["bus"][holds]) - slack_buses(n))
    holds &= n.generators["bus"].isin(buses)
    if not holds.any():
        return (result, seeded_by), said
    machines = {
        bus: list(names)
        for bus, names in n.generators.index[holds]
        .to_series()
        .groupby(n.generators["bus"][holds])
    }
    free = _outputs(n)
    first = {key: result[key].copy() for key in _FIGURES}
    exists = activity_mask(n, "Generator")[list(holds.index[holds])]
    controls = n.buses[["control", "generator"]].copy()
    target = n.get_switchable_as_dense("Bus", "v_mag_pu_set")[buses]
    pins = {sn: {} for sn in open_}
    failed = []
    for _ in range(_ROUNDS):
        wanted = _wanted(n, holds, open_, pins, target)
        changed = [sn for sn in open_ if wanted[sn] != pins[sn]]
        if not changed:
            break
        pins.update((sn, wanted[sn]) for sn in changed)
        groups: dict[tuple, list] = {}
        for sn in changed:
            there = frozenset(exists.columns[exists.loc[sn].to_numpy()])
            groups.setdefault((frozenset(pins[sn].items()), there), []).append(sn)
        for (pattern, there), rows in groups.items():
            index = n.snapshots[n.snapshots.isin(rows)]
            with _Fixed(n, pattern, machines, there):
                again, _seeded = pf(index)
            for key in _FIGURES:
                result[key].loc[index] = again[key].loc[index].to_numpy()
            failed += list(index[~solved(again, index)])
        open_ = open_[~open_.isin(failed)]
    else:
        failed += [
            sn
            for sn, want in _wanted(n, holds, open_, pins, target).items()
            if want != pins[sn]
        ]
    n.buses[["control", "generator"]] = (
        controls  # which bus holds a voltage, not who stood at a limit in the last run
    )
    if failed:
        rows = n.snapshots[n.snapshots.isin(failed)]
        _put_rows(n, free, rows)
        for key in _FIGURES:
            result[key].loc[rows] = first[key].loc[rows].to_numpy()
    said["unsettled"] = failed
    said["at_limit"] = {
        sn: pins[sn] for sn in snapshots if pins.get(sn) and sn not in set(failed)
    }
    return (result, seeded_by), said


def say(kept: dict, phase) -> None:
    """What the limits did, as lines of the run's log."""
    if kept["at_limit"]:
        buses = sorted({bus for pins in kept["at_limit"].values() for bus in pins})
        phase(
            f"AC PF: machines stand at a reactive limit in {len(kept['at_limit'])} snapshot(s), so the voltage "
            f"moves there (bus {', '.join(buses[:5])}{'...' if len(buses) > 5 else ''})."
        )
    if kept["unsettled"]:
        phase(
            "AC PF: found no flow that keeps every machine within its reactive limits in "
            f"{len(kept['unsettled'])} snapshot(s); they are solved without the limits."
        )


def _wanted(n, holds, snapshots, pins: dict, target) -> dict:
    """``{snapshot: {bus: side}}``: which buses are to stand at a limit, by the flow that ``n`` carries."""
    want = {sn: dict(pins[sn]) for sn in snapshots}
    volts = n.buses_t.v_mag_pu
    for bus, _names, on, q, total in by_bus(n, holds, snapshots):
        for sn in snapshots[on.any(axis=1).to_numpy()]:
            side = pins[sn].get(bus)
            if side is None:
                if q[sn] - total["max"][sn] > TOL_MVAR:
                    want[sn][bus] = "max"
                elif total["min"][sn] - q[sn] > TOL_MVAR:
                    want[sn][bus] = "min"
                continue
            above = volts.at[sn, bus] - target.at[sn, bus]
            if above > _TOL_PU if side == "max" else above < -_TOL_PU:
                del want[sn][bus]
    return want
