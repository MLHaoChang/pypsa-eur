# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
A switchgear rating that rests on an assumed highest grid fault level (engine check E6-24).

The short-circuit study needs a highest level at the PCC, so the draft writes a copy of the lowest, or a value
typical for the voltage, and marks it assumed. A rating that passes there passes for that level only. Each such
rating keeps its pass and carries the condition in words (owner decision INPUT-ASSUMED-1), with the level up to
which its own check still passes: ``campus_fault_levels`` is run again with only that level raised, every period
must pass, and the level where the check turns to fail is bisected. A campus with switches is taken over every
position (``position_fault_levels``), for its buses and for its switches' own ratings. One search takes at most
``MAX_CALCULATIONS`` short-circuit calculations and can be stopped between two of its levels. Stated levels leave
every table as it was.

Allowed to import pandapower (``static/``).
"""

from __future__ import annotations

import copy
import dataclasses
import math

import pandas as pd

from gridspine.schema.sources import is_stated
from gridspine.static.branch_years import at_period
from gridspine.static.campus_ratings import SwitchgearAssumptions, switchgear_duty
from gridspine.static.campus_sc import campus_fault_levels, judge, position_fault_levels
from gridspine.static.parallel import Stopped

#: The rule a campus run records when its highest level was assumed; a run without it reads out of date.
ASSUMED_FAULT_RULE = "assumed-fault-level-1"
#: An almost ideal grid, MVA: only a check that passes here holds at any level.
IDEAL_MVA = 1e9
#: The level is bisected until its two sides are this close; the figure shown is the passing side.
RTOL = 2e-4

ENTER = "Enter your grid operator's figure in “Maximum short-circuit power (MVA)”."
ANY_LEVEL = "holds at any grid fault level"
#: The most short-circuit calculations (periods x switch positions x grid levels) one search may take. It is
#: checked before each level but the first, which costs what the study's own fault table did.
MAX_CALCULATIONS = 400
#: The column with the reason why a passing rating has no figure; empty for every other one.
UNSETTLED_COLUMN = "unsettled"
NOT_SETTLED = "the short-circuit calculation did not settle"
TOO_MANY = "this site needs too many short-circuit calculations to find it"
#: The most ratings one sentence names.
MAX_NAMES = 5


def assumed_sk_max(campus) -> dict | None:
    """``{"mva", "copy_of_lowest"}`` when nobody stated the PCC's highest fault level, else None."""
    rows = campus.params.set_index(["element", "param"])
    pcc = str(campus.net.bus.at[int(campus.net.ext_grid["bus"].iloc[0]), "name"])
    hi = rows.loc[(pcc, "sk_max_mva")]
    if is_stated(hi.to_dict()):
        return None
    lo = rows.loc[(pcc, "sk_min_mva")]
    return {
        "mva": float(hi["value"]),
        "copy_of_lowest": float(lo["value"]) == float(hi["value"]),
    }


def _assumption(a: dict) -> str:
    same = "to be the same as the lowest " if a["copy_of_lowest"] else ""
    return (
        f"The highest grid fault level is assumed {same}({a['mva']:.0f} MVA). {ENTER}"
    )


def assumption(campus) -> str | None:
    """The sentence naming the assumed level and the field to fill in; None when the level is stated."""
    a = assumed_sk_max(campus)
    return None if a is None else _assumption(a)


class _Unsettled(Exception):
    """No figure; the argument is the reason."""


def _no_figure(reason: str) -> str:
    return f"No figure for how high it holds: {reason}."


def fault_tables(campus, installed) -> tuple:
    """
    ``(buses, switches, calculations)`` of one period as the study judges them; ``switches`` is None without
    switches.
    """
    if not campus.switches:
        return campus_fault_levels(campus, installed), None, 1
    found = position_fault_levels(campus, installed)
    calculated = found.positions[["moved", "out"]].drop_duplicates()
    return found.buses, found.switches, len(calculated)


