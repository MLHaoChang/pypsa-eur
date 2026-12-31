# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The AC power flow of a project built in stages: one flow per investment period (issue 43, STAGED-AC-1).

PyPSA's flow counts every part in every period. ``solve`` runs it once per period, with only the parts that stand in
it (`inactive_parts.standing`) and on that period's snapshots. Slack, islands, the parts that no generator balances
and the open branches are found for each period. The periods' tables are then put together: a part that does not
stand reads 0 MW and 0 Mvar, a bus where nothing stands has no voltage.

A period that cannot be solved (a part needs power and nothing delivers it; a transformer of size 0 in a flow without
a solve) is refused by name. The others are solved. Its figures are empty and its snapshots count as not converged.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from services.period_utils import has_stages, is_multi_period
from services.solver import inactive_parts, pf_parts

#: The flow's own tables: power at every port, and the buses' voltage.
_FLOW_TABLE = re.compile(r"[pq]\d*|v_mag_pu|v_ang")
_VOLTAGE = ("v_mag_pu", "v_ang")
#: In ``n.meta`` once a staged project's flow ran per period. A stored flow of a staged project without it counted
#: every branch in every period (E3-11), and is not shown (`counted_every_period`).
BY_PERIOD = "ac_pf_by_period"
#: Least power (MW, Mvar) that counts as needed: more than a solve's rounding.
NEED_TOL = 1e-3


def periods(n) -> list[tuple[int, pd.Index]] | None:
    """``(period, its snapshots)`` of a project built in stages; None for one that one flow covers."""
    if not (is_multi_period(n) and has_stages(n)):
        return None
    level = n.snapshots.get_level_values(0)
    return [(int(p), n.snapshots[level == p]) for p in dict.fromkeys(level)]


def counted_every_period(n) -> bool:
    """Whether a flow stored with ``n`` is from before the flow ran per period, on a project built in stages."""
    return has_stages(n) and not n.meta.get(BY_PERIOD)


@dataclass
class Period:
    period: int
    hours: pd.Index
    #: Why the period was not calculated, or None.
    refused: str | None = None
    #: ``converged`` per snapshot: True, False, or None when the flow did not say.
    ok: list = field(default_factory=list)
    #: Parts that no generator balances (`pf_parts.solve`).
    parts: list = field(default_factory=list)
    #: ``{"bus", "generator"}`` per part that a generator balances.
    slacks: list = field(default_factory=list)
    #: The bus that balanced the part of the bus that ``slack`` picked.
    slack_bus: str | None = None


@dataclass
class Flow:
    periods: list[Period]
    seeded_by: list[str]
    #: Per bus, the bus that balanced its part, in the last period in which it stood.
    slack_of: pd.Series

    @property
    def ok(self) -> list:
        """``converged`` per snapshot, over the whole horizon."""
        return [ok for one in self.periods for ok in one.ok]


def _named(names, limit: int = 3) -> str:
    text = ", ".join(f"“{name}”" for name in names[:limit])
    return text + ("..." if len(names) > limit else "")


def _size_zero(n) -> str | None:
    """A flow without a solve takes a transformer's size as typed: 0 gives no impedance."""
    t = n.transformers
    names = list(
        t.index[t["active"].astype(bool) & ~(t["s_nom"] > 0) & (t["type"] == "")]
    )
    if not names:
        return None
    return f"Transformer {_named(names)} has size 0: enter a size."


def _need(n, buses, hours) -> tuple[float, float]:
    """The most MW and Mvar that loads and links take from ``buses`` in one of ``hours``."""
    mw = pd.Series(0.0, index=hours)
    mvar = pd.Series(0.0, index=hours)
    loads = n.loads.index[n.loads["active"].astype(bool) & n.loads["bus"].isin(buses)]
    if len(loads):
        mw += n.get_switchable_as_dense("Load", "p_set", hours)[loads].sum(axis=1)
        mvar += n.get_switchable_as_dense("Load", "q_set", hours)[loads].sum(axis=1)
    links = n.links[n.links["active"].astype(bool)]
    drawn = links.index[links["bus0"].isin(buses)]
    if len(drawn):
        mw += (
            n.get_switchable_as_dense("Link", "p_set", hours)[drawn]
            .clip(lower=0.0)
            .sum(axis=1)
        )
    return float(mw.abs().max()), float(mvar.abs().max())


def _dead_part(n, hours) -> str | None:
    """A part that needs power and has no generator, storage or link that delivers any."""
    delivered = pf_parts._delivered(n, hours)
    for part in pf_parts._parts(n):
        buses = part.buses_i()
        if delivered[buses].gt(0).any() or any(
            (df["bus"].isin(buses) & df["active"].astype(bool)).any()
            for df in (n.generators, n.storage_units, n.stores)
        ):
            continue
        mw, mvar = _need(n, buses, hours)
        if max(mw, mvar) > NEED_TOL:
            figures = f"{mw:.4g} MW" if mw > NEED_TOL else f"{mvar:.4g} Mvar"
            return (
                f"The part of the network around bus “{buses[0]}” needs up to {figures}, and no generator, "
                "storage or link in service delivers any."
            )
    return None


