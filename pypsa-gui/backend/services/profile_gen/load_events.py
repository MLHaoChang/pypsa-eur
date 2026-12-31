"""An hourly need from a list of events (issue 87, owner decision ARRIVALS-1).

The generic part under `load_archetypes`' count kinds: trucks at chargers,
ships at berths, or any other count. An event is: when it comes, how long it
stays, the time without supply at the start and at the end of the stay, how
much energy it takes and at most how much power. A site has a number of
places.

Rules (all deterministic: no clock, no random draw here):

* A place is held for the whole stay. With every place taken an event waits,
  first come first served (same arrival: the order given), and its stay
  starts when a place frees.
* The year repeats: an event that runs past the last hour goes on in the
  first hours, where it also holds its place. The queue is run again from
  the state at the year's end until it repeats.
* Energy is never dropped. An event whose energy needs more than its most
  power for the whole supply time is refused.
* The hourly value is the energy taken in that hour (exact overlap). Beside
  it stands the peak inside the hour: the highest power drawn at one moment.

Times are hours from the start of the year, fractions allowed; energy is in
MWh and power in MW.
"""

from __future__ import annotations

import heapq
from typing import NamedTuple

import numpy as np

from services.profile_gen.engine import ProfileGenError

#: Most events in one year; checked before any array is made from a count.
MAX_EVENTS = 500_000
WAYS = ("on_arrival", "spread")
#: Passes of the year the queue may take to repeat (fewer for a very long
#: list, `_passes`); more means the places are as good as full all year.
_MAX_PASSES = 200
_PASS_WORK = 5_000_000  # events × passes
_TOL = 1e-9


class EventsError(ProfileGenError):
    """The event list cannot be supplied. ``rows`` are the events at fault
    (positions in the list given), so a caller can name its own rows."""

    def __init__(self, message: str, rows: tuple[int, ...] = ()):
        super().__init__(message)
        self.rows = tuple(int(r) for r in rows)


class Events(NamedTuple):
    """One entry per event, all of one length."""

    arrive_h: np.ndarray  # hours from the year's start, in [0, hours of the year)
    stay_h: np.ndarray  # > 0, at most the hours of the year
    lead_h: np.ndarray  # without supply at the start of the stay
    tail_h: np.ndarray  # without supply at the end of the stay
    energy_mwh: np.ndarray  # >= 0
    max_mw: np.ndarray  # > 0


class Supplied(NamedTuple):
    hourly_mwh: np.ndarray  # energy taken in each hour (= mean MW of the hour)
    peak_mw: np.ndarray  # highest power at one moment inside each hour
    start_h: np.ndarray  # when each stay began (arrival plus wait), input order
    waited: int  # events that found no free place on arrival
    longest_wait_h: float


def make_events(arrive_h, stay_h, energy_mwh, max_mw, lead_h=0.0, tail_h=0.0) -> Events:
    """Events from arrays or single values (a single value holds for all)."""
    arrive = np.atleast_1d(np.asarray(arrive_h, dtype=float))
    full = lambda v: np.broadcast_to(  # noqa: E731
        np.asarray(v, dtype=float), arrive.shape
    ).astype(float)
    return Events(
        arrive, full(stay_h), full(lead_h), full(tail_h), full(energy_mwh), full(max_mw)
    )


def _bad(mask: np.ndarray) -> tuple[int, ...]:
    return tuple(np.flatnonzero(mask).tolist())


