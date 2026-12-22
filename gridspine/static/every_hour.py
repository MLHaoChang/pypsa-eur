"""
One check at every hour of a study: which hours to run, the runs, and what
to say about them. Every check that used to judge the ranked critical hours
only can judge all of them with this.

    ran = judge_hours(hours, judge, context, args, alike=alike_hours(hours, [table]), n_workers=...)
    found = summarise(ran, due=hours, value=lambda r: r["loading_pct"], failed=lambda r: r["loading_pct"] > 100)
    found.ok, found.failing, found.worst_hour, found.worst_value, found.not_judged
    summary.update(mark(found))

``hours`` are those due, from the solved network. An hour without a result is
named and never read as a pass. ``progress`` and
``should_stop`` are ``parallel.ordered_map``'s: told and asked between hours,
a stop raises ``parallel.Stopped`` before anything is returned, so a caller
that writes its files afterwards writes none.
"""

import copy
from collections.abc import Callable, Hashable, Iterable, Mapping
from dataclasses import dataclass

import pandas as pd

from gridspine.static import parallel

Hour = tuple[int, int]  # (period, hour)


#: The rule "every hour is judged". Each check writes it into its own result
#: file (``mark``), so that a result from before reads as out of date on its
#: own, whatever other checks of the study were run since.
HOURS_RULE = "every-hour-1"


def mark(found: "HoursFound") -> dict:
    """
    What a check writes into its own summary: the rule, and the hours due
    and judged.
    """
    return {
        "hours_rule": HOURS_RULE,
        "hours_total": found.hours,
        "hours_judged": found.judged,
    }


def out_of_date(summary: Mapping) -> bool:
    """
    Whether the check that wrote ``summary`` ran under another rule, so that
    running it again gives more. Hours it could not judge do not make it so.
    """
    return not isinstance(summary, Mapping) or summary.get("hours_rule") != HOURS_RULE


def judged_every_hour(summary: Mapping) -> bool:
    """Whether the check that wrote ``summary`` judged every hour that was due."""
    if out_of_date(summary):
        return False
    due, judged = summary.get("hours_total"), summary.get("hours_judged")
    return type(due) is type(judged) is int and 0 < due == judged


def _whole(hours) -> list[Hour]:
    """``hours`` as pairs of ``int``; refused where one is not a whole number."""
    out = []
    for p, h in hours:
        if any(pd.isna(x) or int(x) != x for x in (p, h)):
            raise ValueError(f"(period, hour) must be whole numbers, got {(p, h)!r}")
        out.append((int(p), int(h)))
    return out


def _rows_of_hours(table) -> dict[Hour, tuple]:
    """
    ``{hour: its rows, each cell as its exact text}``. Refused where a row
    could be lost or compared without all it holds.
    """
    if table.index.name or not table.index.equals(pd.RangeIndex(len(table))):
        raise ValueError(
            "the table's index holds data that would not be compared; reset it"
        )
    rest = table.drop(columns=["period", "hour"])
    if rest.columns.empty:
        raise ValueError("a table without a column beside period and hour")
    for c in rest.select_dtypes(object):
        if not rest[c].map(pd.api.types.is_scalar).all():
            raise ValueError(
                f"column {c!r} holds lists or arrays, which are not compared"
            )
    cells = [rest.iloc[:, k].map(repr) for k in range(rest.shape[1])]
    out: dict[Hour, tuple] = {}
    for hour, *row in zip(_whole(zip(table["period"], table["hour"])), *cells):
        out[hour] = (*out.get(hour, ()), tuple(row))
    return out


def alike_hours(hours: Iterable[Hour], tables, *marks) -> dict[Hour, Hour]:
    """
    ``{hour: the first of ``hours`` with the same inputs}``: its period,
    its rows of each of ``tables`` in every column to the last digit, and
    whether it is in each of ``marks`` (sets of hours; None marks them all).
    An hour without a row in any table is like no other.

    ``tables`` and ``marks`` must hold everything of the hour the check reads:
    every load, unit output, state of charge, running unit and switch. What is
    left out here would give one hour the result of another, so a check that
    reads anything else of the hour goes without this and runs every hour,
    and a check that uses it has a test that changes each thing it reads.
    """
    hours = _whole(hours)
    if any(isinstance(m, Mapping | pd.Series) for m in marks):
        raise ValueError("a mark is a set of hours; put values into a table")
    marks = [m if m is None else frozenset(_whole(m)) for m in marks]
    rows = [_rows_of_hours(t) for t in tables]
    if not rows:
        raise ValueError("no table to compare the hours by")
    first: dict[Hashable, Hour] = {}
    return {
        h: first.setdefault(
            (h[0], *(r.get(h) for r in rows), *(m is None or h in m for m in marks)), h
        )
        if any(h in r for r in rows)
        else h
        for h in hours
    }