def _slack_units(n) -> list[dict]:
    """The generator that balances each part, as ``pf`` picks it."""
    out = []
    with inactive_parts._active_controls(n):
        for part in pf_parts._parts(n):
            units = part.c.generators.static
            if not units["active"].astype(bool).any():
                continue
            part.find_slack_bus()
            out.append(
                {"bus": str(part.slack_bus), "generator": str(part.slack_generator)}
            )
    return out


def _say_slacks(n, one: Period, sized_by_solve: bool, say) -> None:
    """Name the unit that balances each part and the most it gives, in the hours that solved. Marks ``over_size``."""
    hours = one.hours[[ok is True for ok in one.ok]]
    for slack in one.slacks:
        name = slack["generator"]
        slack["over_size"] = None
        if not len(hours):
            continue
        row = n.generators.loc[name]
        size = (
            row["p_nom_opt"]
            if sized_by_solve and row["p_nom_extendable"]
            else row["p_nom"]
        )
        # A figure only where the flow wrote one: a unit may have no column in a table.
        p, q = (_most(getattr(n.generators_t, attr), name, hours) for attr in "pq")
        # None where the flow wrote no figure: "not known" must not read as "within its size".
        slack["over_size"] = None if p is None else bool(p > size * (1 + 1e-6))
        slack["mw"], slack["mvar"] = p, q
        given = " and ".join(
            f"{value:.4g} {unit}"
            for value, unit in ((p, "MW"), (q, "Mvar"))
            if value is not None
        )
        say(
            f"AC PF: investment period {one.period}: generator “{name}” balances the flow at bus “{slack['bus']}”"
            + (
                f", giving up to {given}."
                if given
                else "; the flow wrote no figure for it."
            )
            + (
                f" That is more than its size of {size:.4g} MW."
                if slack["over_size"]
                else ""
            )
        )


def _most(table: pd.DataFrame, name: str, hours) -> float | None:
    """The largest magnitude of ``name`` in ``hours``; None where the flow wrote no figure."""
    if name not in table.columns:
        return None
    most = table[name].reindex(hours).abs().max()
    return None if pd.isna(most) else float(most)


def _idle_buses(n) -> pd.Index:
    """Buses on which nothing stands."""
    used: set = set()
    for c in n.components:
        static = c.static
        if c.name in ("Bus", "SubNetwork") or static.empty or "active" not in static:
            continue
        on = static[static["active"].astype(bool)]
        for column in on.columns[on.columns.str.fullmatch(r"bus\d*")]:
            used.update(on[column])
    return n.buses.index.difference(list(used))


def _out_of_service(n) -> dict[str, list[str]]:
    """Per component the parts that are out, and the buses on which nothing stands; called while only the
    period's parts are switched on, so a part the user switched off is out as well."""
    out = {}
    for c in n.components:
        if (
            c.name in ("Bus", "SubNetwork")
            or c.static.empty
            or "active" not in c.static
        ):
            continue
        names = [str(name) for name in c.static.index[~c.static["active"].astype(bool)]]
        if names:
            out[c.name] = names
    idle = [str(name) for name in _idle_buses(n)]
    return out | ({"Bus": idle} if idle else {})


def _record(done: list[Period], out: dict, alone: bool) -> dict:
    """What is stored with the network (it goes into ``network.nc``) for every reader of the flow, after a solve
    and for a flow alone: per period why it has no result, the snapshots that did not converge, what balanced it,
    and the parts that were out. Readers take what stood from here, not from build years that may since have
    been edited."""
    periods = []
    for one in done:
        failed = [
            str(hour)
            for hour, ok in zip(one.hours.get_level_values(1), one.ok)
            if ok is not True
        ]
        periods.append(
            {
                "period": int(one.period),
                "refused": one.refused,
                "snapshots": len(one.hours),
                "unconverged": 0 if one.refused else len(failed),
                "first_unconverged": None if one.refused or not failed else failed[0],
                # plain values: the record is written into the network file as JSON
                "slacks": [
                    {
                        "bus": str(slack["bus"]),
                        "generator": str(slack["generator"]),
                        "over_size": None
                        if slack.get("over_size") is None
                        else bool(slack["over_size"]),
                        "mw": None if slack.get("mw") is None else float(slack["mw"]),
                        "mvar": None
                        if slack.get("mvar") is None
                        else float(slack["mvar"]),
                    }
                    for slack in one.slacks
                ],
            }
        )
    # "alone": the network's own tables are this flow's; after a solve they stay the solve's
    return {"alone": bool(alone), "periods": periods, "out": out}


def _tables(n):
    """``(component, attribute)`` of every table that the flow writes."""
    for c in n.components:
        d = c.defaults
        for attr in d.index[
            d["status"].astype(str).str.startswith("Output") & d["varying"].astype(bool)
        ]:
            if _FLOW_TABLE.fullmatch(attr):
                yield c, attr