def _check(ev: Events, n_hours: int) -> None:
    n = len(ev.arrive_h)
    if n > MAX_EVENTS:
        raise EventsError(f"{n} events in the year; at most {MAX_EVENTS} are taken")
    if any(len(a) != n for a in ev):
        raise EventsError("every event needs all six values")
    for name, arr in zip(Events._fields, ev):
        if not np.isfinite(arr).all():
            raise EventsError(
                f"{name} must be a number for every event", _bad(~np.isfinite(arr))
            )
    checks = (
        (
            (ev.arrive_h < 0) | (ev.arrive_h >= n_hours),
            "an event must arrive inside the year",
        ),
        (
            (ev.stay_h <= 0) | (ev.stay_h > n_hours),
            f"a stay must be longer than 0 h and at most {n_hours} h",
        ),
        (
            (ev.lead_h < 0) | (ev.tail_h < 0),
            "the time without supply cannot be negative",
        ),
        (ev.energy_mwh < 0, "the energy of an event cannot be negative"),
        (ev.max_mw <= 0, "the most power of an event must be above 0"),
    )
    for mask, text in checks:
        if mask.any():
            raise EventsError(text, _bad(mask))
    window = ev.stay_h - ev.lead_h - ev.tail_h
    need = ev.energy_mwh / ev.max_mw
    short = need > window * (1.0 + _TOL) + _TOL
    if short.any():
        rows = _bad(short)
        worst = int(np.argmax(np.where(short, need - window, -np.inf)))
        raise EventsError(
            "the stay is too short for the energy: at most power an event needs "
            f"{need[worst]:.2f} h of supply and has {max(window[worst], 0.0):.2f} h "
            f"({len(rows)} of {len(need)} events)",
            rows,
        )


