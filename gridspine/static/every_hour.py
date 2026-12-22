"""
One check at every hour of a study: which hours to run, the runs, and what
to say about them. Every check that used to judge the ranked critical hours
only can judge all of them with this.

    ran = judge_hours(hours, judge, context, args, alike=alike_hours(hours, [table]), n_workers=...)
    found = summarise(ran, value=lambda r: r["loading_pct"], failed=lambda r: r["loading_pct"] > 100)
    found.ok, found.failing, found.worst_hour, found.worst_value, found.not_judged

An hour without a result is named and never read as a pass. ``progress`` and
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


#: The mark of a check that judged every hour. Each check writes it as
#: ``hours_rule`` into its own result file, so that a result from before reads
#: as out of date on its own, whatever other checks of the study were run since.
HOURS_RULE = "every-hour-1"


def judged_every_hour(summary: Mapping) -> bool:
    """Whether the check that wrote ``summary`` judged every hour."""
    return summary.get("hours_rule") == HOURS_RULE


def _whole(hours) -> list[Hour]:
    """``hours`` as pairs of ``int``; refused where one is not a whole number."""
    hours = [tuple(h) for h in hours]
    out = []
    for p, h in hours:
        if any(isinstance(x, str) or pd.isna(x) or int(x) != x for x in (p, h)):
            raise ValueError(f"(period, hour) must be whole numbers, got {(p, h)!r}")
        out.append((int(p), int(h)))
    return out


def _rows_of_hours(table) -> dict[Hour, tuple]:
    """
    ``{hour: its rows, each cell as its exact text}``. Refused where a row
    could be lost or compared without all it holds.
    """
    if (
        table.index.nlevels > 1
        or table.index.name
        or table.index.dtype.kind not in "iu"
    ):
        raise ValueError(
            "the table's index holds data that would not be compared; reset it into columns"
        )
    rest = table.drop(columns=["period", "hour"])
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

    ``tables`` and ``marks`` must hold everything of the hour the check reads:
    every load, unit output, state of charge, running unit and switch. What is
    left out here would give one hour the result of another, so a check that
    reads anything else of the hour goes without this and runs every hour,
    and a check that uses it has a test that changes each thing it reads.
    """
    hours = _whole(hours)
    marks = [m if m is None else frozenset(_whole(m)) for m in marks]
    rows = [_rows_of_hours(t) for t in tables]
    first: dict[Hashable, Hour] = {}
    return {
        h: first.setdefault(
            (h[0], *(r.get(h) for r in rows), *(m is None or h in m for m in marks)), h
        )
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
    names its hour must be written per hour afterwards. ``progress(done, total)`` counts the
    hours that are run.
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

    hours: int
    judged: int
    not_judged: tuple[Hour, ...]
    failing: tuple[Hour, ...]
    worst_hour: Hour | None  # the judged hour nearest to, or furthest beyond, the limit
    worst_value: float | None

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
    results: Mapping[Hour, object], value: Callable, failed: Callable, worst=max
) -> HoursFound:
    """
    ``value(result)`` is what the check compares with its limit, or None
    where the hour has no answer (no load-flow solution, say): that hour is
    ``not_judged``, and so is one whose value is not a number. ``failed(result)`` says whether a judged hour fails.
    ``worst`` picks the worst of two values: ``max`` or ``min``. Among equal
    values the first hour is the worst one.
    """
    values = {h: value(r) for h, r in results.items()}
    judged = {h: float(v) for h, v in values.items() if not pd.isna(v)}
    at = worst(judged, key=judged.__getitem__) if judged else None
    return HoursFound(
        hours=len(values),
        judged=len(judged),
        not_judged=tuple(h for h in values if h not in judged),
        failing=tuple(h for h in judged if failed(results[h])),
        worst_hour=at,
        worst_value=None if at is None else judged[at],
    )