def _rows(n, hours) -> dict:
    """The flow's tables of ``hours``, a column per part: what a part that does not stand reads."""
    idle = _idle_buses(n)
    out = {}
    for c, attr in _tables(n):
        table = c.dynamic[attr]
        if attr in _VOLTAGE:
            values = table.reindex(index=hours, columns=c.static.index)
            values[idle] = np.nan
        else:
            values = table.reindex(index=hours, columns=c.static.index, fill_value=0.0)
        out[c.name, attr] = values
    return out


def solve(
    n,
    pf: Callable,
    drawn: pd.DataFrame | None = None,
    *,
    sized_by_solve: bool,
    slack: Callable[[int], str] | None = None,
    converged: Callable,
    phase: Callable[[str], None] | None = None,
) -> Flow:
    """``pf(network, hours)`` once per period of ``n`` through `pf_parts.solve`, and the periods' tables put together.

    ``slack(period)`` marks the slack before a period's flow and returns its bus; what it changes is undone after it.
    ``converged(result, hours)`` reads PyPSA's flags. ``sized_by_solve``: the branches have the impedance of what the
    solve built (`built_rings.as_built`), so a typed size of 0 says nothing.

    Raises when every period is refused; any error leaves the tables as they were.
    """
    say = phase or (lambda _text: None)
    before = {(c.name, attr): c.dynamic[attr].copy() for c, attr in _tables(n)}
    done: list[Period] = []
    rows: list[dict] = []
    seeded_by: list[str] = []
    slack_of = pd.Series(n.buses.index, n.buses.index)
    out: dict[str, dict] = {}
    try:
        for period, hours in periods(n):
            one = Period(period, hours)
            done.append(one)
            with inactive_parts.standing(n, period):
                out[str(period)] = _out_of_service(n)
                controls = {
                    name: n.c[name].static["control"].copy()
                    for name in ("Bus", "Generator")
                    if "control" in n.c[name].static
                }
                # PyPSA works the balancing unit's MW out from its setpoint: an empty one would leave no figure.
                setpoints = n.generators["p_set"].copy()
                n.generators["p_set"] = setpoints.fillna(0.0)
                try:
                    one.refused = (
                        None if sized_by_solve else _size_zero(n)
                    ) or _dead_part(n, hours)
                    if one.refused is None:
                        say(f"AC PF: investment period {period}.")
                        picked = None if slack is None else slack(period)
                        try:
                            (result, seeded), one.parts, balanced = pf_parts.solve(
                                n, lambda m: pf(m, hours), drawn, hours=hours
                            )
                        except inactive_parts.Unserved as exc:
                            # Line charging or a shunt on a part whose generators are all out in this period: this
                            # period has no result, the others keep theirs.
                            one.refused = (
                                f"Generator “{exc.generator}” and every other generator on the part of the network "
                                f"around bus “{exc.bus}” are not in service, but {exc.parts} would need up to "
                                f"{exc.figures} from them."
                            )
                    if one.refused is None:
                        one.ok = converged(result, hours)
                        failed = [
                            str(hour)
                            for hour, ok in zip(hours.get_level_values(1), one.ok)
                            if ok is False
                        ]
                        if failed:
                            say(
                                f"AC PF: investment period {period}: {len(failed)} of {len(hours)} snapshot(s) did "
                                f"not converge, the first at {failed[0]}."
                            )
                        rows.append(_rows(n, hours))
                        one.slacks = _slack_units(n)
                        _say_slacks(n, one, sized_by_solve, say)
                        standing = n.buses.index.difference(_idle_buses(n))
                        slack_of[standing] = balanced[standing]
                        one.slack_bus = (
                            None if picked is None else str(balanced[picked])
                        )
                        seeded_by += [name for name in seeded if name not in seeded_by]
                finally:
                    n.generators["p_set"] = setpoints
                    for name, values in controls.items():
                        n.c[name].static.loc[values.index, "control"] = values
            if one.refused is not None:
                say(f"AC PF: investment period {period} not calculated. {one.refused}")
                one.ok = [False] * len(hours)
                rows.append(
                    {
                        (c.name, attr): pd.DataFrame(
                            np.nan, index=hours, columns=c.static.index
                        )
                        for c, attr in _tables(n)
                    }
                )
        if all(one.refused for one in done):
            raise ValueError(
                " ".join(
                    f"Investment period {one.period}: {one.refused}" for one in done
                )
            )
    except BaseException:
        for c, attr in _tables(n):
            c.dynamic[attr] = before[c.name, attr]
        raise
    for c, attr in _tables(n):
        table = pd.concat([part[c.name, attr] for part in rows]).reindex(n.snapshots)
        c.dynamic[attr] = table
    n.meta[BY_PERIOD] = _record(done, out, alone=not sized_by_solve)
    return Flow(done, seeded_by, slack_of)