def _queue(
    arrive: np.ndarray, stay: np.ndarray, places: int, n_hours: int
) -> np.ndarray:
    """Each event's start on ``places`` places, first come first served, for
    a year that repeats. ``arrive`` is sorted."""
    total = float(stay.sum())
    if total > places * float(n_hours) * (1.0 + _TOL):
        raise EventsError(
            f"all stays together take {total:,.0f} place-hours, and {places} "
            f"place(s) have {places * n_hours:,} in the year"
        )
    k = min(places, len(arrive))
    carried = [0.0] * k  # when each place is free, at the start of the year
    arrive_l, stay_l = arrive.tolist(), stay.tolist()
    previous: list[float] | None = None
    for _ in range(max(2, min(_MAX_PASSES, _PASS_WORK // len(arrive_l)))):
        free = list(carried)
        heapq.heapify(free)
        starts = []
        for a, s in zip(arrive_l, stay_l):
            begin = max(a, heapq.heappop(free))
            starts.append(begin)
            heapq.heappush(free, begin + s)
        if previous is not None and np.allclose(starts, previous, rtol=0.0, atol=1e-9):
            return np.asarray(starts)
        previous = starts
        carried = [max(f - n_hours, 0.0) for f in free]
        if not any(carried):
            # Nothing reaches into the next year: the first pass is the answer.
            return np.asarray(starts)
    raise EventsError(
        f"the {places} place(s) are taken nearly all year "
        f"({total:,.0f} of {places * n_hours:,} place-hours): the waiting "
        "does not settle within the year"
    )


def _pieces(
    begin: np.ndarray, length: np.ndarray, power: np.ndarray, n_hours: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Constant-power pieces [a, b) that start inside the year; a piece
    running past the end is given again from hour 0 (what lies past the end
    is not counted by `_hourly` and `_peaks`)."""
    keep = (length > 0) & (power > 0)
    a = np.mod(begin[keep], n_hours)
    a[a >= n_hours] = 0.0  # np.mod can return n_hours itself for a tiny negative
    b = a + length[keep]
    p = power[keep]
    over = b > n_hours
    a2, b2, p2 = np.zeros(int(over.sum())), b[over] - n_hours, p[over]
    return np.concatenate([a, a2]), np.concatenate([b, b2]), np.concatenate([p, p2])


def _hourly(a: np.ndarray, b: np.ndarray, p: np.ndarray, n_hours: int) -> np.ndarray:
    """Energy of the pieces in each hour: the overlap, not a sample."""
    i = np.floor(a).astype(np.int64)
    j = np.minimum(np.floor(b).astype(np.int64), n_hours)
    same = i == j
    size = n_hours + 2
    out = np.bincount(
        i[same], weights=p[same] * (b[same] - a[same]), minlength=size
    ).astype(float)
    i, j, a, b, p = i[~same], j[~same], a[~same], b[~same], p[~same]
    out += np.bincount(i, weights=p * (i + 1 - a), minlength=size)
    out += np.bincount(j, weights=p * (b - j), minlength=size)
    step = np.bincount(i + 1, weights=p, minlength=size) - np.bincount(
        j, weights=p, minlength=size
    )
    out += np.cumsum(step)
    # the running sum leaves a rounding rest where the power is back at zero
    return np.clip(out[:n_hours], 0.0, None)


def _peaks(a: np.ndarray, b: np.ndarray, p: np.ndarray, n_hours: int) -> np.ndarray:
    """The highest power at one moment inside each hour: a sweep over every
    start and end."""
    peak = np.zeros(n_hours)
    if not len(a):
        return peak
    # On a grid of 1e-9 h: an end and a start a rounding rest apart are one
    # moment, so stays one after the other on a place never count twice.
    t = np.round(np.concatenate([a, b]), 9)
    d = np.concatenate([p, -p])
    order = np.lexsort((d, t))  # by time; at one moment ends before starts
    t, level = t[order], np.cumsum(d[order])
    last = np.append(t[1:] != t[:-1], True)  # the level that holds after each moment
    t, level = t[last], np.clip(level[last], 0.0, None)
    # the power at the start of each hour ...
    at = np.searchsorted(t, np.arange(n_hours, dtype=float), side="right") - 1
    peak = np.where(at >= 0, level[np.maximum(at, 0)], 0.0)
    # ... and after every change inside it
    inside = t < n_hours
    np.maximum.at(peak, np.floor(t[inside]).astype(np.int64), level[inside])
    return peak


def supply(
    events: Events, n_hours: int, *, places: int | None = None, way: str = "on_arrival"
) -> Supplied:
    """The hourly energy and the peak inside each hour for ``events`` over a
    repeating year of ``n_hours``. ``way``: ``on_arrival`` supplies at most
    power from the start of the supply time until the energy is in;
    ``spread`` supplies evenly over the whole supply time."""
    if way not in WAYS:
        raise EventsError(
            f"way of supply {str(way)[:40]} is not one of {', '.join(WAYS)}"
        )
    if places is not None and (
        isinstance(places, bool) or not isinstance(places, int) or places < 1
    ):
        raise EventsError(
            f"places must be a whole number of at least 1, got {str(places)[:40]}"
        )
    _check(events, n_hours)
    n = len(events.arrive_h)
    # Arrival order; the same moment keeps the order given.
    order = np.argsort(events.arrive_h, kind="stable")
    arrive, stay = events.arrive_h[order], events.stay_h[order]
    if places is None or n == 0:
        begin = arrive
    else:
        begin = _queue(arrive, stay, places, n_hours)
    wait = begin - arrive
    late = wait > 1e-9

    lead, energy, most = (
        events.lead_h[order],
        events.energy_mwh[order],
        events.max_mw[order],
    )
    window = stay - lead - events.tail_h[order]
    if way == "on_arrival":
        # never past the supply time: a rounding rest would overlap the next stay
        length, power = np.minimum(energy / most, np.maximum(window, 0.0)), most
    else:
        length = np.where(energy > 0, window, 0.0)
        power = np.divide(energy, window, out=np.zeros(n), where=window > 0)
    a, b, p = _pieces(begin + lead, length, power, n_hours)
    hourly = _hourly(a, b, p, n_hours)
    # Rounding in the sweep must not put the peak under the hour's own mean.
    peak = np.maximum(_peaks(a, b, p, n_hours), hourly)
    start = np.empty(n)
    start[order] = begin
    return Supplied(
        hourly, peak, start, int(late.sum()), float(wait.max()) if n else 0.0
    )