class _Levels:
    """
    ``{(kind, name): [(ikss, ip) per period]}`` at a highest grid level, each level calculated once. A True
    ``should_stop()`` between two calculations ends the search (``parallel.Stopped``).
    """

    def __init__(self, campus, installed: dict, should_stop=None):
        self.campus, self.installed, self.seen = campus, installed, {}
        self.should_stop, self.spent, self.last = should_stop, 0, 0

    def _ask(self) -> None:
        if self.should_stop is not None and self.should_stop():
            raise Stopped("the search for the level a rating holds up to was stopped")

    def __call__(self, mva: float) -> dict:
        if mva not in self.seen:
            if self.spent + self.last > MAX_CALCULATIONS:
                raise _Unsettled(TOO_MANY)
            before = self.spent
            net = copy.deepcopy(self.campus.net)
            net.ext_grid["s_sc_max_mva"] = mva
            at = dataclasses.replace(self.campus, net=net)
            out: dict = {}
            try:
                for period, units in sorted(self.installed.items()):
                    self._ask()
                    here = at_period(at, int(period))
                    buses, switches, calculations = fault_tables(here, units)
                    self.spent += calculations
                    for kind, table in (("bus", buses), ("switch", switches)):
                        for r in [] if table is None else table.itertuples(index=False):
                            duty = (float(r.ikss_max_ka), float(r.ip_max_ka))
                            if all(
                                map(math.isfinite, duty)
                            ):  # a dead bus is not evaluated, as in the rating
                                out.setdefault(
                                    (kind, str(getattr(r, kind))), []
                                ).append(duty)
            except Stopped:
                raise
            except Exception as e:  # any solver failure: no figure, never a guessed one
                raise _Unsettled(NOT_SETTLED) from e
            self.seen[mva], self.last = out, self.spent - before
        return self.seen[mva]

    def highest(self, key: tuple, start: float, passes) -> float:
        """The highest level at which every period of ``key`` passes: ``inf`` at any level."""

        def ok(mva):
            duties = self(mva).get(key)
            if not duties:
                raise _Unsettled(NOT_SETTLED)
            return all(passes(ik, ip) for ik, ip in duties)

        if ok(IDEAL_MVA):
            return math.inf
        if not ok(start):
            raise _Unsettled(NOT_SETTLED)
        lo, hi = start, IDEAL_MVA
        while hi / lo > 1 + RTOL:
            mid = math.sqrt(lo * hi)
            lo, hi = (mid, hi) if ok(mid) else (lo, mid)
        return lo


def _holds(level: float) -> str:
    return (
        f"This rating {ANY_LEVEL}."
        if math.isinf(level)
        else f"This rating holds up to {math.floor(level)} MVA."
    )


def _shown(level: float) -> float:
    """The column's figure: empty for "any level" (the sentence says it), whole MVA rounded down."""
    return float(math.floor(level)) if math.isfinite(level) else math.nan


def annotate_faults(
    campus,
    installed: dict,
    buses: pd.DataFrame,
    switches: pd.DataFrame | None = None,
    should_stop=None,
) -> tuple:
    """Both fault tables through :func:`annotate_short_circuit`, on the same levels: each gives both tables."""
    levels = _Levels(campus, installed, should_stop)
    return (
        annotate_short_circuit(campus, installed, buses, levels=levels),
        None
        if switches is None
        else annotate_short_circuit(campus, installed, switches, "switch", levels),
    )


def annotate_short_circuit(
    campus,
    installed: dict,
    short_circuit: pd.DataFrame,
    kind: str = "bus",
    levels: _Levels | None = None,
) -> pd.DataFrame:
    """
    The fault table (``kind`` "bus" or "switch") with ``on_assumed`` (the sentence) and ``holds_to_mva`` on
    every declared rating that passes; unchanged when the highest level is stated. ``installed``:
    ``{period: unit ids}``.
    """
    a = assumed_sk_max(campus)
    if a is None:
        return short_circuit
    f_hz = int(round(float(campus.net.f_hz)))
    passing = short_circuit["rated_ka"].notna() & (
        short_circuit["adequate"].astype(str) == "True"
    )
    failing = set(
        short_circuit.loc[short_circuit["adequate"].astype(str) == "False", kind]
    )
    levels, said = levels or _Levels(campus, installed), {}
    for r in short_circuit[passing].itertuples(index=False):
        name = getattr(r, kind)
        if (
            name in said or name in failing
        ):  # a fail in any period stays a fail, with no condition
            continue
        try:
            level = levels.highest(
                (kind, str(name)),
                a["mva"],
                lambda ik, ip: judge(ik, ip, r.rated_ka, f_hz)[0],
            )
            said[name] = (f"{_assumption(a)} {_holds(level)}", _shown(level), "")
        except _Unsettled as e:
            said[name] = (f"{_assumption(a)} {_no_figure(e)}", math.nan, str(e))
    out = short_circuit.copy()
    out["on_assumed"] = out[kind].map(lambda n: said.get(n, (None, None))[0])
    out["holds_to_mva"] = (
        out[kind].map(lambda n: said.get(n, (None, math.nan))[1]).astype(float)
    )
    # an empty figure alone would read as "any level": the column says which it is
    out[UNSETTLED_COLUMN] = out[kind].map(lambda n: said.get(n, ("", 0, ""))[2])
    return out