def judge_hours(
    hours: Iterable[Hour],
    judge: Callable,
    context: Callable,
    args=(),
    *,
    alike: Mapping[Hour, Hour] | None = None,
    n_workers=1,
    should_stop=None,
    progress=None,
) -> dict[Hour, object]:
    """
    ``{hour: judge(context(*args), hour)}`` for every hour, in the order of
    ``hours`` and the same at any ``n_workers``. ``judge`` and ``context``
    must be module-level functions, their arguments and results picklable
    (``parallel.ordered_map``). Hours that are ``alike`` (``alike_hours``) are
    run once and each gets a copy of the one result, so a text or row that
    names its hour must be written per hour afterwards. ``progress(done, total)``
    counts the hours that are run.
    """
    hours = _whole(hours)
    if alike is None:
        alike = {h: h for h in hours}
    run = list(dict.fromkeys(alike[h] for h in hours))
    ran = parallel.ordered_map(
        judge,
        run,
        context,
        args,
        n_workers=n_workers,
        should_stop=should_stop,
        progress=progress,
    )
    ran = dict(zip(run, ran))
    if should_stop is not None and should_stop():  # asked while the last hours ran
        raise parallel.Stopped
    return {h: ran[h] if h in ran else copy.deepcopy(ran[alike[h]]) for h in hours}


@dataclass(frozen=True)
class HoursFound:
    """What a check found over the hours of a study."""

    hours: int  # those due
    judged: int
    not_judged: tuple[Hour, ...]
    failing: tuple[Hour, ...]
    worst_hour: Hour | None  # the judged hour nearest to, or furthest beyond, the limit
    worst_value: float | None  # None also where the worst hour failed without a figure

    @property
    def ok(self) -> bool | None:
        """
        False with a failing hour; else None while an hour is not judged
        or there is none, and True only when every hour was judged and holds.
        """
        if self.failing:
            return False
        return None if self.not_judged or not self.hours else True


def summarise(
    results: Mapping[Hour, object],
    due: Iterable[Hour],
    value: Callable,
    failed: Callable,
    worst=max,
) -> HoursFound:
    """
    ``due`` are the hours to judge, from the solved network and not from
    ``results``. ``failed(result)`` is True, False, or None (or not a number)
    where the hour has no verdict; ``value(result)`` is the figure the check
    compares with its limit, or None.

    An hour that failed is ``failing`` also without a figure, and is then the
    worst one. With failing hours, the worst hour is one of them, also where
    an hour that holds has a worse figure (against another limit). ``not_judged`` is an hour without a result, with the result
    None, without a verdict, or said to hold without a figure. ``worst`` picks
    the worst of two values: ``max`` or ``min``. Among equal values the first
    hour is the worst one.
    """
    due = list(dict.fromkeys(_whole(due)))
    if extra := set(results).difference(due):
        raise ValueError(f"results of hours that are not due: {sorted(extra)[:3]}")
    failing, judged = [], {}
    for h in due:
        result = results.get(h)
        verdict = None if result is None else failed(result)
        if pd.isna(verdict):
            continue
        if verdict not in (True, False):
            raise ValueError(f"failed() must say True, False or None, not {verdict!r}")
        figure = value(result)
        if verdict:
            failing.append(h)
        if verdict or not pd.isna(figure):
            judged[h] = None if pd.isna(figure) else float(figure)
    bare = [h for h in judged if judged[h] is None]
    among = bare[:1] or failing or judged
    at = worst(among, key=judged.__getitem__, default=None)
    return HoursFound(
        hours=len(due),
        judged=len(judged),
        not_judged=tuple(h for h in due if h not in judged),
        failing=tuple(failing),
        worst_hour=at,
        worst_value=judged.get(at),
    )