def annotate_ratings(
    campus,
    installed: dict,
    switchgear: pd.DataFrame,
    margin: float,
    sa: SwitchgearAssumptions = SwitchgearAssumptions(),
    should_stop=None,
) -> pd.DataFrame:
    """
    ``choose_switchgear`` rows with ``on_assumed``, ``holds_to_mva`` (the chosen rating's own check, no margin)
    and ``chosen_to_mva`` (up to where it is still the one chosen with ``margin``).
    """
    a = assumed_sk_max(campus)
    if a is None:
        return switchgear
    f_hz = int(round(float(campus.net.f_hz)))
    levels = _Levels(campus, installed, should_stop)
    said, holds, chosen = [], [], []
    for r in switchgear.itertuples(index=False):
        text, level, with_margin = None, math.nan, math.nan
        if math.isfinite(r.chosen_ka):

            def passes(ik, ip, m, rated=r.chosen_ka):
                d = switchgear_duty(ik, ip, f_hz, sa)
                short = max(d["Ik''"], d["Ib"], d["Ith@Tkr"])
                return judge(short * (1 + m), d["ip"] * (1 + m), rated, f_hz)[0]

            try:
                level = levels.highest(
                    ("bus", str(r.bus)), a["mva"], lambda ik, ip: passes(ik, ip, 0.0)
                )
                text = f"{_assumption(a)} {_holds(level)}"
                if margin > 0 and math.isfinite(level):
                    with_margin = levels.highest(
                        ("bus", str(r.bus)),
                        a["mva"],
                        lambda ik, ip: passes(ik, ip, margin),
                    )
                    if math.isfinite(with_margin):
                        text += f" It is chosen with the {margin * 100:.0f} % margin up to {math.floor(with_margin)} MVA."
            except _Unsettled as e:
                text = (
                    f"{_assumption(a)} {_no_figure(e)}"
                    if text is None
                    else f"{text} No figure for how high it is chosen with the {margin * 100:.0f} % margin: {e}."
                )
        said.append(text)
        holds.append(_shown(level))
        chosen.append(_shown(with_margin))
    return switchgear.assign(on_assumed=said, holds_to_mva=holds, chosen_to_mva=chosen)


def _none_for(names: list, reason: str) -> str:
    """The sentence naming the ratings without a figure, ``MAX_NAMES`` at most."""
    said = [f"“{n}”" for n in names[:MAX_NAMES]]
    if len(names) > MAX_NAMES:
        said.append(f"{len(names) - MAX_NAMES} more")
    listed = " and ".join([", ".join(said[:-1]), said[-1]] if said[1:] else said)
    return (
        f"No figure for how high {listed} {'hold' if said[1:] else 'holds'}: {reason}."
    )


def condition_of(table: pd.DataFrame, kind: str = "bus") -> str | None:
    """
    The one sentence a scorecard row over every declared rating carries: that of the one that holds least. A
    rating without a figure may hold less than any other one, so it comes before them, named, with its reason.
    """
    if "on_assumed" not in table:
        return None
    rows = table[table["on_assumed"].notna()].drop_duplicates(kind)
    if rows.empty:
        return None
    if UNSETTLED_COLUMN in rows:
        # read back from a file, an empty reason is NaN
        why = rows[UNSETTLED_COLUMN].fillna("")
        reasons = [str(w) for w in why[why != ""].unique()]
        if reasons:
            first = rows.loc[why == reasons[0], "on_assumed"].iloc[0]
            return " ".join(
                [
                    first.removesuffix(f" {_no_figure(reasons[0])}"),
                    *(_none_for(list(rows.loc[why == w, kind]), w) for w in reasons),
                ]
            )
    worst = rows.loc[rows["holds_to_mva"].fillna(math.inf).idxmin()]
    return (
        f"{worst['on_assumed']} (Lowest figure of the declared ratings: {worst[kind]}.)"
    )


def mark_compliance(
    table: pd.DataFrame,
    buses: pd.DataFrame,
    switches: pd.DataFrame | None = None,
    status: str = "status_as_is",
    detail: str = "detail",
    column: str = "on_assumed",
    assumed: str | None = None,
) -> pd.DataFrame:
    """
    ``table`` with each switchgear verdict in ``status`` carrying, in ``column`` and first in ``detail``, what it
    rests on: a pass its condition, a fail ``assumed`` (:func:`assumption`). The status stays as it is;
    ``not_rated`` is left alone. In a run that did not invest, "with measures" is the as-is row, and takes the same.
    """
    out = table
    for check, ratings, kind in (
        ("switchgear", buses, "bus"),
        ("switch_fault_level", switches, "switch"),
    ):
        passed = None if ratings is None else condition_of(ratings, kind)
        for verdict, said in (("pass", passed), ("fail", assumed)):
            hit = (out["check"] == check) & (out[status] == verdict)
            if said is None or not hit.any():
                continue
            out = out.copy()
            out.loc[hit, column] = said
            out.loc[hit, detail] = out.loc[hit, detail].map(
                lambda d, said=said: f"{said} {d}" if isinstance(d, str) and d else said
            )
            if column == "on_assumed" and "detail_with_measures" not in out:
                out.loc[hit, "on_assumed_with_measures"] = said
    return out
